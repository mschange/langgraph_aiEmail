# ============================================================================
# FastAPI 应用入口
#
# 这个文件只做四件事：建 app、装中间件、注册全局异常处理器、挂载路由。
# 不写任何业务逻辑——业务逻辑一律在 app/services/ 里，
# 路由文件（app/api/v1/*）也只负责「收参数、调 service、包响应」。
#
# 启动方式（必须在 backend/ 目录下执行，否则读不到 .env）：
#   uvicorn app.main:app --reload --port 8000
# ============================================================================

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import IntegrityError

from app.core.exception_handlers import (
    app_error_handler,
    generic_error_handler,
    integrity_error_handler,
    validation_error_handler,
)
from app.core.exceptions import AppError
from app.api.v1 import emails, process, review, config
from app.db import init_db

app = FastAPI(title="邮件智能回复系统", version="1.0.0")

# ---------------------------------------------------------------------------
# CORS
#
# 开发期前端跑在 vite dev server（:3000），后端在 :8000，
# 属于跨域，浏览器会先发 OPTIONS 预检；没这段配置预检就失败，
# 前端看到的是一个笼统的网络错误而不是真实的业务响应。
#
# 注意：用 * 放行所有来源是为了本地联调方便，生产部署时应换成明确的
# 前端域名白名单——allow_origins=["*"] 与 allow_credentials=True
# 是矛盾的组合（浏览器规范不允许通配来源携带凭据，
# Starlette 在这种情况下也不会回显 Access-Control-Allow-Origin: *），
# 一旦这个组合真的生效，等于允许任意站点带着用户凭据调本服务。
# 需要携带凭据的跨域场景，把 allow_origins 收成明确的来源列表即可。
# ---------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# 全局异常处理器
#
# 注册之后，任何深度的异常都会被接住并转成「HTTP 200 + 统一 Result 信封」，
# 所以路由和 service 里不需要为了「返回统一格式」而写 try/except。
# 四个处理器分别对应四类问题，具体逻辑见 app/core/exception_handlers.py。
#
# Exception 这条兜底必须注册：没有它，未捕获异常会走 Starlette 默认行为，
# 返回 HTTP 500 + 一段 HTML 错误页，前端的 JSON 解析会直接失败。
# ---------------------------------------------------------------------------
app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.add_exception_handler(IntegrityError, integrity_error_handler)
app.add_exception_handler(Exception, generic_error_handler)

# ---------------------------------------------------------------------------
# 路由挂载
#
# 每个模块的 router 自带 prefix 和 tags（在 app/api/v1/*.py 里声明），
# 这里只负责挂上去，不重复写前缀。
# 全部落在 /api/v1 下，前端的 axios baseURL 与之对应。
# ---------------------------------------------------------------------------
app.include_router(emails.router)     # 邮件列表、详情、同步
app.include_router(process.router)    # 触发 LangGraph 全流程处理
app.include_router(review.router)     # 审核：待审/已拒列表、通过、拒绝、重开
app.include_router(config.router)     # 邮箱与 AI 配置读取


@app.on_event("startup")
async def startup():
    """应用启动钩子：初始化数据库。

    init_db 做的是「按 ORM 模型建表」（create_all）并验证连接可用。
    放在 startup 而不是模块顶层，是因为建表需要事件循环——
    async 引擎的连接操作必须在 loop 里跑，而 import 阶段还没有 loop。

    注意 create_all 只会创建「不存在的表」，不会 ALTER 已存在的表。
    所以给模型加了新字段之后，光重启是不会生效的，
    必须手动改表或重建库。
    """
    await init_db()


@app.get("/health")
def health():
    """健康检查。

    给 docker compose / 负载均衡 / 容器编排探活用的，
    所以刻意不查数据库、不依赖任何外部服务——
    探活接口自己挂了会让整个服务被误判为不可用。

    它不在 /api/v1 前缀下，也不走 Result 信封，
    返回裸 JSON 是为了让探活方的判断逻辑尽可能简单。
    """
    return {"status": "ok"}
