"""流水线的图定义：把四个节点连成一条有分支的执行路径。

图的结构（与流程图一一对应）：

    START
      |
      v
    classify ──┬── intent 是 doc_search / bug_track ──> gather_context ──┐
               |                                                          |
               └── 其他（general / unknown）──────────────────────────────┤
                                                                          v
                                                                  generate_draft
                                                                          |
                                                                          v
                                                                  create_review -> END

三个实现要点：

1. 条件分支用 add_conditional_edges 声明。
   路由函数 route_after_intent 只负责"返回一个字符串标签"，
   标签到目标节点的映射由第三个参数（字典）给出——
   路由函数不直接返回节点名，是为了让图的结构集中在一处可读，
   而不是散落在各个函数里。

2. 图的入口是 START 常量而不是"第一个 add 的节点"。
   add_node 的先后顺序不影响执行顺序，执行顺序完全由 add_edge 决定。

3. compile() 按「单次执行」语义编译，不传 checkpointer。
   每次 ainvoke 都是全新的一趟、跑完即弃，正好匹配"一封邮件一趟"的场景；
   checkpointer + thread_id 是"中断后从断点继续跑"这类能力才需要的设施，
   不属于一次性流程的范畴。
"""

from typing import Literal
from langgraph.graph import StateGraph, START, END
from app.agent.state import PipelineState
from app.domain.email import IntentType
from app.agent.agents.intent_agent import intent_node
from app.agent.agents.context_agent import context_node
from app.agent.agents.draft_agent import draft_node
from app.agent.agents.review_agent import review_node


def route_after_intent(state: PipelineState) -> Literal["gather_context", "generate_draft"]:
    """意图识别的路由：需要外部信息才去检索，否则直接生成。

    返回值的类型标注写成 Literal 而不是 str：它的取值必须严格等于
    下面 add_conditional_edges 映射字典里的键，用 Literal 能让类型检查器
    在写错标签时直接报错，而不是等到运行时才抛"未映射的路由结果"。

    doc_search 与 bug_track 走 gather_context 分支；
    general（一般沟通）和 unknown（判不出来）直接进生成——
    对 unknown 的处理是"照常生成草稿、由人工审核环节兜底"，
    而不是提前拦截。理由：审核环节本来就要人过目，
    多一道自动拦截只会让邮件多停一步，收益不大。
    """
    if state.intent in (IntentType.DOC_SEARCH, IntentType.BUG_TRACK):
        return "gather_context"
    return "generate_draft"


def build_graph():
    graph = StateGraph(PipelineState)

    # 节点名（第一个参数）是图内部的标识，也是日志、报错里出现的名字。
    # 这里刻意与函数名区分开：函数叫 intent_node（强调"它是一个节点"），
    # 图里的名字叫 "classify"（强调"它干的是分类这件事"），
    # 报错信息里出现 "classify" 比 "intent_node" 更贴近业务语义。
    graph.add_node("classify", intent_node)
    graph.add_node("gather_context", context_node)
    graph.add_node("generate_draft", draft_node)
    graph.add_node("create_review", review_node)

    graph.add_edge(START, "classify")
    # 条件边的写法：第二个参数是路由函数，第三个参数把路由函数
    # 返回的标签映射到实际节点名。这里键值同名，保留映射是为了
    # 让"有哪些可能去向"一眼可见——分支增删也只改这一个字典。
    graph.add_conditional_edges("classify", route_after_intent, {
        "gather_context": "gather_context",
        "generate_draft": "generate_draft",
    })
    graph.add_edge("gather_context", "generate_draft")
    graph.add_edge("generate_draft", "create_review")
    graph.add_edge("create_review", END)

    return graph.compile()


# 模块级单例：图的编译（compile）有一定的构建开销，
# 而图定义本身是不可变的，编译一次全程复用即可。
# 每次请求重新 compile 属于纯粹的性能浪费。
pipeline = build_graph()
