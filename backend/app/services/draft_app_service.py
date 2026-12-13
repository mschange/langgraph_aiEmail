# ============================================================================
# 草稿应用服务
#
# 面向「草稿」这一资源的 HTTP 用例：列表、详情、编辑正文。
# 它持有数据库会话，负责把仓储返回的 ORM 转成出参 DTO，
# 并在资源不存在时抛业务异常（由全局处理器翻译成 404 信封）。
#
# 命名里的 App 后缀用来区分同类里两种 service：
#   DraftService    （无后缀）只负责「调大模型生成内容」，不碰数据库
#   DraftAppService（本类）  负责草稿这条记录的增删改查
# 两者都服务于「草稿」这个概念，但一个管内容生产、一个管数据读写，
# 混在一起会让依赖关系变乱，所以按后缀分开。
# ============================================================================

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import DraftRepository
from app.core.exceptions import AppError
from app.core.error_codes import ErrorCode
from app.schemas.response import DraftDTO


class DraftAppService:

    def __init__(self, db: AsyncSession):
        # 会话由路由通过 Depends(get_db) 注入，生命周期是「一次请求」。
        # 仓储在这个会话上构造，因此同一个 AppService 实例里的多个仓储
        # 共用一条数据库连接。
        self.db = db
        self.repo = DraftRepository(db)

    async def list_drafts(self, page: int, page_size: int) -> list[dict]:
        """分页列出草稿。

        对外是 1 起算的页码，数据库要的是 0 起算的偏移量，
        换算只在这里做一次：page=1 -> offset=0，page=2 -> offset=page_size。
        两侧约定不同是历史习惯（界面显示 1/2/3，SQL 用 OFFSET），
        把它们在边界上对齐，避免 1/0 混淆的问题扩散到全局。

        返回模型列表而不是模型：DTO 转成 dict 后不带 pydantic 类型信息，
        交给 Result 的 data 字段承载时序列化路径最简单。
        """
        orms = await self.repo.list_all(
            limit=page_size, offset=(page - 1) * page_size
        )
        return [DraftDTO.model_validate(o).model_dump() for o in orms]

    async def get_draft(self, draft_id: str) -> dict:
        """按 id 取单条草稿，不存在则抛业务异常。"""
        orm = await self.repo.get_by_id(draft_id)
        if not orm:
            # 抛 AppError 而不是返回 None：
            # 让「资源不存在」在越靠内的地方被判定，上层不必层层判空。
            # 用 NOT_FOUND 而不是 DRAFT_GENERATE_FAILED —— 后者专指
            # 「调用大模型生成内容失败」，语义完全不同
            raise AppError(ErrorCode.NOT_FOUND, "草稿不存在")
        return DraftDTO.model_validate(orm).model_dump()

    async def update_draft(self, draft_id: str, content: str) -> None:
        """人工编辑草稿正文。

        先把记录读出来，一是确认存在，二是拿到当前 version 用来 +1。
        版本号在这里自增而不是让仓储在 SQL 里做 `version = version + 1`，
        是为了保证「读取时的版本」和「写入的版本」是同一次观察，
        也让仓储保持「只执行我给的值」这种无状态行为。

        这个接口只改正文，不创建审核记录、也不改邮件状态：
        编辑和审核是两个独立动作，用户可能只是存个草稿稍后再审。
        """
        orm = await self.repo.get_by_id(draft_id)
        if not orm:
            raise AppError(ErrorCode.NOT_FOUND, "草稿不存在")
        await self.repo.update_content(draft_id, content, orm.version + 1)
