# ============================================================================
# 审核仓储（Repository）
#
# 职责边界与其他仓储一致：只有这一层能碰 ORM。
#
# 这张表的核心语义是「action 为 NULL 就是待审核」：
#   生成草稿时插入一条 action=NULL 的记录 -> 进入待审核队列
#   人工通过/拒绝                        -> action 被填上，离开队列
#   被拒绝的记录「重新打开」              -> action 清回 NULL，重新进队列
# 所以 list_pending 和 clear_action 是一对互逆操作。
# ============================================================================

from typing import Optional

from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import DraftORM, EmailORM, ReviewORM
from app.db.mysql import naive_utc
from app.domain.review import Review, ReviewAction


class ReviewRepository:
    """审核表的数据访问对象，一个实例绑定一个 AsyncSession。"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def save(self, review: Review) -> ReviewORM:
        """新增一条审核记录（初始 action 为 NULL，即待审核）。

        刻意不写 action / modified_content / comment / reviewed_at：
        这四个字段属于「审核结果」，只有人工操作之后才该有值。
        插入时就填上会让记录直接跳过待审核队列。

        draft_id 上有唯一约束，同一条草稿重复提交审核会触发
        IntegrityError，由全局处理器翻译成 DUPLICATE_ENTRY 响应。
        """
        orm = ReviewORM(
            id=review.id, draft_id=review.draft_id, reviewer=review.reviewer,
        )
        self.db.add(orm)
        await self.db.commit()
        await self.db.refresh(orm)
        return orm

    async def get_by_id(self, review_id: str) -> Optional[ReviewORM]:
        """按主键查单条，审核接口的入参就是这个 id。"""
        result = await self.db.execute(select(ReviewORM).where(ReviewORM.id == review_id))
        return result.scalars().first()

    async def get_by_draft_id(self, draft_id: str) -> Optional[ReviewORM]:
        """按草稿反查审核记录。

        详情页拿到的是 draft_id，但要展示/操作审核状态，就靠这个方法转换。
        draft_id 唯一，所以最多一条，first() 足够。
        """
        result = await self.db.execute(select(ReviewORM).where(ReviewORM.draft_id == draft_id))
        return result.scalars().first()

    async def list_pending(self, limit: int = 50) -> list[ReviewORM]:
        """待审核队列。等价于 list_by_action(None)，单独起个名字是为了让
        调用方读起来是业务语义（「取待审核」）而不是筛选条件（「取 action 为空」）。
        """
        return await self.list_by_action(None, limit)

    async def list_by_action(
        self, action: ReviewAction | None, limit: int = 50
    ) -> list[ReviewORM]:
        """action 传 None 表示筛未处理（待审核），否则筛指定动作的记录。

        前端审核台的两个页签分别调 None（待审核）和 REJECTED（已拒绝）。
        """
        # 两种情况生成的 SQL 条件不同：
        #   None -> action IS NULL   （SQL 里 = NULL 永远不成立，必须用 IS NULL）
        #   枚举 -> action = 'rejected'
        condition = (
            ReviewORM.action.is_(None) if action is None
            else ReviewORM.action == action.value
        )
        result = await self.db.execute(
            select(ReviewORM).where(condition)
            # 按 id 倒序。这里需要说明：id 是随机 UUID，
            # 所以这个排序只保证「结果稳定、不随查询抖动」，
            # 并不等于时间倒序——reviews 表没有 created_at 列，
            # 唯一的时间字段 reviewed_at 在待审核记录上还是 NULL，
            # 没法用来排序。实际表现是列表顺序与入库顺序无关。
            .order_by(ReviewORM.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def update_action(self, review_id: str, action: ReviewAction,
                            modified_content: str = None, comment: str = "",
                            reviewer: str = "") -> None:
        """写入审核结果，同时盖上审核时间戳。

        四个字段一次性 UPDATE：action、modified_content、comment、reviewed_at
        必须同时生效。分开写的话，中间会存在「action 已填但时间为空」的状态，
        被并发的列表查询读到就会显示出矛盾的数据。

        modified_content 默认 None 表示「没有人工改动」；
        审核时改过正文才传值，前端也据此区分「通过」和「修改后通过」。
        """
        await self.db.execute(
            update(ReviewORM).where(ReviewORM.id == review_id).values(
                action=action.value,
                reviewer=reviewer or "",
                modified_content=modified_content,
                comment=comment,
                # 时间由 Python 侧生成而不是靠数据库的 ON UPDATE，
                # 这样时区是明确的 UTC，不会因为数据库服务器时区配置不同而漂移。
                # MySQL DATETIME 不接受带时区的值，这里写成朴素 UTC。
                reviewed_at=naive_utc(),
            )
        )
        await self.db.commit()

    async def clear_action(self, review_id: str, comment: str = "") -> None:
        """把已处理的审核记录退回待审核状态，用于「拒绝后重新打开」。

        是 update_action 的逆操作：action 和 reviewed_at 一起清回 NULL，
        记录因此重新满足 list_pending 的筛选条件，回到待审核队列。
        modified_content 也一并清空——上一轮的改写内容如果由调用方决定保留，
        会直接写进草稿正文（review_app_service 里就是这么做的），
        不需要在审核记录上留副本。
        comment 保留传入的新值，用来记录「为什么被重新打开」。
        """
        await self.db.execute(
            update(ReviewORM).where(ReviewORM.id == review_id).values(
                action=None,
                modified_content=None,
                comment=comment,
                reviewed_at=None,
            )
        )
        await self.db.commit()

    def to_domain(self, orm: ReviewORM) -> Review:
        """ORM -> domain。纯内存搬运，所以是同步方法。"""
        return Review(
            id=orm.id, draft_id=orm.draft_id,             reviewer=orm.reviewer or "",
            # 空字符串和 NULL 都当作「未审核」，统一转成 None
            action=ReviewAction(orm.action) if orm.action else None,
            modified_content=orm.modified_content, comment=orm.comment or "",
            reviewed_at=orm.reviewed_at,
        )

    async def list_queue(
        self,
        action: ReviewAction | None,
        email_status: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[Review], int]:
        """审核台分页。只露出每封邮件最新草稿上的记录，旧的重跑记录留在库里。"""
        latest = (
            select(
                DraftORM.email_id.label("email_id"),
                func.max(DraftORM.created_at).label("max_created"),
            )
            .group_by(DraftORM.email_id)
            .subquery()
        )
        joined = (
            select(ReviewORM)
            .join(DraftORM, DraftORM.id == ReviewORM.draft_id)
            .join(EmailORM, EmailORM.id == DraftORM.email_id)
            .join(
                latest,
                and_(
                    DraftORM.email_id == latest.c.email_id,
                    DraftORM.created_at == latest.c.max_created,
                ),
            )
        )
        if action is None:
            joined = joined.where(ReviewORM.action.is_(None))
        else:
            joined = joined.where(ReviewORM.action == action.value)
        if email_status:
            joined = joined.where(EmailORM.status == email_status)
        total = int((await self.db.execute(select(func.count()).select_from(joined.subquery()))).scalar_one())
        stmt = (
            joined.order_by(DraftORM.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self.db.execute(stmt)).scalars().all()
        return [self.to_domain(row) for row in rows], total
