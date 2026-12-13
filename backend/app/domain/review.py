# ============================================================================
# 审核领域模型
#
# 「AI 生成 + 人工把关」这个把关动作的载体。
# 生成草稿的同时就会建一条审核记录，action 留空表示还在待审核队列里；
# 人工点了通过/拒绝之后 action 才被填上，记录同时变成一条不可变的操作留痕。
#
# 审核记录和草稿是一对一（数据库层靠 reviews.draft_id 的唯一约束兜住）。
# 之所以不设计成「一条草稿多条审核历史」：重新处理邮件时会生成新草稿，
# 新草稿配新的审核记录，历史自然按草稿分条保存，不需要在单条草稿上叠历史。
# ============================================================================

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field

import uuid


class ReviewAction(str, Enum):
    """审核动作。继承 str 的理由同 EmailStatus：
    成员本身就是字符串，可直接入库、可直接 JSON 序列化、可与裸字符串比较。
    """

    APPROVED = "approved"      # 原样通过并发送
    REJECTED = "rejected"      # 拒绝，邮件状态回退为 rejected
    MODIFIED = "modified"      # 人工改写后通过


class Review(BaseModel):
    """一条审核记录。"""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    # 被审核的草稿 id，数据库层有唯一约束
    draft_id: str = ""
    # 审核人标识。由调用审核接口的一方传入并落库，
    # 用于在操作留痕里标明"这一审是谁做的"
    reviewer: str = ""
    # None 表示「还没审」，这正是待审核队列的筛选条件
    action: Optional[ReviewAction] = None
    # 人工改写后的正文。只在改动过时才写值，
    # 用 None 而不是空字符串来区分「没改」和「改成了空」
    modified_content: Optional[str] = None
    # 审核意见 / 拒绝理由。拒绝时前端会要求填写，用于事后回溯
    comment: str = ""
    # 审核完成时间。被拒绝的记录「重新打开」退回待审核时，
    # 这个字段会连同 action 一起置回 None，使它重新出现在待审核队列里
    reviewed_at: Optional[datetime] = None
