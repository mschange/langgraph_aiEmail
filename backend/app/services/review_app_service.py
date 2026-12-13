import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.error_codes import ErrorCode
from app.core.exceptions import AppError
from app.domain.draft import Draft
from app.domain.email import Email, EmailStatus, extract_address
from app.domain.review import Review, ReviewAction
from app.repositories.draft_repo import DraftRepository
from app.repositories.email_repo import EmailRepository
from app.repositories.review_repo import ReviewRepository
from app.schemas.request import ReviewApproveRequest, ReviewRejectRequest, ReviewReopenRequest
from app.schemas.response import EmailDetailDTO, EmailDTO, Page, ReviewListItemDTO
from app.services.dto import to_draft_dto, to_email_dto, to_review_dto
from app.services.send_service import SendService

logger = logging.getLogger(__name__)


class ReviewAppService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.emails = EmailRepository(session)
        self.drafts = DraftRepository(session)
        self.reviews = ReviewRepository(session)
        self.sender = SendService()

    async def list_pending(self, page: int, page_size: int) -> Page[ReviewListItemDTO]:
        rows, total = await self.reviews.list_queue(None, EmailStatus.DRAFT_READY.value, page, page_size)
        return Page(items=await self._hydrate(rows), total=total, page=page, page_size=page_size)

    async def list_rejected(self, page: int, page_size: int) -> Page[ReviewListItemDTO]:
        rows, total = await self.reviews.list_queue(
            ReviewAction.REJECTED,
            EmailStatus.REJECTED.value,
            page,
            page_size,
        )
        return Page(items=await self._hydrate(rows), total=total, page=page, page_size=page_size)

    async def approve(self, review_id: str, payload: ReviewApproveRequest) -> EmailDetailDTO:
        review, draft, email = await self._load(review_id)
        await self._ensure_latest(draft)
        if email.status == EmailStatus.SENT or review.action in (ReviewAction.APPROVED, ReviewAction.MODIFIED):
            raise AppError(ErrorCode.REVIEW_ALREADY_DONE, "这封邮件已经发送")
        if email.status != EmailStatus.DRAFT_READY or review.action is not None:
            raise AppError(ErrorCode.BAD_REQUEST, "只有待审核草稿可以通过并发送")
        content = draft.content if payload.modified_content is None else payload.modified_content
        if not content.strip():
            raise AppError(ErrorCode.BAD_REQUEST, "回复正文不能为空")
        changed = content != draft.content
        if changed:
            await self.drafts.update_content(draft.id, content, (draft.version or 1) + 1)
        to_addr = extract_address(email.sender)
        if not to_addr:
            raise AppError(ErrorCode.BAD_REQUEST, "无法解析收件人地址")
        sent = False
        try:
            await self.sender.send(to_addr, _reply_subject(email.subject), content)
            sent = True
            await self.reviews.update_action(
                review.id,
                ReviewAction.MODIFIED if changed else ReviewAction.APPROVED,
                modified_content=content if changed else None,
                comment=payload.comment.strip(),
                reviewer=_reviewer(payload.reviewer),
            )
            await self.emails.update_status(email.id, EmailStatus.SENT)
        except Exception as exc:
            if not sent:
                raise
            logger.exception("邮件已发出，但状态回写失败 email_id=%s", email.id)
            raise AppError(
                ErrorCode.SEND_FAILED,
                "邮件已经发出，但系统没能记下发送状态。请先到发件箱确认，不要立刻重试。",
            ) from exc
        return await self._detail(email.id)

    async def reject(self, review_id: str, payload: ReviewRejectRequest) -> EmailDetailDTO:
        # 拒绝必须回写 emails.status。否则审核台因 action 非空不再显示，
        # 列表页也不会给出「重新处理」，这封邮件就没有入口了。
        if not payload.comment.strip():
            raise AppError(ErrorCode.BAD_REQUEST, "拒绝时必须填写理由")
        review, draft, email = await self._load(review_id)
        await self._ensure_latest(draft)
        if review.action not in (None, ReviewAction.REJECTED):
            raise AppError(ErrorCode.REVIEW_ALREADY_DONE, "审核已处理过，不能重复拒绝")
        if email.status not in (EmailStatus.DRAFT_READY, EmailStatus.REJECTED):
            raise AppError(ErrorCode.BAD_REQUEST, "当前状态不能拒绝")
        if review.action is None:
            await self.reviews.update_action(
                review.id,
                ReviewAction.REJECTED,
                comment=payload.comment.strip(),
                reviewer=_reviewer(payload.reviewer),
            )
        if email.status != EmailStatus.REJECTED:
            await self.emails.update_status(email.id, EmailStatus.REJECTED)
        return await self._detail(email.id)

    async def reopen(self, review_id: str, payload: ReviewReopenRequest) -> EmailDetailDTO:
        """退回待审核队列。只改草稿和审核状态，不重跑模型。"""
        review, draft, email = await self._load(review_id)
        await self._ensure_latest(draft)
        if email.status == EmailStatus.DRAFT_READY and review.action is None:
            return await self._detail(email.id)
        if email.status != EmailStatus.REJECTED or review.action not in (ReviewAction.REJECTED, None):
            raise AppError(ErrorCode.BAD_REQUEST, "只有已拒绝的记录可以重新打开")
        if payload.content is not None and payload.content != draft.content:
            if not payload.content.strip():
                raise AppError(ErrorCode.BAD_REQUEST, "回复正文不能为空")
            await self.drafts.update_content(draft.id, payload.content, (draft.version or 1) + 1)
        if review.action is not None:
            await self.reviews.clear_action(review.id, payload.comment or "")
        if email.status != EmailStatus.DRAFT_READY:
            await self.emails.update_status(email.id, EmailStatus.DRAFT_READY)
        return await self._detail(email.id)

    async def _load(self, review_id: str) -> tuple[Review, Draft, Email]:
        review_row = await self.reviews.get_by_id(review_id)
        if review_row is None:
            raise AppError(ErrorCode.REVIEW_NOT_FOUND, "审核记录不存在")
        review = self.reviews.to_domain(review_row)
        draft_row = await self.drafts.get_by_id(review.draft_id)
        if draft_row is None:
            raise AppError(ErrorCode.NOT_FOUND, "草稿不存在")
        draft = self.drafts.to_domain(draft_row)
        email_row = await self.emails.get_by_id(draft.email_id)
        if email_row is None:
            raise AppError(ErrorCode.EMAIL_NOT_FOUND, "邮件不存在")
        return review, draft, self.emails.to_domain(email_row)

    async def _detail(self, email_id: str) -> EmailDetailDTO:
        from app.services.email_app_service import EmailAppService

        raw = await EmailAppService(self.session).get_email(email_id)
        raw["reply_to"] = extract_address(raw.get("sender"))
        email = EmailDTO.model_validate(raw)
        draft = None
        review = None
        if email.draft_id:
            draft_row = await self.drafts.get_by_id(email.draft_id)
            if draft_row is not None:
                draft = to_draft_dto(self.drafts.to_domain(draft_row))
            review_row = await self.reviews.get_by_draft_id(email.draft_id)
            if review_row is not None:
                review = to_review_dto(self.reviews.to_domain(review_row))
        return EmailDetailDTO(email=email, draft=draft, review=review)

    async def _hydrate(self, reviews: list[Review]) -> list[ReviewListItemDTO]:
        draft_map = await self.drafts.get_by_ids([item.draft_id for item in reviews])
        email_map = await self.emails.get_by_ids([item.email_id for item in draft_map.values()])
        items: list[ReviewListItemDTO] = []
        for review in reviews:
            draft = draft_map.get(review.draft_id)
            if draft is None:
                continue
            email = email_map.get(draft.email_id)
            if email is None:
                continue
            items.append(
                ReviewListItemDTO(
                    review=to_review_dto(review),
                    draft=to_draft_dto(draft),
                    email=to_email_dto(email),
                )
            )
        return items

    async def _ensure_latest(self, draft: Draft) -> None:
        latest_row = await self.drafts.get_by_email_id(draft.email_id)
        latest = self.drafts.to_domain(latest_row) if latest_row else None
        if latest is None or latest.id != draft.id:
            raise AppError(ErrorCode.BAD_REQUEST, "请处理该邮件的最新草稿")


def _reviewer(value: str) -> str:
    return value.strip() or "客服"


def _reply_subject(subject: str) -> str:
    text = subject.strip() or "(无主题)"
    if text.lower().startswith("re:"):
        return text
    return f"Re: {text}"
