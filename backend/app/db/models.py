# ============================================================================
# ORM 模型定义
#
# 三张表对应流程里的三类实体，关系是：
#
#   emails ──1:N──> drafts ──1:1──> reviews
#
# 一封邮件可以有多条草稿（每次「重新处理」都会新增一条，取最新的那条为准），
# 但一条草稿只对应一条审核记录（靠 reviews.draft_id 的唯一约束保证）。
#
# 下面几个贯穿全表的写法，都是为了绕开具体的坑，改动前先看清理由：
#
# 1. 主键用 String(36) 存 UUID，而不是自增整数。
#    MySQL 没有原生 UUID 类型，只能定长字符串存。选 UUID 而不是自增的原因：
#    自增 id 在「先本地生成对象再入库」的场景下拿不到值，
#    而 UUID 可以在 Python 侧先生成、马上用于关联，不必等一次 INSERT 往返；
#    另外 id 会出现在 URL 和日志里，自增号等于把业务量暴露给外部。
#
# 2. 不声明 ForeignKey，也不配 relationship。
#    关联全靠 email_id / draft_id 这两个字符串字段，由应用层（repository/service）
#    维护。代价是数据库不会阻止孤儿记录（删了邮件、草稿还在）；
#    换来的是建表和造测试数据都不受外键顺序约束，
#    而且本项目从不用 ORM 的 join 加载，FK 带来的自动关系映射用不上。
#
# 3. 时间字段用 DateTime（不带 timezone=True），存的值一律是 UTC。
#    MySQL 的 DATETIME 本身不记时区，加 timezone=True 也不会真的存时区信息，
#    只会让人误以为存了。所以约定「列里是 UTC，展示层负责转本地时区」。
#
# 4. 默认值写成 lambda 而不是直接调函数。
#    default=datetime.now(timezone.utc) 会在模块加载时求值一次，
#    之后所有 INSERT 都拿同一个时间戳；
#    default=lambda: datetime.now(timezone.utc) 传的是可调用对象，
#    SQLAlchemy 每次插入时才调用它，这才是想要的行为。
#
# 5. 每个 Column 都带 comment。
#    这些注释会随 create_all 一起写进 MySQL 的表结构，
#    在 Navicat / DBeaver 或 SHOW FULL COLUMNS 里能直接看到，
#    等于把字段字典放进了数据库本身，不依赖外部文档。
# ============================================================================

from sqlalchemy import Column, String, Text, DateTime, Float, Integer, JSON
from sqlalchemy.dialects.mysql import VARCHAR
from datetime import datetime, timezone
from app.db.mysql import Base


class EmailORM(Base):
    """邮件主表：一封从 163 邮箱同步下来的原始邮件。"""

    __tablename__ = "emails"
    __table_args__ = {"comment": "邮件主表，IMAP 同步下来的原始邮件"}

    id = Column(String(36), primary_key=True, comment="主键 UUID")
    uid = Column(VARCHAR(64), unique=True, nullable=False, index=True,
                 comment="163 邮箱的 IMAP UID，同步时按此去重")
    subject = Column(VARCHAR(512), default="", comment="邮件主题")
    sender = Column(VARCHAR(256), default="",
                    comment="发件人原文，可能是「显示名 <地址>」格式，投递前需 parseaddr")
    recipients = Column(Text, default="", comment="收件人列表，多个以英文逗号分隔存储")
    body_text = Column(Text, default="", comment="纯文本正文，意图识别与草稿生成的输入")
    body_html = Column(Text, default="", comment="HTML 正文，仅留档展示用")
    received_at = Column(DateTime, nullable=True, comment="邮件接收时间，取自 IMAP Date 头")
    status = Column(VARCHAR(20), default="pending", index=True,
                    comment="状态机: pending/processing/draft_ready/reviewed/sent/rejected/ignored")
    intent = Column(VARCHAR(50), nullable=True,
                    comment="识别意图: doc_search/bug_track/general/unknown，未处理时为 NULL")
    intent_confidence = Column(Float, default=0.0, comment="意图置信度，取值 0~1")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc),
                        comment="记录创建时间(UTC)")
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc),
                        comment="记录最后更新时间(UTC)")


class DraftORM(Base):
    """AI 回复草稿：一封邮件可因「重新处理」产生多条，取 created_at 最新的为准。"""

    __tablename__ = "drafts"
    __table_args__ = {"comment": "AI 生成的回复草稿"}

    id = Column(String(36), primary_key=True, comment="主键 UUID")
    email_id = Column(String(36), nullable=False, index=True,
                      comment="关联 emails.id，一封邮件可有多条草稿（重新处理产生）")
    content = Column(Text, default="", comment="回复草稿正文")
    model_used = Column(VARCHAR(50), default="deepseek-chat", comment="生成该草稿所用的模型名")
    tokens_used = Column(Integer, default=0, comment="本次生成消耗的 token 数")
    context_sources = Column(JSON, nullable=True,
                             comment="引用的上下文来源（文档搜索/BUG 跟踪命中结果），JSON 结构")
    version = Column(Integer, default=1, comment="草稿版本号，每次人工修改 +1")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc),
                        comment="创建时间(UTC)，同一邮件下按此倒序取最新草稿")


class ReviewORM(Base):
    """人工审核记录：与草稿一对一，action 为 NULL 表示仍在待审核队列。"""

    __tablename__ = "reviews"
    __table_args__ = {"comment": "人工审核记录，与 drafts 一对一"}

    id = Column(String(36), primary_key=True, comment="主键 UUID")
    draft_id = Column(String(36), nullable=False, unique=True, index=True,
                      comment="关联 drafts.id，唯一约束保证一条草稿只有一条审核记录")
    reviewer = Column(VARCHAR(128), default="", comment="审核人标识")
    action = Column(VARCHAR(20), nullable=True,
                    comment="审核动作: approved/rejected/modified；NULL 表示待审核")
    modified_content = Column(Text, nullable=True, comment="审核时人工修改后的正文，未改动则为 NULL")
    comment = Column(Text, default="", comment="审核意见 / 拒绝理由")
    reviewed_at = Column(DateTime, nullable=True,
                         comment="审核完成时间(UTC)，重新打开待审核时会置回 NULL")
