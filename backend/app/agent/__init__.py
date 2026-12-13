"""agent 包：LangGraph 流水线的对外出口。

只暴露两个名字，这是刻意的收口：
- PipelineState：调用方构造输入时用的状态对象；
- pipeline：编译好的图，直接 await pipeline.ainvoke(state) 即可。

调用方（ProcessService）不需要知道图里有哪些节点、怎么连线：
调整流程（增删节点、改连线）只动 graph.py，调用方一行都不用动。
"""

from app.agent.state import PipelineState
from app.agent.graph import pipeline

__all__ = ["PipelineState", "pipeline"]
