"""审核应用服务：待审队列、通过（并发送）、拒绝、重新打开。

这是「人工审核」这一步的落地，也是整个系统"人在回路"原则的执行者——
草稿只有经过本服务的方法才会变成一封真正发出去的邮件。

三类操作对数据库的影响（看代码前先建立这个心智模型）：

    操作       reviews.action          drafts.content          emails.status
    ----       --------------          --------------          -------------
    approve    approved 或 modified    仅 modified 时覆盖        draft_ready -> sent
    reject     rejected               不动                     draft_ready -> rejected
    reopen     NULL（清空）            可选覆盖                 rejected -> draft_ready

一个共同的前置校验是 ``if orm.action:``——action 非 NULL 就说明这条审核
已经被人处理过了，再处理一次属于重复提交，直接拒绝。
"""

import asyncio
from sqlalchemy.ext.asyncio import AsyncSession
from app.repositories import ReviewRepository, DraftRepository, EmailRepository
from app.services.send_service import SendService
from app.core.exceptions import AppError
from app.core.error_codes import ErrorCode
from app.domain.email import EmailStatus
from app.domain.review import ReviewAction
from app.schemas.response import ReviewDTO


class ReviewAppService:
    def __init__(self, db: AsyncSession):
        self.db = db
        # 审核流程要横跨三张表：
        # reviews 记审核动作、drafts 可能被人工改写、emails 状态要跟着走，
        # 所以三个 repository 都得备着。
        self.review_repo = ReviewRepository(db)
        self.draft_repo = DraftRepository(db)
        self.email_repo = EmailRepository(db)
        # SendService 是无状态的外部能力封装，通过 SMTP 把审核通过的回复发出去。
        self.send_svc = SendService()

    async def list_pending(self) -> list[dict]:
        """待审队列：action 为 NULL 的审核记录。"""
        return await self._to_dto_list(await self.review_repo.list_pending())

    async def list_rejected(self) -> list[dict]:
        """已拒绝列表。审核台需要它，因为「重新打开」这个操作只对已拒绝的记录开放。"""
        return await self._to_dto_list(
            await self.review_repo.list_by_action(ReviewAction.REJECTED)
        )

    async def _to_dto_list(self, orms: list) -> list[dict]:
        """补上审核台要展示的草稿正文与邮件主题/发件人。

        这次的"补字段"比邮件列表那处更重：审查一条草稿时，
        审核人要同时看到原文主题、发件人、草稿全文，
        否则没法判断这封回复该不该发出去。

        这里用的是逐条补查（N 条审核 = 最多 2N 次查询），而不是批量 join：
        审核台的数据量以"人手能审完"为界，
        几十条以内这点查询开销可以忽略，
        换来的是不需要维护一条四表联查的 SQL 和对应的行映射代码。
        """
        result = []
        for o in orms:
            # 基础字段靠 from_attributes 从 ORM 对象上直接取（ReviewDTO 配了
            # from_attributes=True）；三个 join 字段库里没有对应属性，
            # 校验时会保持默认的 None，下面手工填。
            dto = ReviewDTO.model_validate(o)
            draft_orm = await self.draft_repo.get_by_id(o.draft_id)
            if draft_orm:
                dto.draft_content = draft_orm.content
                # 草稿只存 email_id，要展示主题和发件人还得再往上查一层邮件。
                email_orm = await self.email_repo.get_by_id(draft_orm.email_id)
                if email_orm:
                    dto.email_subject = email_orm.subject
                    dto.email_sender = email_orm.sender
            result.append(dto.model_dump())
        return result

    async def approve(self, review_id: str, modified_content: str | None, comment: str) -> None:
        """审核通过：记录审核动作、（可选）覆盖草稿、发送回复、更新邮件状态。

        modified_content 有值即视为"修改后通过"，这是通过类操作的唯一入口——
        没有单独的 /modify 端点，两种情形只差一个参数。
        """
        orm = await self.review_repo.get_by_id(review_id)
        if not orm:
            raise AppError(ErrorCode.REVIEW_NOT_FOUND, "审核记录不存在")
        # action 非 NULL 表示已有人处理过这条审核。必须拦住：
        # 否则同一条草稿被重复点击通过，收件人会收到两封一样的回复。
        if orm.action:
            raise AppError(ErrorCode.REVIEW_ALREADY_DONE, "该审核已完成")

        # 先取草稿：后面既要用它的内容（未修改时直接发原文），
        # 又要用它的 email_id（发完要更新邮件状态）。
        draft_orm = await self.draft_repo.get_by_id(orm.draft_id)
        if not draft_orm:
            raise AppError(ErrorCode.NOT_FOUND, "草稿不存在")

        # 用"有没有传修改内容"来决定记 approved 还是 modified。
        # 不写 if modified_content == draft_orm.content 这种判等：
        # 审核人即使只改了一个标点，语义上也确实是"修改后通过"，
        # 记录应当如实反映他动过手，而不是替他判断"这算不算改动"。
        action = ReviewAction.MODIFIED if modified_content else ReviewAction.APPROVED
        # 注意执行顺序：审核动作先落库，再发送。
        #
        # 这样安排的代价是：如果发送这一步失败（SMTP 超时、被限流），
        # 审核记录已经是"已通过"、草稿已经改写，但邮件没发出去，
        # 而 action 非 NULL 又导致这条记录不能再点一次通过。
        # 补偿手段是 reopen 之外的重新处理流程会生成新的草稿与审核记录，
        # 不会卡死在同一条记录上。
        # 反过来先发后记也不行——发送成功但审核落库失败，
        # 会导致"邮件发了但系统里显示没审过"，更危险。
        await self.review_repo.update_action(review_id, action, modified_content, comment)

        # modified_content 为 None 时用原草稿内容；为 "" 时也会落到原内容上
        # （空串是假值）。空内容不允许发出，SMTP 会拒收。
        content = modified_content or draft_orm.content
        if modified_content:
            # 人工改写要落回 drafts 表并递增版本号。
            # version 由调用方传（不放进 repo 内部自增），
            # 这样同一处业务逻辑里能清楚看到"这次写入是版本 N+1"。
            await self.draft_repo.update_content(draft_orm.id, modified_content, draft_orm.version + 1)

        email_orm = await self.email_repo.get_by_id(draft_orm.email_id)
        if not email_orm:
            raise AppError(ErrorCode.EMAIL_NOT_FOUND, "邮件不存在")
        # 转成领域对象再交给发送服务：SendService 只需要
        # subject / sender 两个字符串，不该依赖 ORM。
        email = self.email_repo.to_domain(email_orm)

        try:
            # SMTP 同样是阻塞协议（smtplib 的 socket 调用是同步的），
            # 必须移出事件循环，理由与 IMAP 同步那一处相同。
            await asyncio.to_thread(self.send_svc.send_reply, email, content)
        except Exception as e:
            # 包成 SEND_FAILED 抛出，前端能据此区分
            # "发送失败"（可以排查 SMTP 配置、重试）与"审核记录问题"。
            raise AppError(ErrorCode.SEND_FAILED, f"邮件发送失败: {e}")

        # 发送成功后才把邮件状态推进到 sent，这是终态。
        # 放在最后一步：只要没走到这里，这封邮件在系统里就还是"未发送"，
        # 与邮箱里的真实情况一致。
        await self.email_repo.update_status(draft_orm.email_id, EmailStatus.SENT)

    async def reject(self, review_id: str, comment: str) -> None:
        """拒绝草稿。不发送任何邮件，只记审核意见并回写邮件状态。"""
        orm = await self.review_repo.get_by_id(review_id)
        if not orm:
            raise AppError(ErrorCode.REVIEW_NOT_FOUND, "审核记录不存在")
        if orm.action:
            raise AppError(ErrorCode.REVIEW_ALREADY_DONE, "该审核已完成")
        await self.review_repo.update_action(review_id, ReviewAction.REJECTED, comment=comment)

        # 拒绝必须同步回写邮件状态。否则邮件会卡在 draft_ready：审核台只列
        # action IS NULL 的记录，列表页的「处理」按钮又只对 pending 显示，
        # 这封邮件就再没有任何入口可以重新处理。
        #
        # 这段读出来是为了拿 email_id——reviews 表只关联到 draft，
        # 要跳一层才能找到邮件。draft 理论上一定存在（approve 里同款查询
        # 有防御，这里没有是因为拒绝走的是"只读+写状态"，即便查不到草稿
        # 也不该让"记录拒绝意见"这个已经完成的动作失败）。
        draft_orm = await self.draft_repo.get_by_id(orm.draft_id)
        if draft_orm:
            await self.email_repo.update_status(draft_orm.email_id, EmailStatus.REJECTED)

    async def reopen(self, review_id: str, content: str | None, comment: str) -> None:
        """把已拒绝的审核退回待审核队列，可选地用人工修改后的内容覆盖草稿（不重跑 LLM）。"""
        orm = await self.review_repo.get_by_id(review_id)
        if not orm:
            raise AppError(ErrorCode.REVIEW_NOT_FOUND, "审核记录不存在")
        # 这里比对的是原始字符串字段（ORM 上的是库里的 VARCHAR），
        # 而不是枚举对象，所以右侧取 .value。
        # 与 approve/reject 里的 `if orm.action:` 相比，
        # 那两处只要"非空"就拦，这里要精确判断"必须是 rejected"——
        # 已通过的记录不允许回退，否则会出现"邮件已发出、
        # 审核记录却被退回待审"的矛盾状态。
        if orm.action != ReviewAction.REJECTED.value:
            raise AppError(ErrorCode.BAD_REQUEST, "只有已拒绝的审核可以重新打开")

        draft_orm = await self.draft_repo.get_by_id(orm.draft_id)
        if not draft_orm:
            raise AppError(ErrorCode.NOT_FOUND, "草稿不存在")

        # 「重新处理」会为该邮件生成新草稿 + 新审核记录。此时若再把旧的已拒绝记录
        # 重新打开，同一封邮件就会出现两条待审核，审核台无从判断该发哪一条。
        #
        # 判定方法：取该邮件最新的草稿，如果它不是本条审核指向的那份，
        # 且它对应的审核还没被处理过（action 为 NULL），
        # 说明"新的那份正等着审"，旧的就该安静地留在已拒绝列表里。
        latest_draft = await self.draft_repo.get_by_email_id(draft_orm.email_id)
        if latest_draft and latest_draft.id != draft_orm.id:
            latest_review = await self.review_repo.get_by_draft_id(latest_draft.id)
            if latest_review and not latest_review.action:
                raise AppError(
                    ErrorCode.BAD_REQUEST,
                    "该邮件已重新生成过草稿，请直接审核最新的那一条",
                )

        # content 有值且与现内容不同才写库：避免审核人只改了审核意见、
        # 没动正文时，无意义地把 version 加一。
        if content and content != draft_orm.content:
            await self.draft_repo.update_content(draft_orm.id, content, draft_orm.version + 1)

        # clear_action 会把 action / modified_content / reviewed_at 一起清回 NULL，
        # 保留 comment 作为"这次为什么被退回"的说明。
        # reviewed_at 必须清掉：它代表"已被处理的时间"，
        # 留着会让重新打开的记录看起来像是已经审过了。
        await self.review_repo.clear_action(review_id, comment=comment)
        # 邮件状态跟着回到 draft_ready，让它重新出现在审核台的待审队列里。
        await self.email_repo.update_status(draft_orm.email_id, EmailStatus.DRAFT_READY)
