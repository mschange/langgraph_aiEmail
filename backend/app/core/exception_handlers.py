# ============================================================================
# 全局异常处理器
#
# 这四个函数在 app/main.py 里通过 app.add_exception_handler(...) 注册，
# 之后任何路由、任何 service 深度抛出的异常都会被对应处理器接住，
# 统一转成「HTTP 200 + Result 信封」。路由里因此不需要写任何 try/except。
#
# 注册顺序与匹配规则（FastAPI/Starlette 的行为）：
#   1. 先按异常类型精确匹配；
#   2. 匹配不到就沿 MRO 往上找父类；
#   3. 最后落到 Exception 这个兜底处理器。
#   所以 AppError、RequestValidationError、IntegrityError 三个具体处理器
#   必须都注册，否则会被兜底吞掉、失去各自的错误码。
#
# 四个处理器覆盖的四类问题：
#   AppError               业务规则不满足（可预期）
#   RequestValidationError 入参不合法（客户端的错）
#   IntegrityError         数据库约束冲突（并发/重复提交）
#   Exception              其余一切（真 bug，需要看堆栈）
# ============================================================================

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.core.error_codes import ErrorCode
from app.core.exceptions import AppError
from app.core.logging import logger
from app.core.response import Result


def _envelope(code: ErrorCode, message: str, data=None) -> JSONResponse:
    """把错误码/提示语包装成统一响应。

    status_code 写死 200 是整个约定的核心：
    传输层永远成功，业务成败看响应体里的 code。
    这样前端的 axios 拦截器只需要在 success 回调里判断 code !== 200，
    不用同时处理 HTTP 4xx/5xx 的另一条 error 分支。

    下划线前缀表示这是模块内部工具，不对外暴露。
    """
    return JSONResponse(
        status_code=200,
        # model_dump() 把 pydantic 模型转成普通 dict，
        # JSONResponse 只接受可 JSON 序列化的内容
        content=Result.fail(code, message, data).model_dump(),
    )


async def app_error_handler(request: Request, exc: AppError):
    """业务异常：可预期的错误，只记 warning，不打印堆栈。

    刻意不用 logger.error 也不带 exc_info：
    「邮件不存在」「审核已处理过」这类是正常业务分支，
    如果打成 error + 堆栈，真正的故障会被淹没在噪音里，
    监控上的错误率指标也会失真。
    """
    logger.warning(
        f"{request.method} {request.url.path} -> {exc.code.name}: {exc.message}"
    )
    return _envelope(exc.code, exc.message)


async def validation_error_handler(request: Request, exc: RequestValidationError):
    """参数校验异常：返回逐字段的错误明细。

    FastAPI 默认对这种情况返回 HTTP 422 + 它自己的格式，
    这里改成统一信封，并把明细放进 data.field_errors，
    前端可以据此在表单对应字段下面标红，而不是只弹一句笼统的提示。
    """
    field_errors = [
        {
            # exc.errors() 里每条的 loc 是个元组，形如 ("body", "limit") 或
            # ("query", "page")。第一段的 "body" 对前端定位字段没有意义
            # （它已经知道自己在提交 body），所以过滤掉，剩下的用 " -> " 连起来，
            # 嵌套字段会呈现成 "user -> name" 这种可读路径。
            "field": " -> ".join(str(loc) for loc in err["loc"] if loc != "body"),
            "message": err["msg"],   # pydantic 给的英文原因，如 "field required"
            "type": err["type"],     # 错误类别标识，如 "missing" / "int_parsing"
        }
        for err in exc.errors()
    ]
    logger.warning(
        f"{request.method} {request.url.path} -> VALIDATION_ERROR: {field_errors}"
    )
    return _envelope(
        ErrorCode.VALIDATION_ERROR, "数据验证失败", {"field_errors": field_errors}
    )


async def integrity_error_handler(request: Request, exc: IntegrityError):
    """数据库约束异常：区分唯一键冲突与其他完整性错误。

    之所以要区分：唯一键冲突在业务上通常是「重复提交」，
    用户看到「数据重复，请检查唯一字段」知道该怎么做；
    而外键约束、非空约束被破坏往往是代码 bug，
    给用户看同样的话没有意义，得靠日志排查。
    """
    # exc.orig 是驱动层（asyncmy）抛出的原始异常。
    # 转成字符串后里面带着 MySQL 的原文，比如：
    #   (1062, "Duplicate entry 'xxx' for key 'emails.uid'")
    # 这里用子串匹配来判断类型——SQLAlchemy 没有把 MySQL 错误号
    # 规范化成跨数据库统一的属性，字符串匹配是代价最低的做法。
    origin = str(exc.orig)
    if "Duplicate entry" in origin:
        code, message = ErrorCode.DUPLICATE_ENTRY, "数据重复，请检查唯一字段"
    else:
        code, message = ErrorCode.DATABASE_ERROR, "数据库完整性约束冲突"
    # 记 origin 而不是 exc：origin 才含 MySQL 的具体报错，
    # exc 的字符串形式会把整条 SQL 语句也带上，日志会非常长。
    logger.error(f"{request.method} {request.url.path} -> {code.name}: {origin}")
    return _envelope(code, message)


async def generic_error_handler(request: Request, exc: Exception):
    """兜底异常：记录完整堆栈，对外只暴露通用提示，避免泄漏内部细节。

    两个刻意的取舍：
      1. exc_info=True —— 只有走到这里才打堆栈。这是最后一道防线，
         没有堆栈就没法定位问题，日志必须完整。
      2. 对外只回「服务器内部错误」—— str(exc) 可能包含文件路径、
         SQL 语句、第三方接口的原始报错甚至配置信息，
         直接返回给客户端等于把内部结构暴露出去。
         排查一律看服务端日志，不靠响应体。
    """
    logger.error(
        f"Unhandled exception at {request.method} {request.url.path}: {exc}",
        exc_info=True,
    )
    return _envelope(ErrorCode.INTERNAL_ERROR, "服务器内部错误")
