# ============================================================================
# 草稿仓储（Repository）
#
# 职责边界与 EmailRepository 相同：只有这一层能碰 ORM，
# 对 service 暴露业务语义方法，返回/接收 domain 对象。
#
# 这张表的一个特点是「一封邮件可以有多条草稿」——
# 每次重新处理都 INSERT 一条新记录而不是 UPDATE 旧的，
# 于是所有取「当前草稿」的地方都必须显式排序取最新，
# 忘了排序就会拿到上一轮的旧内容。下面的 get_by_email_id 是唯一入口。
# ============================================================================

from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import DraftORM
from app.domain.draft import Draft


class DraftRepository:
    """草稿表的数据访问对象，一个实例绑定一个 AsyncSession。"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def save(self, draft: Draft) -> DraftORM:
        """新增一条草稿，返回入库后的 ORM 对象。

        注意是「新增」而不是 upsert：即便同一封邮件已经有草稿，
        这里也会插入一条新的，老草稿原样保留。
        context_sources 是 dict，交给 MySQL 的 JSON 列存，
        SQLAlchemy 会自动做序列化，不需要手动 json.dumps。
        """
        orm = DraftORM(
            id=draft.id, email_id=draft.email_id, content=draft.content,
            model_used=draft.model_used, tokens_used=draft.tokens_used,
            context_sources=draft.context_sources, version=draft.version,
        )
        self.db.add(orm)
        await self.db.commit()
        # 读回 INSERT 时生成的 created_at，
        # 调用方拿到的 ORM 因此是字段完整的
        await self.db.refresh(orm)
        return orm

    async def get_by_id(self, draft_id: str) -> Optional[DraftORM]:
        """按主键查单条，查不到返回 None。"""
        result = await self.db.execute(select(DraftORM).where(DraftORM.id == draft_id))
        return result.scalars().first()

    async def get_by_email_id(self, email_id: str) -> Optional[DraftORM]:
        """取某封邮件「当前生效」的草稿，即最新的那条。"""
        # 同一封邮件重新处理会产生多条草稿，必须按时间倒序取最新那条，
        # 否则详情页/审核台展示的会是上一轮的旧内容。
        #
        # 补充一点：created_at 在 MySQL 侧是 DATETIME，精度到秒。
        # 同一秒内产生的多条草稿，这里的先后顺序是不确定的
        # （数据库不保证同值行的返回次序）。实际流程中一条草稿的生成
        # 要经过两次大模型调用，耗时远超一秒，所以碰不到这种情况。
        result = await self.db.execute(
            select(DraftORM)
            .where(DraftORM.email_id == email_id)
            .order_by(DraftORM.created_at.desc())
        )
        # first() 只取排序后的第一条，但 SQL 本身没加 LIMIT 1，
        # 全部匹配行都会被取回来再丢弃。草稿数量是个位数，代价可以忽略。
        return result.scalars().first()

    async def list_all(self, limit: int = 20, offset: int = 0) -> list[DraftORM]:
        """分页列出草稿，按创建时间倒序。"""
        result = await self.db.execute(
            select(DraftORM)
            .order_by(DraftORM.created_at.desc())
            .offset(offset).limit(limit)
        )
        return list(result.scalars().all())

    async def update_content(self, draft_id: str, content: str, version: int) -> None:
        """覆盖草稿正文并推进版本号。

        version 由调用方算好传进来（现有版本 + 1），而不是在这里自增。
        这样调用方可以先读出旧版本、基于它做判断，再决定是否写入，
        仓储本身不参与业务决策。

        两个写入点会调它：
          - 详情页手动编辑草稿后保存
          - 审核环节「修改后通过」/「用改写内容重新打开」
        """
        await self.db.execute(
            update(DraftORM).where(DraftORM.id == draft_id)
            .values(content=content, version=version)
        )
        await self.db.commit()

    def to_domain(self, orm: DraftORM) -> Draft:
        """ORM -> domain。纯内存搬运，所以是同步方法。"""
        return Draft(
            id=orm.id, email_id=orm.email_id, content=orm.content,
            model_used=orm.model_used, tokens_used=orm.tokens_used,
            # JSON 列在值为 NULL 时读出来是 None，而 domain 里的类型是 dict，
            # 用 or {} 兜底，免得调用方 .get(...) 时炸在 NoneType 上
            context_sources=_as_sources(orm.context_sources),
            version=orm.version, created_at=orm.created_at,
        )

    async def get_by_ids(self, draft_ids: list[str]) -> dict[str, Draft]:
        if not draft_ids:
            return {}
        result = await self.db.execute(select(DraftORM).where(DraftORM.id.in_(draft_ids)))
        return {row.id: self.to_domain(row) for row in result.scalars().all()}


def _as_sources(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, list):
        return {"items": raw}
    return {}
