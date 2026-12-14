"""邮件应用服务：邮件列表 / 详情 / 同步这三个用例的业务编排。

命名约定：本文件带 "App" 后缀，与 EmailService 的区别在于——
- EmailAppService 持有 AsyncSession，负责事务边界和"把 ORM 对象翻译成 DTO"；
- EmailService 只懂 IMAP 协议，碰不到数据库。

三种服务在这个项目里的分工：
1. api/v1/ 的路由：只做参数接收与返回值包裹，不写业务逻辑；
2. XxxAppService：需要读库/写库的业务用例，注入 db 会话；
3. XxxService：无状态的外部能力封装（IMAP、SMTP、DeepSeek）。

本文件里最值得注意的两处：
- sync_emails 用 asyncio.to_thread 把阻塞的 IMAP 调用挪出事件循环；
- 去重靠 uid 字段（数据库上有唯一索引），循环里先查后写。
"""

import asyncio
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.models import EmailORM
from app.repositories import EmailRepository, DraftRepository
from app.services.email_service import EmailService
from app.core.exceptions import AppError
from app.core.error_codes import ErrorCode
from app.domain.email import EmailStatus, extract_address
from app.schemas.response import EmailDTO


class EmailAppService:
    def __init__(self, db: AsyncSession):
        # 会话由路由层通过 Depends(get_db) 注入，服务自己不创建会话、
        # 也不主动 commit——所有写操作由各 repository 方法内部的 commit 负责。
        self.db = db
        self.repo = EmailRepository(db)
        self.draft_repo = DraftRepository(db)
        # EmailService 是无状态的，每次实例化没有代价；
        # 它不持有连接，连接是在每次方法调用内部临时建立的。
        self.email_svc = EmailService()

    async def list_emails(self, status: str | None, page: int, page_size: int) -> list[dict]:
        """按状态分页查询邮件列表；status 为空则查全部。

        返回的是 dict 列表而不是 DTO 列表：这一步已经在服务边界上，
        往上就是 JSON 序列化，转成 dict 让上层拿到的就是可直接返回的结构。
        """
        # 对外 API 的分页从 1 开始（用户视角："第 1 页"），
        # 数据库的 offset 从 0 开始，在这里做一次转换。
        # 转换只做这一次，路由层不做任何数值加工。
        offset = (page - 1) * page_size
        if status:
            # 状态是字符串参数（来自查询串），先转成枚举。
            # 用 try/except 而不是 if status in [...]:
            # EmailStatus(status) 的 ValueError 消息里带了非法值本身，
            # 而我们想给用户的是"可选值有哪些"，所以自己拼提示语。
            try:
                status_enum = EmailStatus(status)
            except ValueError:
                # 把枚举的所有取值列出来，前端能直接照着改参数，
                # 不用去翻源码。这种"报错即文档"的提示对调试很省事。
                valid = ", ".join(s.value for s in EmailStatus)
                raise AppError(ErrorCode.BAD_REQUEST, f"非法的邮件状态，可选值: {valid}")
            orms = await self.repo.list_by_status(
                status_enum, limit=page_size, offset=offset
            )
        else:
            orms = await self.repo.list_all(limit=page_size, offset=offset)
        # 手动转 DTO 而不是 model_validate(orm)：
        # EmailDTO 没有配 from_attributes，因为它有两个字段（draft_id/draft_content）
        # 在 emails 表里根本不存在，必须靠 _to_dto 手工拼。
        # 详见 _to_dto 的注释。
        return [self._to_dto(o).model_dump() for o in orms]

    async def get_email(self, email_id: str) -> dict:
        """取邮件详情，顺手把最新一版草稿挂上（如果有）。"""
        orm = await self.repo.get_by_id(email_id)
        if not orm:
            # 邮件不存在是典型的"业务语义上的 404"，而不是系统故障。
            # 用 AppError 抛出，全局异常处理器会把它转成
            # HTTP 200 + code=10002 的统一响应体。
            raise AppError(ErrorCode.EMAIL_NOT_FOUND, "邮件不存在")
        dto = self._to_dto(orm)
        # 详情页需要展示草稿，但草稿是另一个聚合根，
        # 不放进 _to_dto（列表页不需要，多查一次纯属浪费）。
        # 这里单独查一次，找到就填进 DTO 的两个可选字段。
        draft_orm = await self.draft_repo.get_by_email_id(email_id)
        if draft_orm:
            dto.draft_id = draft_orm.id
            dto.draft_content = draft_orm.content
        return dto.model_dump()

    async def sync_emails(self, limit: int) -> tuple[list[dict], int]:
        """从 163 拉未读邮件入库，返回 (新入库的邮件列表, 数量)。

        关于返回值：saved 是"本次新入库"的邮件，不是"数据库里现在有多少封"。
        已存在的（uid 命中）会被跳过且不出现在返回值里，所以
        连续点两次同步，第二次返回的数量是 0——这是预期行为，不是 bug。
        """
        # IMAP 是阻塞式协议，放到线程池避免卡住事件循环。
        #
        # 为什么必须这么做：imaplib 全是同步 socket 调用，
        # 一次 fetch 50 封邮件可能耗时数秒。如果在事件循环里直接调，
        # 这几秒内该进程无法处理任何其他请求——包括前端正在轮询的
        # 其他接口。asyncio.to_thread 把它扔进线程池，
        # 事件循环立刻可以继续调度别的任务。
        #
        # 为什么不用 async def 包一层 imaplib：那只是"看起来异步"，
        # 实际仍在事件循环里阻塞，是更隐蔽的坑。
        emails = await asyncio.to_thread(self.email_svc.fetch_unread, limit)
        saved = []
        for e in emails:
            # 去重：先查 uid 是否已入库，命中就跳过。
            #
            # 这是"先查后写"的乐观去重，存在理论上的并发窗口
            # （两个同步请求同时查、同时没查到、同时插入）。
            # 兜底是 emails.uid 上的唯一索引：并发插入时数据库会拒绝
            # 后到的那个，异常处理器把它翻译成 DUPLICATE_ENTRY。
            # 需要说明的是，163 返回的 uid 是 IMAP 序号（不是真正的 UID），
            # 删除邮件后序号会重排，极端情况下可能把"新邮件"误判成重复——
            # 这是已接受的取舍，比漏邮件的代价小。
            if await self.repo.get_by_uid(e.uid):
                continue
            orm = await self.repo.save(e)
            saved.append(self._to_dto(orm).model_dump())
        return saved, len(saved)

    def _to_dto(self, orm: EmailORM) -> EmailDTO:
        """ORM 行 -> 对外 DTO。

        必须手动构造而非 model_validate(obj)，两个原因：
        1. EmailDTO 里 draft_id / draft_content 在 emails 表里没有对应列，
           model_validate 会找不到属性；这两个字段只在详情接口里由
           get_email 补填，列表接口里保持 None。
        2. 有两处需要做类型转换：recipients 在库里是逗号拼接的字符串，
           要拆成列表；intent / status 在库里是字符串，DTO 里是枚举。
        第 2 点其实也可以交给 pydantic 的 validator，但这里显式写更直观。
        """
        return EmailDTO(
            id=orm.id, uid=orm.uid, subject=orm.subject, sender=orm.sender,
            reply_to=extract_address(orm.sender),
            # 空字符串和 None 都要走 "else []" 分支；
            # 不能写 orm.recipients.split(",") if orm.recipients is not None ...
            # 因为空串 split 出来是 [""]（含一个空元素），前端会渲染出一个空收件人。
            recipients=orm.recipients.split(",") if orm.recipients else [],
            body_text=orm.body_text, received_at=orm.received_at,
            # 这两个字段直接透传库里的字符串。pydantic 会按
            # EmailStatus / IntentType 做类型校验和转换，
            # 所以入库时用 .value 存字符串、出库时自动还原成枚举，是对称的。
            status=orm.status, intent=orm.intent,
            # orm.intent_confidence 对"还没识别过意图"的邮件是 NULL，
            # 而 DTO 里声明的是 float（非 Optional），
            # 不兜底会触发校验错误。0.0 表示"未识别/不可信"。
            intent_confidence=orm.intent_confidence or 0.0,
            created_at=orm.created_at,
        )
