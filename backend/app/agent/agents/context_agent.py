"""节点二（条件分支）：按意图获取外部上下文。

它只在 intent 是 doc_search 或 bug_track 时才被路由到（见 graph.py），
所以函数里不用再判断"要不要检索"——路由已经决定了。
这里的 if/elif 是决定"检索什么"：文档搜索和 BUG 跟踪是两个不同的数据源。

本节点是「意图 → 上下文」的契约点：两个分支各自把该意图对应的
素材拼成一段可直接嵌进提示词的文本。只要保持"返回的是一段拼好的
文本"这个契约不变，下游的 draft_node 与提示词模板都不用动。
"""

from app.agent.state import PipelineState
from app.domain.email import IntentType


async def context_node(state: PipelineState) -> dict:
    """根据意图获取上下文（文档搜索 / BUG 跟踪）"""
    if state.intent == IntentType.DOC_SEARCH:
        # 文档搜索分支：以邮件主题作为检索关键词，拼成上下文段落
        context = f"[文档搜索] 关键词: {state.email_subject}"
    elif state.intent == IntentType.BUG_TRACK:
        # BUG 跟踪分支：同样以邮件主题为检索入口
        context = f"[BUG跟踪] 关键词: {state.email_subject}"
    else:
        # 兜底分支。正常情况下路由不会把其他意图送到这里，
        # 但节点函数保持"任何输入都有确定输出"更稳妥——
        # 路由规则若调整，空上下文也比抛异常好。
        context = ""
    return {"context": context}
