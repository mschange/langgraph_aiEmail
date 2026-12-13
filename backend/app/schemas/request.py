# ============================================================================
# 请求入参模型
#
# 这里定义 HTTP 请求体（和成组的查询参数）的形状。
# 路由函数把它们声明成参数类型，FastAPI 会自动完成三件事：
#   1. 从请求里解析 JSON
#   2. 按字段类型和约束做校验
#   3. 校验失败时抛 RequestValidationError，由全局处理器
#      翻译成统一信封 + 逐字段错误明细
# 于是路由里不需要写任何「参数是否存在、类型对不对」的判断。
#
# 与 domain 模型的分工：
#   schemas 是「对外契约」，字段名和可选性由前端需要什么决定；
#   domain 是「内部业务对象」，字段由业务逻辑需要什么决定。
# 两者刻意不共用一个类——共用之后，改一次接口字段就会牵动内部逻辑，
# 反过来内部加个字段也会不知不觉暴露到公网接口上。
# ============================================================================

from pydantic import BaseModel
from typing import Optional


class EmailListQuery(BaseModel):
    """邮件列表的查询参数集合。

    全部字段可选：不传就是「不过滤 + 第一页」。
    """
    status: Optional[str] = None    # 按状态筛选，取值见 EmailStatus
    intent: Optional[str] = None    # 按意图筛选，取值见 IntentType
    page: int = 1                   # 页码，从 1 开始（不是 0）
    page_size: int = 20             # 每页条数


class SyncEmailsRequest(BaseModel):
    """手动触发 IMAP 同步的请求体。"""
    # 本次最多拉取多少封。
    # 设上限是为了防止一次把整个邮箱拖下来：IMAP 是逐封 FETCH 的，
    # 数量大了请求会跑很久，前端早就超时了。
    limit: int = 50


class ProcessEmailRequest(BaseModel):
    """触发单封邮件走完整 LangGraph 流程的请求体。

    邮件 id 走路径参数，所以模型本身没有字段。
    保留这个空模型，是为了把接口形状固定成 POST + JSON body：
    开关类字段（比如「指定模型」）直接挂在这里，
    调用方的请求方式不用变。
    """
    pass


class DraftUpdateRequest(BaseModel):
    """编辑草稿正文的请求体。"""
    # 必填且不给默认值：这个接口的唯一目的就是改正文，
    # 允许缺省等于允许发一个什么都不做的请求。
    # 允许空字符串——把草稿清空是合法操作。
    content: str


class ReviewApproveRequest(BaseModel):
    """审核通过的请求体。"""
    # 人工改写后的正文。传值表示「修改后通过」，
    # 不传表示原样通过；service 据此决定要不要更新草稿并推进 version。
    modified_content: Optional[str] = None
    # 审核意见。改动过正文时前端会自动填一句说明，纯通过时为空。
    comment: str = ""
    reviewer: str = ""


class ReviewRejectRequest(BaseModel):
    """审核拒绝的请求体。"""
    # 拒绝理由。给默认空串而不是必填，是为了让「快速拒绝」不需要额外输入；
    # 理由会留在审核记录里，用于事后回溯和「重新打开」时的参考。
    # 产品上拒绝仍然要填理由，由 service 再校验一次。
    comment: str = ""
    reviewer: str = ""


class ReviewReopenRequest(BaseModel):
    """把已拒绝的审核退回待审核队列的请求体。"""
    # 传 content 表示用人工修改后的正文覆盖草稿；不传则原样退回待审核队列
    content: Optional[str] = None
    comment: str = ""
