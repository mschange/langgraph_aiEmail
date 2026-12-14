"""草稿与人工审核接口。

草稿（drafts）与审核（reviews）放在同一个模块里，因为它们是一体的：
审核的对象就是草稿，前端的使用路径也是"看草稿 -> 通过/拒绝"。
拆成两个文件会让 router 前缀变得零碎（一个 /drafts 一个 /reviews），
而实际调用永远是连着来的。

八条路由里，approve 是唯一会对外发信的——它成功返回就意味着
一封真实的回复已经通过 SMTP 发出去了，不是"准备发送"。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import get_db
from app.services import DraftAppService, ReviewAppService
from app.schemas.request import (
    DraftUpdateRequest,
    ReviewApproveRequest,
    ReviewRejectRequest,
    ReviewReopenRequest,
)
from app.core.response import Result

# 前缀只到 /api/v1：下面两类资源（drafts / reviews）在路径里显式写全。
# 这样同一个 prefix 下能容纳两组资源，不必为它们各建一个 router。
router = APIRouter(prefix="/api/v1", tags=["草稿与审核"])


# ---------------------------------------------------------------------------
# 草稿
# ---------------------------------------------------------------------------

@router.get("/drafts")
async def list_drafts(
    # 这里的分页参数没有像邮件列表那样加 ge/le 约束，是两处写法不统一的遗留。
    # 功能上无碍（service 侧对 offset 的计算天然容忍大数），
    # 保持现状以免改动既有行为。
    page: int = 1, page_size: int = 20, db: AsyncSession = Depends(get_db)
):
    return Result.ok(await DraftAppService(db).list_drafts(page, page_size))


@router.get("/drafts/{draft_id}")
async def get_draft(draft_id: str, db: AsyncSession = Depends(get_db)):
    return Result.ok(await DraftAppService(db).get_draft(draft_id))


@router.put("/drafts/{draft_id}")
async def update_draft(
    draft_id: str, req: DraftUpdateRequest, db: AsyncSession = Depends(get_db)
):
    # 编辑保存走 PUT（整体替换语义：content 是完整的新正文，不是补丁）。
    # service 返回 None，因为它只做"写入"这一件事，
    # 没有需要回给前端的产物——前端本来就已经持有所编辑的内容。
    await DraftAppService(db).update_draft(draft_id, req.content)
    return Result.ok(message="草稿已更新")


# ---------------------------------------------------------------------------
# 审核
# ---------------------------------------------------------------------------

@router.get("/reviews/pending")
async def list_pending_reviews(
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """待审队列：action 为 NULL 的审核记录（含草稿正文、邮件主题与发件人）。"""
    return Result.ok(await ReviewAppService(db).list_pending(page, page_size))


@router.get("/reviews/rejected")
async def list_rejected_reviews(
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """已拒绝列表：审核台从这里取数据来支持「重新打开」。"""
    return Result.ok(await ReviewAppService(db).list_rejected(page, page_size))


# 注意下面三条的路径风格：动作用 POST + 子路径（/approve），
# 而不是把动作做成 PUT /reviews/{id} 的字段。
# 理由是这三个动作各有自己的入参结构（approve 要 content 和 comment，
# reject 只要 comment），拆成独立端点后每个请求体的形状都很干净。
@router.post("/reviews/{review_id}/approve")
async def approve_review(
    review_id: str, req: ReviewApproveRequest, db: AsyncSession = Depends(get_db)
):
    # modified_content 为 None 时走"原样通过"，有值时走"修改后通过"——
    # 两条路径在 service 内部分叉，接口层不区分（所以不需要两个端点）。
    await ReviewAppService(db).approve(
        review_id, req.modified_content, req.comment, reviewer=req.reviewer
    )
    # 提示语如实描述副作用：这一步真的发出邮件了。
    return Result.ok(message="审核通过，邮件已发送")


@router.post("/reviews/{review_id}/reject")
async def reject_review(
    review_id: str, req: ReviewRejectRequest, db: AsyncSession = Depends(get_db)
):
    await ReviewAppService(db).reject(review_id, req.comment, reviewer=req.reviewer)
    return Result.ok(message="已拒绝")


@router.post("/reviews/{review_id}/reopen")
async def reopen_review(
    review_id: str, req: ReviewReopenRequest, db: AsyncSession = Depends(get_db)
):
    # 重新打开不重跑 LLM——它只是把已拒绝的记录退回待审，
    # 可选地用人工改写的内容覆盖草稿。
    await ReviewAppService(db).reopen(review_id, req.content, req.comment)
    return Result.ok(message="已退回待审核")
