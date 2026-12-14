"""邮件接口：列表、详情、触发同步。

三条路由都不含业务判断——参数合法性的粗筛交给 FastAPI 的 Query 约束，
业务校验（比如状态字符串是否合法）由 EmailAppService 负责。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import get_db
from app.services import EmailAppService
from app.schemas.request import SyncEmailsRequest
from app.core.response import Result

router = APIRouter(prefix="/api/v1/emails", tags=["邮件"])


@router.get("")
async def list_emails(
    # status 用 Query(None) 而不是 `str | None = None`：
    # 两者在这里效果相同，显式写 Query 是为了和下面两个带约束的参数保持一致风格。
    # 约束（ge/le）放在这里而不是 service 里，属于"接口层该管的机械校验"——
    # page 必须 >= 1、page_size 不许超过 100，这类规则与业务无关，
    # 且 FastAPI 校验失败会走统一的 422 异常处理器，报错格式与手动检查一致。
    status: str = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    # get_db 是生成器依赖：FastAPI 在每个请求开始时创建会话、
    # 请求结束后关闭。service 拿到的是"这次请求专属"的会话，
    # 不需要自己管理生命周期。
    db: AsyncSession = Depends(get_db),
):
    data = await EmailAppService(db).list_emails(status, page, page_size)
    return Result.ok(data)


@router.get("/{email_id}")
async def get_email(email_id: str, db: AsyncSession = Depends(get_db)):
    return Result.ok(await EmailAppService(db).get_email(email_id))


# 路由声明顺序有讲究：FastAPI 按声明顺序匹配，
# /{email_id} 是"匹配任意单段路径"的通配模式。
# 当前 GET 下只有 "" 和 "/{email_id}" 两条，没有冲突；
# 但任何新的固定路径（如 GET /count）都必须写在 /{email_id} 之前，
# 否则会被通配规则抢先吃掉，email_id 收到的是 "count"。
@router.post("/sync")
async def sync_emails(req: SyncEmailsRequest, db: AsyncSession = Depends(get_db)):
    saved, count = await EmailAppService(db).sync_emails(req.limit)
    # 第二个参数是提示语（会进响应体的 message 字段）。
    # 带上前端能直接展示的"同步 N 封新邮件"，
    # 比只返回一个数组、让前端自己算长度更直接。
    return Result.ok(saved, f"同步 {count} 封新邮件")
