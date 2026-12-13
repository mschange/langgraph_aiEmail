from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.response import Result
from app.db.mysql import get_db
from app.domain.email import EmailStatus, extract_address
from app.schemas.request import SyncEmailsRequest
from app.schemas.response import DraftDTO, EmailDetailDTO, EmailDTO, Page, SyncResultDTO
from app.services.draft_app_service import DraftAppService
from app.services.dto import to_review_dto
from app.services.email_app_service import EmailAppService
from app.repositories.review_repo import ReviewRepository

router = APIRouter(prefix="/api/v1/emails", tags=["emails"])


@router.get("", response_model=Result[Page[EmailDTO]])
async def list_emails(
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> Result[Page[EmailDTO]]:
    service = EmailAppService(db)
    items = await service.list_emails(status, page, page_size)
    status_enum = EmailStatus(status) if status else None
    total = await service.repo.count(status_enum)
    return Result.ok(Page(items=items, total=total, page=page, page_size=page_size))


@router.post("/sync", response_model=Result[SyncResultDTO])
async def sync_emails(
    payload: SyncEmailsRequest,
    db: AsyncSession = Depends(get_db),
) -> Result[SyncResultDTO]:
    saved, created = await EmailAppService(db).sync_emails(payload.limit)
    return Result.ok(SyncResultDTO(fetched=len(saved), created=created, skipped=0))


@router.get("/{email_id}", response_model=Result[EmailDetailDTO])
async def get_email(email_id: str, db: AsyncSession = Depends(get_db)) -> Result[EmailDetailDTO]:
    raw = await EmailAppService(db).get_email(email_id)
    raw["reply_to"] = extract_address(raw.get("sender"))
    email = EmailDTO.model_validate(raw)
    draft = None
    review = None
    if email.draft_id:
        draft = DraftDTO.model_validate(await DraftAppService(db).get_draft(email.draft_id))
        review_row = await ReviewRepository(db).get_by_draft_id(email.draft_id)
        if review_row is not None:
            review = to_review_dto(ReviewRepository(db).to_domain(review_row))
    return Result.ok(EmailDetailDTO(email=email, draft=draft, review=review))
