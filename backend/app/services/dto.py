from app.domain.draft import Draft
from app.domain.email import Email, extract_address
from app.domain.review import Review
from app.schemas.response import DraftDTO, EmailDTO, ReviewDTO


def _sources(raw) -> list | None:
    if isinstance(raw, dict):
        items = raw.get("items")
        if isinstance(items, list):
            return items or None
        return None
    if isinstance(raw, list):
        return raw or None
    return None


def to_email_dto(email: Email, *, with_body: bool = True) -> EmailDTO:
    return EmailDTO(
        id=email.id,
        uid=email.uid,
        subject=email.subject,
        sender=email.sender,
        recipients=list(email.recipients),
        body_text=email.body_text if with_body else "",
        received_at=email.received_at,
        status=email.status.value,
        intent=email.intent.value if email.intent else None,
        intent_confidence=email.intent_confidence,
        created_at=email.created_at,
        reply_to=extract_address(email.sender),
    )


def to_draft_dto(draft: Draft) -> DraftDTO:
    return DraftDTO(
        id=draft.id,
        email_id=draft.email_id,
        content=draft.content,
        model_used=draft.model_used,
        tokens_used=draft.tokens_used,
        version=draft.version,
        created_at=draft.created_at,
        context_sources=_sources(draft.context_sources),
    )


def to_review_dto(review: Review) -> ReviewDTO:
    return ReviewDTO(
        id=review.id,
        draft_id=review.draft_id,
        reviewer=review.reviewer,
        action=review.action.value if review.action else None,
        comment=review.comment or "",
        reviewed_at=review.reviewed_at,
    )
