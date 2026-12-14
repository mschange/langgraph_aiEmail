"""流程处理接口：对单封邮件执行一次完整的 AI 流水线。

这是整个应用里耗时最长的一个接口——它同步等待整条 LangGraph 跑完
（意图识别 + 可能的检索 + 草稿生成，通常十几秒到一分钟）。
前端调用时要给足超时时间，并且应当用"处理中"的加载态而不是禁用整页。
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import get_db
from app.services import ProcessService
from app.core.response import Result

router = APIRouter(prefix="/api/v1/process", tags=["流程处理"])


@router.post("/emails/{email_id}")
async def process_email(email_id: str, db: AsyncSession = Depends(get_db)):
    # 接口层就这一行。状态流转（pending -> processing -> draft_ready）、
    # 失败回滚（-> pending）、草稿落库、审核单创建全部在 ProcessService 里。
    # 处理失败时 service 抛 AppError，由全局异常处理器包成
    # HTTP 200 + 业务错误码的响应，所以这里看不到 try/except。
    return Result.ok(await ProcessService(db).process_email(email_id))
