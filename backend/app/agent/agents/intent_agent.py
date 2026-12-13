"""节点一：意图识别。

它是图的入口节点（START 指向这里），也是整条流水线的分岔点——
输出决定下一步是去检索上下文还是直接生成草稿。

本模块与 app.services 之间存在双向引用（它用 IntentService，
而 services 里的 ProcessService 要用整个 pipeline），
但这条引用链是安全的：从 app.main 或 app.services 进入时，
services 包会先完成初始化，agent 里的引用拿到的是成品。
只有当"第一条语句就是 from app.agent import pipeline"时才会撞上
半初始化错误——写测试脚本时注意先后顺序即可。
"""

from app.agent.state import PipelineState
from app.services.intent_service import IntentService
from app.domain.email import Email

# 与 DraftService 同理：无状态，模块级单例即可。
_intent_svc = IntentService()


async def intent_node(state: PipelineState) -> dict:
    # 用 state 里的四个输入字段重建领域对象。
    # 与 draft_node 一样，这是"状态是扁平数据、领域对象在节点内临时构造"
    # 这条约定的体现——图的状态里不出现自定义类型。
    email = Email(
        id=state.email_id, subject=state.email_subject,
        sender=state.email_sender, body_text=state.email_body,
    )
    # IntentService.classify 自身做了兜底：调用失败时返回
    # {"intent": UNKNOWN, "confidence": 0.0, "reason": 错误信息}，
    # 不会抛异常。所以这里不需要 try——
    # 分类失败不阻断流水线，照常走"直接生成草稿 + 人工审核"的路径。
    result = await _intent_svc.classify(email)
    return {
        "intent": result["intent"],
        "intent_confidence": result["confidence"],
        # reason 会被后续的 draft_node 拼进提示词，
        # 它不落库、只在图内流转（state 里有对应字段）。
        "intent_reason": result["reason"],
        # 把状态标记为"处理中"。这里的状态值只影响 state 内部，
        # 数据库里的 emails.status 由 ProcessService 单独维护，
        # 两者不会互相覆盖（进程内的 state 是临时的，跑完即弃）。
        "status": "processing",
    }
