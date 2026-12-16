"""配置查询接口：把当前生效的邮箱 / AI 配置回显给前端。

返回的都是脱敏后的值——授权码和 API Key 绝不出现在响应里
（见 ConfigService 的注释）。
"""

from fastapi import APIRouter
from app.services import ConfigService
from app.core.response import Result

router = APIRouter(prefix="/api/v1/config", tags=["配置"])


@router.get("/email")
def get_email_config():
    # 注意这里是 def 而不是 async def。FastAPI 对同步函数会自动丢到线程池执行，
    # 而本接口不涉及任何 IO（读的是内存里的 settings 快照），
    # 同步写法反而更直接；写 async def 却做同步操作才是问题。
    return Result.ok(ConfigService.get_email_config())


@router.get("/ai")
def get_ai_config():
    return Result.ok(ConfigService.get_ai_config())
