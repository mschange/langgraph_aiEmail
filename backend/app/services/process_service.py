import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.state import PipelineState
from app.agent.graph import pipeline
from app.core.error_codes import ErrorCode
from app.core.exceptions import AppError
from app.domain.draft import Draft
from app.domain.email import EmailStatus, IntentType
from app.domain.review import Review
from app.repositories.draft_repo import DraftRepository
from app.repositories.email_repo import EmailRepository
from app.repositories.review_repo import ReviewRepository
from app.schemas.response import PipelineResultDTO

logger = logging.getLogger(__name__)


class ProcessService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.emails = EmailRepository(session)
        self.drafts = DraftRepository(session)
        self.reviews = ReviewRepository(session)

    async def process_email(self, email_id: str) -> PipelineResultDTO:
        row = await self.emails.get_by_id(email_id)
        if row is None:
            raise AppError(ErrorCode.EMAIL_NOT_FOUND, "邮件不存在")
        email = self.emails.to_domain(row)
        if email.status not in (EmailStatus.PENDING, EmailStatus.REJECTED):
            raise AppError(ErrorCode.BAD_REQUEST, "只有待处理或已拒绝的邮件可以重新处理")
        await self.emails.update_status(email_id, EmailStatus.PROCESSING)
        try:
            state = PipelineState(
                email_id=email.id,
                email_subject=email.subject,
                email_sender=email.sender,
                email_body=email.body_text,
            )
            result = await pipeline.ainvoke(state)
            error = str(result.get("error") or "").strip()
            content = str(result.get("draft_content") or "").strip()
            if error or not content:
                raise AppError(ErrorCode.DRAFT_GENERATE_FAILED, error or "模型没有生成草稿")
            intent = _as_intent(result.get("intent"))
            confidence = float(result.get("intent_confidence") or 0)
            context = str(result.get("context") or "").strip()
            draft = Draft(
                email_id=email.id,
                content=content,
                tokens_used=int(result.get("draft_tokens") or 0),
                context_sources={"text": context} if context else {},
            )
            review = Review(draft_id=draft.id)
            await self.drafts.save(draft)
            await self.reviews.save(review)
            # 图不碰数据库。审核记录的 id 和最终正文由这里回填。
            result["review_id"] = review.id
            result["final_content"] = content
            await self.emails.update_status(
                email.id,
                EmailStatus.DRAFT_READY,
                intent=intent.value,
                confidence=confidence,
            )
            return PipelineResultDTO(
                email_id=email.id,
                intent=intent.value,
                intent_confidence=confidence,
                draft_content=result.get("final_content") or content,
                review_id=result.get("review_id") or review.id,
            )
        except Exception as exc:
            logger.exception("处理邮件失败 email_id=%s", email_id)
            await self.session.rollback()
            try:
                await self.emails.update_status(email_id, EmailStatus.PENDING)
            except Exception:
                logger.exception("回退邮件状态失败 email_id=%s", email_id)
            if isinstance(exc, AppError):
                raise
            raise AppError(ErrorCode.DRAFT_GENERATE_FAILED, f"处理邮件失败：{exc}") from exc


def _as_intent(value) -> IntentType:
    if isinstance(value, IntentType):
        return value
    try:
        return IntentType(str(value or ""))
    except ValueError:
        return IntentType.UNKNOWN
