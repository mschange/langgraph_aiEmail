# ============================================================================
# 邮件仓储（Repository）
#
# repository 是全项目唯一允许出现 ORM 和 SQL 表达式的地方。
# 它承担三件事：
#   1. 把 domain 对象 <-> ORM 对象互相转换（save / to_domain）
#   2. 封装查询条件，对外只暴露「按 id 查」「按状态列」这类业务语义方法
#   3. 控制提交时机（每个写方法自己 commit）
#
# 这样分层的效果：service 层拿到的是 domain.Email，完全不知道 SQLAlchemy 存在；
# ORM、数据库或表的存储形态发生变化时，改动被锁在这一个文件里，
# service 和 agent 一行都不用动。
# ============================================================================

from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import EmailORM
from app.domain.email import Email, EmailStatus, IntentType


class EmailRepository:
    """邮件表的数据访问对象。

    一个实例绑定一个 AsyncSession，也就是绑定「一次请求」。
    不要把它做成模块级单例——会话是有生命周期的，跨请求复用会导致
    在上一个请求已关闭的连接上执行 SQL。
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def save(self, email: Email) -> EmailORM:
        """新增一条邮件记录，返回入库后的 ORM 对象。

        这里做了几处 domain -> ORM 的「降维」，因为表的列类型比业务对象朴素：
          recipients  list[str] -> 逗号拼接的字符串（MySQL 侧是 TEXT）
          status      枚举      -> .value 字符串
          intent      枚举/None -> .value 字符串或 NULL
        """
        orm = EmailORM(
            id=email.id, uid=email.uid, subject=email.subject,
            sender=email.sender,
            # 收件人列表拍平成一个字符串存。
            # 邮件地址本身不允许出现未加引号的逗号，所以逗号是安全的分隔符。
            recipients=",".join(email.recipients),
            body_text=email.body_text, body_html=email.body_html,
            received_at=email.received_at, status=email.status.value,
            intent=email.intent.value if email.intent else None,
            intent_confidence=email.intent_confidence,
        )
        self.db.add(orm)
        # add 只是把对象放进 session 的待写集合，并不产生 SQL；
        # commit 才真正 flush + 提交事务
        await self.db.commit()
        # 再发一次 SELECT，把 INSERT 时由默认值生成的字段
        # （created_at / updated_at）读回对象。
        # 虽然 expire_on_commit=False 下这些值通常已经挂在对象上，
        # 但显式 refresh 能保证返回给调用方的 ORM 字段是完整的。
        await self.db.refresh(orm)
        return orm

    async def get_by_id(self, email_id: str) -> Optional[EmailORM]:
        """按主键查单条。

        scalars() 把结果从 Row 元组解包成 ORM 对象本身；
        first() 在查不到时返回 None（而不是像 one() 那样抛异常），
        由调用方决定「查不到」该报什么错。
        """
        result = await self.db.execute(
            select(EmailORM).where(EmailORM.id == email_id)
        )
        return result.scalars().first()

    async def get_by_uid(self, uid: str) -> Optional[EmailORM]:
        """按 IMAP UID 查。

        同步流程靠它做幂等：拉到一封邮件先查 UID 在不在库里，
        在就跳过，不在才插入。uid 列上有唯一索引作为最后一道保险，
        即使并发同步漏过了这次查询，插入时也会因唯一键冲突失败。
        """
        result = await self.db.execute(
            select(EmailORM).where(EmailORM.uid == uid)
        )
        return result.scalars().first()

    async def list_all(self, limit: int = 20, offset: int = 0) -> list[EmailORM]:
        """分页列出全部邮件，按创建时间倒序（新的在前）。

        limit/offset 组合而非游标分页：数据量在几万条以内时
        OFFSET 的性能足够，实现也最简单。
        """
        result = await self.db.execute(
            select(EmailORM)
            .order_by(EmailORM.created_at.desc())
            .offset(offset).limit(limit)
        )
        # list(...) 把 ScalarResult 物化成普通 list，
        # 避免调用方拿到一个只能迭代一次的游标对象
        return list(result.scalars().all())

    async def list_by_status(
        self, status: EmailStatus, limit: int = 50, offset: int = 0
    ) -> list[EmailORM]:
        """按状态筛选，前端的状态过滤下拉走的就是这个方法。"""
        result = await self.db.execute(
            select(EmailORM)
            # 列里存的是字符串，所以比较时用 .value 而不是枚举成员
            .where(EmailORM.status == status.value)
            .order_by(EmailORM.created_at.desc())
            .offset(offset).limit(limit)
        )
        return list(result.scalars().all())

    async def update_status(
        self, email_id: str, status: EmailStatus,
        intent: str = None, confidence: float = None,
    ) -> None:
        """更新状态，可选地同时写入意图识别结果。

        意图识别完成时会一次性把 status=processing、intent、confidence
        三个字段一起写掉，分成两次 UPDATE 的话中间状态会被别的请求读到。

        用 `if intent:` 而不是 `if intent is not None:`：
        空字符串也当作「没有要更新的意图」，避免把已有的意图覆盖成空。
        """
        values: dict = {"status": status.value}
        if intent:
            values["intent"] = intent
            values["intent_confidence"] = confidence
        await self.db.execute(
            update(EmailORM).where(EmailORM.id == email_id).values(**values)
        )
        await self.db.commit()

    def to_domain(self, orm: EmailORM) -> Email:
        """ORM -> domain 的反向转换。

        同步方法而不是 async：纯内存字段搬运，没有任何 IO，
        标成 async 只会让调用方白白多写一个 await。

        三处「升维」正好对应 save 里的降维，另外补了两个空值兜底：
        """
        return Email(
            id=orm.id, uid=orm.uid, subject=orm.subject, sender=orm.sender,
            # 空字符串 split 会得到 [""]（一个含空串的单元素列表），
            # 所以先判空，让「没有收件人」老老实实表示成 []
            recipients=orm.recipients.split(",") if orm.recipients else [],
            body_text=orm.body_text, body_html=orm.body_html,
            received_at=orm.received_at,
            # 字符串转回枚举。如果库里有枚举未定义的值（比如手工改过数据），
            # 这里会抛 ValueError——这是想要的行为，脏数据应该显式失败
            # 而不是悄悄变成一个未知状态往下流
            status=EmailStatus(orm.status),
            intent=IntentType(orm.intent) if orm.intent else None,
            # 列允许 NULL，用 or 兜成 0.0，让 domain 对象里的类型始终是 float
            intent_confidence=orm.intent_confidence or 0.0,
            created_at=orm.created_at, updated_at=orm.updated_at,
        )

    async def count(self, status: EmailStatus | None = None) -> int:
        """列表分页需要总数。status 为空时统计全部邮件。"""
        from sqlalchemy import func

        stmt = select(func.count()).select_from(EmailORM)
        if status is not None:
            stmt = stmt.where(EmailORM.status == status.value)
        result = await self.db.execute(stmt)
        return int(result.scalar_one())

    async def get_by_ids(self, email_ids: list[str]) -> dict[str, Email]:
        if not email_ids:
            return {}
        result = await self.db.execute(select(EmailORM).where(EmailORM.id.in_(email_ids)))
        return {row.id: self.to_domain(row) for row in result.scalars().all()}
