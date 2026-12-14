"""处理编排服务：把一封邮件送进 LangGraph 流水线，并把产出落库。

这是「触发单封邮件处理」这个用例的实现，也是整个后端最核心的一段编排代码——
它把三条线缝在一起：数据库状态流转、LangGraph 执行、审核记录创建。

关于导入顺序的一个坑（实测验过，不是理论推测）：
本文件从 app.agent 导入 pipeline，而 app.agent 下的各个 agent 节点
又反过来从 app.services 导入 IntentService / DraftService，
形成 services <-> agent 的循环。

如果进程启动后第一条导入语句就是 `from app.agent import pipeline`，
会撞上 "cannot import name 'pipeline' from partially initialized module"。
绕开办法是先导入 app.services（或 app.main 的任何入口），
让 services 包先完成初始化，再导入 app.agent。
实际运行不受影响：FastAPI 启动时会先加载 app.main，
而 app.main 先导入 routers、routers 先导入 services。
但写独立测试脚本或 REPL 时需要注意这个顺序。
"""

from sqlalchemy.ext.asyncio import AsyncSession
from app.repositories import EmailRepository, DraftRepository, ReviewRepository
from app.agent import PipelineState, pipeline
from app.core.exceptions import AppError
from app.core.error_codes import ErrorCode
from app.domain.email import EmailStatus
from app.domain.draft import Draft
from app.domain.review import Review
from app.schemas.response import PipelineResultDTO


class ProcessService:
    def __init__(self, db: AsyncSession):
        self.db = db
        # 一次处理要写三张表（emails 状态、drafts、reviews），
        # 所以三个 repository 都在这里备好。
        self.email_repo = EmailRepository(db)
        self.draft_repo = DraftRepository(db)
        self.review_repo = ReviewRepository(db)

    async def process_email(self, email_id: str) -> dict:
        """对单封邮件执行完整流水线：意图识别 -> (检索) -> 生成草稿 -> 建审核单。

        :return: PipelineResultDTO 的 dict 形式，含 intent / draft / review_id
        """
        orm = await self.email_repo.get_by_id(email_id)
        if not orm:
            raise AppError(ErrorCode.EMAIL_NOT_FOUND, "邮件不存在")

        # 先把状态改成 processing 再执行流水线。
        # 顺序很重要：状态先落库，前端轮询列表时就能立刻看到"处理中"，
        # 而不是等整条流水线跑完（可能几十秒）才从 pending 直接跳到 draft_ready。
        await self.email_repo.update_status(email_id, EmailStatus.PROCESSING)

        # 用领域对象 PipelineState 承载输入，而不是把 ORM 对象直接传进去。
        # 这样 agent 层完全不依赖 SQLAlchemy——它只需要四个字符串字段，
        # 不需要一个绑定在会话上的 ORM 实例（那还会带来懒加载、会话过期等麻烦）。
        state = PipelineState(
            email_id=orm.id, email_subject=orm.subject,
            email_sender=orm.sender, email_body=orm.body_text,
        )
        try:
            # ainvoke 返回的是 AddableValuesDict（LangGraph 的内部 dict 类型），
            # 用 [] 取值即可，不是 ORM 也不是 pydantic 对象。
            result = await pipeline.ainvoke(state)
        except Exception as e:
            # 失败回滚：把状态退回 pending，而不是卡在 processing。
            #
            # 这一步是必须的。如果停在 processing，
            # 前端会永远显示"处理中"，用户既看不到错误、也无法重试
            # （重试会再次进入 processing，然后可能再次失败），
            # 相当于这封邮件被"冻结"了。
            # 退回 pending 后它重新出现在待处理队列里，可以再点一次。
            await self.email_repo.update_status(email_id, EmailStatus.PENDING)
            # 统一包成 INTERNAL_ERROR 抛出。原始异常信息拼进 message 里，
            # 方便在接口返回中直接看到（例如 DeepSeek 超时、网络不通），
            # 同时全局异常处理器会在服务端日志里记录完整堆栈。
            raise AppError(ErrorCode.INTERNAL_ERROR, f"流程执行失败: {e}")

        # 草稿落库。注意这里用的是 result.get(...) 的兜底写法：
        # 流水线理论上一定会产出 draft_content，
        # 但下游取值用 .get 可以避免因为某个 agent 改动导致 KeyError，
        # 让"没生成出内容"表现为空草稿而不是整条流水线崩掉。
        draft = Draft(
            email_id=email_id,
            content=result.get("draft_content", ""),
            tokens_used=result.get("draft_tokens", 0),
        )
        draft_orm = await self.draft_repo.save(draft)

        # 创建对应的审核单。reviewer 传空串是刻意的：
        # 此刻还没有人认领这条审核，reviewer 要等到真正审核时才填入。
        # action 字段不传，在库里保持 NULL——"action IS NULL" 就是
        # 待审核队列的判定条件。
        review = Review(draft_id=draft_orm.id, reviewer="")
        review_orm = await self.review_repo.save(review)

        # 取意图结果。intent 是 IntentType 枚举（agent 层返回的），
        # 存库时用 .value 转字符串；如果流水线没能识别出意图，
        # result.get 会给出 None，此时保持 None 而不是硬塞一个默认值——
        # "没识别出来"和"识别成 unknown"在语义上略有区别，
        # 前者说明这一步没跑到，后者说明跑了但判不出来。
        intent = result.get("intent")
        # 最后一次状态更新：processing -> draft_ready，
        # 同时把意图和置信度一起写进去（避免多一次 UPDATE）。
        # draft_ready 的含义是"草稿已就绪，等人审核"。
        await self.email_repo.update_status(
            email_id, EmailStatus.DRAFT_READY,
            intent=_intent_value(intent),
            confidence=result.get("intent_confidence", 0.0),
        )

        # 返回给接口层的数据。这里只回传"需要立刻展示给用户"的字段，
        # 不把整个流水线中间状态（检索到的文档、提示词等）暴露出去。
        return PipelineResultDTO(
            email_id=email_id,
            intent=_intent_value(intent),
            intent_confidence=result.get("intent_confidence", 0.0),
            draft_content=result.get("draft_content", ""),
            review_id=review_orm.id,
        ).model_dump()


def _intent_value(intent):
    if not intent:
        return None
    return intent.value if hasattr(intent, "value") else str(intent)
