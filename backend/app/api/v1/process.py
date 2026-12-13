from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.response import Result
from app.db.mysql import get_db
from app.schemas.response import PipelineResultDTO
from app.services.process_service import ProcessService

router = APIRouter(prefix="/api/v1/process", tags=["process"])


@router.post("/emails/{email_id}", response_model=Result[PipelineResultDTO])
async def process_email(email_id: str, db: AsyncSession = Depends(get_db)) -> Result[PipelineResultDTO]:
    data = await ProcessService(db).process_email(email_id)
    return Result.ok(data)
