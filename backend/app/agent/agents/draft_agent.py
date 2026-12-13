"""节点三：生成回复草稿。

它是"节点只做转换、不做持久化"这条约定的样板：
本节点把 state 里的原始字段重组成 DraftService 需要的两个对象
（Email 领域对象 + intent_result 字典），拿到结果后把内容写回 state 的
draft_content / draft_tokens 两个字段，草稿本身并不在这里落库——
落库发生在 ProcessService 拿到 ainvoke 的最终结果之后。

为什么要重建一个 Email 而不是把整个 state 传下去：
DraftService 的契约是"接收领域对象"，它不该知道自己被一个图调用。
反过来 state 里也没有 Email 类型的字段——状态字段保持扁平的基本类型，
图的状态才能在日志、序列化等场景里保持简单。
"""

from app.agent.state import PipelineState
from app.services.draft_service import DraftService
from app.domain.email import Email

# 模块级单例。DraftService 是无状态的（不持数据库会话、不持连接），
# 整个进程共用一个实例即可。
_draft_svc = DraftService()


async def draft_node(state: PipelineState) -> dict:
    # 只填 DraftService 用得到的三个字段。id 传进去是为了让领域对象
    # 内部字段完整（Email 的 id 有默认值，不传也行，但显式传更清楚）。
    # body_text 用 state.email_body——注意 ProcessService 塞进来的
    # 是库里存的纯文本正文，不含 HTML。
    email = Email(
        id=state.email_id, subject=state.email_subject,
        sender=state.email_sender, body_text=state.email_body,
    )
    # 把 state 里三个分散的意图字段重新组装成字典，
    # 形状要严格匹配 DraftService.generate 的预期
    # （它按 intent_result["intent"] / .get("reason") 取值）。
    intent_result = {
        "intent": state.intent,
        "reason": state.intent_reason,
    }
    # 这里不接异常。DraftService 内部已经 log + raise，
    # 异常会沿 ainvoke 冒泡到 ProcessService 的 try 块里，
    # 由它统一做状态回滚（processing -> pending）和错误包装。
    # 节点层再包一层 try 只会让错误信息多绕一道。
    result = await _draft_svc.generate(email, intent_result, state.context)
    return {
        "draft_content": result["content"],
        "draft_tokens": result["tokens_used"],
        # 写的是字符串 "draft_ready"，而 state.status 声明为 EmailStatus 枚举——
        # 这是可以的：pydantic 在校验时会把字符串按值转换成枚举成员。
        # 之所以这里写字符串而不是 EmailStatus.DRAFT_READY：
        # 想让节点函数尽量不依赖领域类型，保持"纯数据进、纯数据出"。
        "status": "draft_ready",
    }
