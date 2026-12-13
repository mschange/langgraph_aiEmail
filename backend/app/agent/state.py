"""流水线的状态定义：LangGraph 各节点共享、按字段传递的那份"数据行李"。

关键机制（LangGraph 0.2 的 StateGraph + pydantic 写法）：
每个字段自动变成一个"通道"（channel），默认语义是 LastValue——
某个节点返回 {"intent": x}，就把 intent 通道覆盖成 x，
没返回的字段原样保留。所以节点函数只需要返回"我改了哪几个字段"，
不必把整个 state 复制一份再返回。

这决定了两个写法上的约定：
1. 节点返回值必须是 dict（键为字段名），不能直接返回修改后的 state 对象；
2. 一个字段被多个节点写时，以最后一个写入的为准——
   本图里 status 就被 classify / draft / review 三个节点先后写过。

字段的默认值全部留空/零，这样"节点没跑到"和"跑到了但产出为空"
在日志里能区分开（前者保持默认值，后者是显式写入的空串）。
"""

from typing import Optional
from pydantic import BaseModel
from app.domain.email import EmailStatus, IntentType


class PipelineState(BaseModel):
    # --- 输入：由 ProcessService 从数据库读出后填入 ---
    email_id: str = ""
    email_subject: str = ""
    email_sender: str = ""
    email_body: str = ""

    # --- 流程推进过程中逐步写入的字段 ---
    # 状态由各节点写，但真正的落库由 ProcessService 负责——
    # state 里的 status 只是"跑到哪一步了"的标记，不是数据库里的那一列。
    status: EmailStatus = EmailStatus.PENDING
    # 意图识别的产出：类型、置信度、判断理由。
    # intent 为 None 表示分类这一步还没执行（区别于被判定为 unknown）。
    intent: Optional[IntentType] = None
    intent_confidence: float = 0.0
    # reason 是模型给出的自然语言解释。它不落库，只在本图内流转——
    # 主要用途是被 draft_node 拼进提示词，让回复能对症下药。
    intent_reason: str = ""
    # 检索（文档搜索 / BUG 跟踪）产出的上下文文本，会被拼进生成提示词。
    context: str = ""

    # 草稿生成的产出。draft_tokens 是这次调用消耗的 token 数，随草稿一起落库。
    draft_content: str = ""
    draft_tokens: int = 0

    # --- 跨层字段：图与落库层的交接位 ---
    # 建审核记录需要数据库会话（往 reviews 表插一行），而节点函数刻意不碰数据库，
    # 所以这个动作由 ProcessService 在 ainvoke 返回后完成，并回填到这两个字段：
    # review_id 接住新建记录的 id，final_content 表示"审核后确认的最终内容"。
    review_id: str = ""
    final_content: str = ""
    # 节点内部吞掉异常时可以往这里写错误说明，
    # 让"跑完了但有异常"这种情况在结果里留痕。
    error: str = ""
