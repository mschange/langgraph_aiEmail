"""节点四：创建审核单（阶段转换）。

它是图的终点（create_review -> END），函数体只做一件事：
把状态标成 draft_ready，表示"草稿已就绪、进入待审核"。

真正往 reviews 表插记录的动作由 ProcessService 在 ainvoke 返回后完成——
新建审核记录需要数据库会话（AsyncSession 是请求级依赖），
而节点函数的约定是不碰数据库。本节点在图里承担的是阶段转换：
让"草稿生成完 -> 进入待审核"这一步在图上可见、可观测
（有节点名、有执行耗时），而不是消失在普通的函数调用链里。
"""

from app.agent.state import PipelineState


async def review_node(state: PipelineState) -> dict:
    """创建审核记录，等待人工确认"""
    return {"status": "draft_ready"}
