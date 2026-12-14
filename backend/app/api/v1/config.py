from fastapi import APIRouter

from app.core.response import Result
from app.schemas.response import AIConfigDTO, EmailConfigDTO
from app.services.config_service import ConfigService

router = APIRouter(prefix="/api/v1/config", tags=["config"])


@router.get("/email", response_model=Result[EmailConfigDTO])
async def email_config() -> Result[EmailConfigDTO]:
    return Result.ok(ConfigService().get_email_config())


@router.get("/ai", response_model=Result[AIConfigDTO])
async def ai_config() -> Result[AIConfigDTO]:
    return Result.ok(ConfigService().get_ai_config())
