# ============================================================================
# 邮件领域模型
#
# domain 层放的是「纯业务对象」：只有 pydantic 模型和枚举，
# 不依赖数据库、不依赖 FastAPI、不依赖任何外部服务。
#
# 它和 db/models.py 里的 ORM 是三套并存的表示，各管一段：
#
#   domain.Email   业务代码之间传递的对象（service、agent 用它）
#   db.EmailORM    跟 MySQL 表结构一一对应，只在 repository 里出现
#   schemas.*      HTTP 边界上的入参/出参，字段是「对外暴露什么」的子集
#
# 看起来重复，但这是刻意的：
#   ORM 一改字段就会牵动业务逻辑，出参一改就会影响前端契约。
# 中间隔一层 domain 对象之后，表结构调整只影响 repository 的转换代码，
# 接口字段调整只影响 schemas，两边不会互相牵连。
# ============================================================================

# 让本文件里的类型注解全部延迟求值（PEP 563）。
# 直接好处是可以写前向引用、以及类之间互相引用时不必担心定义顺序。
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field

import uuid


class EmailStatus(str, Enum):
    """邮件状态机的全部取值。

    继承 str 是关键：这样每个成员本身就是一个字符串，
      - 可以直接写进 MySQL 的 VARCHAR 列，不需要 .value
      - JSON 序列化出来是 "pending" 而不是 "EmailStatus.PENDING"
      - `status == "pending"` 这种和裸字符串的比较成立

    状态流转（正常路径）：
        pending -> processing -> draft_ready -> reviewed -> sent
    分支：
        draft_ready --拒绝--> rejected --重新处理--> pending/processing
        任意状态 --人工忽略--> ignored

    值一旦入库就成为历史数据的一部分，改动字符串等于让老数据对不上枚举，
    所以只允许新增成员，不允许改已有成员的取值。
    """

    PENDING = "pending"            # 已同步入库，尚未走 AI 流程
    PROCESSING = "processing"      # LangGraph 流程执行中
    DRAFT_READY = "draft_ready"    # 草稿已生成，等待人工审核
    REVIEWED = "reviewed"          # 审核通过，尚未发送
    SENT = "sent"                  # 已投递（终态）
    REJECTED = "rejected"          # 审核被拒，可改写后重开或重跑 AI
    IGNORED = "ignored"            # 人工判定无需回复（终态）


class IntentType(str, Enum):
    """意图识别的结果分类，决定流程走哪条上下文分支。

    doc_search / bug_track 会去检索外部知识再喂给生成环节，
    general 直接生成，unknown 表示模型也判断不了。
    """

    DOC_SEARCH = "doc_search"      # 对方在要文档/资料/使用说明
    BUG_TRACK = "bug_track"        # 对方在问缺陷状态/报错
    GENERAL = "general"            # 一般沟通、问候、通知
    UNKNOWN = "unknown"            # 无法判断


class Email(BaseModel):
    """一封邮件的业务对象。

    所有字段都有默认值，因此 `Email()` 是合法的空对象。
    这让「先建对象再逐字段填充」（IMAP 解析就是这么做的）成为可能，
    不必在构造函数里凑齐十几个参数。
    """

    # default_factory 而不是 default：
    # default 的值在类定义时只求值一次，所有实例会共享同一个 id；
    # default_factory 传的是可调用对象，每次实例化都重新调用，
    # 于是每个 Email 拿到一个真正唯一的 UUID。
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))

    # 163 邮箱侧的 IMAP UID，同步时靠它去重（表上有唯一索引）
    uid: str = ""
    subject: str = ""
    # 发件人原文，可能是「显示名 <地址>」形式，投递前必须 parseaddr 取裸地址
    sender: str = ""
    # 可变默认值 [] 在 pydantic 里是安全的：
    # 框架会为每个实例深拷贝默认值，不存在 dataclass 那种共享列表的问题
    recipients: list[str] = []
    body_text: str = ""            # 纯文本正文，是喂给 LLM 的那一份
    body_html: str = ""            # HTML 正文，仅留档展示
    received_at: Optional[datetime] = None

    # 枚举成员本身就是字符串（因为继承了 str），所以这里当默认值直接用没问题
    status: EmailStatus = EmailStatus.PENDING
    # 未处理过的邮件没有意图，用 None 而不是 UNKNOWN 区分
    # 「还没识别」和「识别了但判断不出来」是两件事
    intent: Optional[IntentType] = None
    intent_confidence: float = 0.0

    # 这两个时间由数据库/仓储层填，业务代码构造对象时留空即可
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


def extract_address(raw: str | None) -> str:
    """从「显示名 <地址>」里取出真正的投递地址。发信只认这个值。"""
    import re
    from email.utils import parseaddr

    _, addr = parseaddr(raw or "")
    addr = (addr or "").strip()
    if addr:
        return addr
    fallback = (raw or "").strip()
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", fallback):
        return fallback
    return ""
