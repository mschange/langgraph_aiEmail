# ============================================================================
# 响应出参模型（DTO）
#
# 这些类定义「接口对外暴露哪些字段」。它们和 domain 模型长得很像但不是一回事：
# domain 里有的字段，未必适合给前端（比如 HTML 原文）；
# 前端需要的字段，也可能要跨表拼装（比如审核卡片上同时要显示邮件主题）。
# DTO 就是这个「裁剪 + 拼装」结果的形状。
#
# 统一约定：service 层把 DTO 用 model_dump() 转成 dict 再交给路由，
# 路由塞进 Result.ok(...)，最终由 pydantic 序列化成 JSON。
# datetime 字段会被序列化成 ISO 8601 字符串，前端直接 new Date(...) 就能用。
# ============================================================================

from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Any, Generic, Optional, TypeVar
from datetime import datetime

T = TypeVar("T")


class EmailDTO(BaseModel):
    """邮件列表 / 详情页的出参。

    刻意不包含 body_html：
      1. HTML 正文是外部邮件的原始内容，可能带 <script>、外链图片、
         追踪像素，直接返回给前端渲染等于把 XSS 的口子开在自己系统上；
      2. 体积往往是纯文本的数倍，列表接口带上它会显著拖慢响应。
    界面展示和喂给大模型都用 body_text。

    这个类没有配 from_attributes，因为实例是 service 手工构造的：
    draft_id / draft_content 来自另一张表，无法靠属性名映射从单个 ORM 拿到。
    """
    id: str
    uid: str
    subject: str
    sender: str                 # 发件人原文，可能带显示名
    recipients: list[str]
    body_text: str
    received_at: Optional[datetime]
    status: str                 # 状态字符串，前端据此映射 Tag 颜色
    intent: Optional[str]       # 未处理过的邮件是 null
    intent_confidence: float
    created_at: Optional[datetime]
    # 关联的最新草稿。有默认值，因为列表接口不会去查草稿表，
    # 只有详情页才填这两个字段
    draft_id: Optional[str] = None
    draft_content: Optional[str] = None
    # 投递前从发件人原文解析出的地址。审核确认框要展示真实收件人。
    reply_to: str = ""


class DraftDTO(BaseModel):
    """草稿出参。"""
    # from_attributes=True 打开「按属性名从任意对象取值」的能力，
    # 于是可以直接 DraftDTO.model_validate(orm) 把 ORM 对象转成 DTO，
    # 不必逐字段手写构造。pydantic v2 里这是 v1 的 orm_mode 的替代写法。
    #
    # protected_namespaces=() 关掉 `model_` 前缀保护，
    # 否则 model_used 这个字段名每次都会触发一条 UserWarning
    # （理由同 domain/draft.py）。
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: str
    email_id: str
    content: str
    model_used: str
    tokens_used: int
    version: int                # >1 说明这条草稿被人工改过
    created_at: Optional[datetime]
    context_sources: Optional[Any] = None


class ReviewDTO(BaseModel):
    """审核记录出参。

    比 ReviewORM 多出三个字段：draft_content、email_subject、email_sender。
    审核台的一张卡片要同时展示「这封邮件是什么」和「AI 写了什么回复」，
    数据分散在 reviews / drafts / emails 三张表里。
    与其让前端发三次请求再自己拼，不如后端一次查齐——
    这也是 DTO 存在的意义之一：出参形状服务于界面，不必服从表结构。
    """
    model_config = ConfigDict(from_attributes=True)

    id: str
    draft_id: str
    reviewer: str
    action: Optional[str]       # null 表示待审核
    comment: str

    @field_validator("reviewer", "comment", mode="before")
    @classmethod
    def _blank(cls, value):
        # 库里这两列允许 NULL。model_validate(orm) 读到 None 时按空串处理，
        # 否则整份待审列表会因为一条空意见校验失败。
        return "" if value is None else value
    reviewed_at: Optional[datetime]
    # 以下三项由 service 关联查询后填充，ORM 上没有对应列，
    # 所以必须给默认值：model_validate(orm) 时这三个属性取不到，
    # 没有默认值就会直接校验失败
    draft_content: Optional[str] = None
    email_subject: Optional[str] = None
    email_sender: Optional[str] = None


class PipelineResultDTO(BaseModel):
    """LangGraph 全流程跑完后的结果摘要。

    一次处理会连带产生意图、草稿、审核记录三样东西，
    前端点「处理」按钮后需要一次性拿到这些结果来刷新界面，
    所以用一个扁平结构返回，而不是让它再去查三个接口。
    """
    email_id: str
    intent: Optional[str]
    intent_confidence: float
    draft_content: str          # 生成出来的草稿正文，前端直接展示
    review_id: str              # 新建的审核记录 id，可用于跳转到审核台


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class EmailDetailDTO(BaseModel):
    email: EmailDTO
    draft: Optional[DraftDTO] = None
    review: Optional[ReviewDTO] = None


class ReviewListItemDTO(BaseModel):
    review: ReviewDTO
    draft: DraftDTO
    email: EmailDTO


class SyncResultDTO(BaseModel):
    fetched: int
    created: int
    skipped: int


class EmailConfigDTO(BaseModel):
    imap_host: str
    imap_port: int
    imap_user: str
    imap_folder: str
    imap_password_configured: bool
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_from: str
    smtp_password_configured: bool


class AIConfigDTO(BaseModel):
    provider: str = "deepseek"
    base_url: str
    model: str
    api_key_configured: bool = Field(description="只表示是否已配置，不回传密钥")
