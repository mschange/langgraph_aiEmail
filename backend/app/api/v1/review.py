from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.error_codes import ErrorCode
from app.core.exceptions import AppError
from app.core.response import Result
from app.db.mysql import get_db
from app.repositories.draft_repo import DraftRepository
from app.schemas.request import (
    DraftUpdateRequest,
    ReviewApproveRequest,
    ReviewRejectRequest,
    ReviewReopenRequest,
)
from app.schemas.response import DraftDTO, EmailDetailDTO, Page, ReviewListItemDTO
from app.services.draft_app_service import DraftAppService
from app.services.review_app_service import ReviewAppService

router = APIRouter(prefix="/api/v1", tags=["review"])


@router.get("/drafts/by-email/{email_id}", response_model=Result[DraftDTO])
async def get_draft_by_email(email_id: str, db: AsyncSession = Depends(get_db)) -> Result[DraftDTO]:
    orm = await DraftRepository(db).get_by_email_id(email_id)
    if orm is None:
        raise AppError(ErrorCode.NOT_FOUND, "草稿不存在")
    return Result.ok(DraftDTO.model_validate(orm))


@router.get("/drafts/{draft_id}", response_model=Result[DraftDTO])
async def get_draft(draft_id: str, db: AsyncSession = Depends(get_db)) -> Result[DraftDTO]:
    return Result.ok(await DraftAppService(db).get_draft(draft_id))


@router.put("/drafts/{draft_id}", response_model=Result[DraftDTO])
async def update_draft(
    draft_id: str,
    payload: DraftUpdateRequest,
    db: AsyncSession = Depends(get_db),
) -> Result[DraftDTO]:
    service = DraftAppService(db)
    await service.update_draft(draft_id, payload.content)
    return Result.ok(await service.get_draft(draft_id))


@router.get("/reviews/pending", response_model=Result[Page[ReviewListItemDTO]])
async def list_pending(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> Result[Page[ReviewListItemDTO]]:
    return Result.ok(await ReviewAppService(db).list_pending(page, page_size))


@router.get("/reviews/rejected", response_model=Result[Page[ReviewListItemDTO]])
async def list_rejected(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> Result[Page[ReviewListItemDTO]]:
    return Result.ok(await ReviewAppService(db).list_rejected(page, page_size))


@router.post("/reviews/{review_id}/approve", response_model=Result[EmailDetailDTO])
async def approve_review(
    review_id: str,
    payload: ReviewApproveRequest,
    db: AsyncSession = Depends(get_db),
) -> Result[EmailDetailDTO]:
    return Result.ok(await ReviewAppService(db).approve(review_id, payload))


@router.post("/reviews/{review_id}/reject", response_model=Result[EmailDetailDTO])
async def reject_review(
    review_id: str,
    payload: ReviewRejectRequest,
    db: AsyncSession = Depends(get_db),
) -> Result[EmailDetailDTO]:
    return Result.ok(await ReviewAppService(db).reject(review_id, payload))


@router.post("/reviews/{review_id}/reopen", response_model=Result[EmailDetailDTO])
async def reopen_review(
    review_id: str,
    payload: ReviewReopenRequest,
    db: AsyncSession = Depends(get_db),
) -> Result[EmailDetailDTO]:
    return Result.ok(await ReviewAppService(db).reopen(review_id, payload))
