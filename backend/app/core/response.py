# ============================================================================
# 统一返回结果信封（Result Envelope）
#
# 全项目所有 HTTP 接口都返回这一种结构，HTTP 状态码恒为 200，
# 真正的成功/失败由响应体里的 code 字段表达。
#
# 为什么这么设计：
#   1. 前端只需要写一套拦截器。业务失败（比如「邮件不存在」）和传输失败
#      都收敛到同一个 try/catch + message.error(e.message) 分支里，
#      不需要区分「4xx 走哪里、5xx 走哪里」。
#   2. code 用 IntEnum，既能当数字比较，也能自动取 .name 变成可读字符串，
#      日志和前端展示都不需要额外维护一张「数字 -> 含义」的映射表。
#
# 与之配套的另外两半：
#   - app/core/error_codes.py  定义 code 的取值
#   - app/core/exception_handlers.py  负责把异常翻译成这个信封
# ============================================================================

from typing import Generic, TypeVar, Optional

from pydantic import BaseModel

from app.core.error_codes import ErrorCode

# 泛型参数。让 Result[EmailOut] 这种写法在类型检查器眼里
# 知道 data 字段装的是什么，写 .data.subject 时能有补全和校验。
T = TypeVar("T")


class Result(BaseModel, Generic[T]):
    """统一响应体。

    字段含义：
      code       业务状态码，200 表示成功，其余见 ErrorCode
      error_code code 的枚举名字符串（如 "EMAIL_NOT_FOUND"），
                 方便前端做 switch 分支，也方便日志检索——
                 数字在日志里不好认，名字一眼就懂
      message    给用户看的一句话，失败时前端直接弹这个
      data       业务数据，失败时一般为 None（校验错误除外，
                 那里会塞 field_errors 明细）
    """

    # 默认值让「只关心 data、不想每次都传 code」的调用方可以少写参数
    code: int = ErrorCode.SUCCESS
    error_code: Optional[str] = None
    message: str = "success"
    data: Optional[T] = None

    @classmethod
    def ok(cls, data: T = None, message: str = "success") -> "Result[T]":
        """成功响应。

        注意这里显式写了 error_code=ErrorCode.SUCCESS.name（即 "SUCCESS"），
        而不是留空。留空的话前端拿到 error_code=None，
        判断「是否成功」就得同时看 code 和 error_code 两个字段；
        统一填上之后前端只看 code 一个字段就够了，error_code 纯粹用于日志和调试。
        """
        return cls(
            code=ErrorCode.SUCCESS,
            error_code=ErrorCode.SUCCESS.name,
            message=message,
            data=data,
        )

    @classmethod
    def fail(cls, code: ErrorCode, message: str, data: T = None) -> "Result[T]":
        """失败响应。

        data 留了口子是给校验错误用的：那种场景下前端需要知道
        具体是哪个字段不合法，光有一句「数据验证失败」没法修表单。
        """
        return cls(code=code, error_code=code.name, message=message, data=data)
