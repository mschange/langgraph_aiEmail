# ============================================================================
# 业务异常
#
# 这是「可预期错误」的唯一载体：service 层发现业务规则不满足时抛它，
# 一路冒泡到 app/core/exception_handlers.py 的 app_error_handler，
# 被翻译成 HTTP 200 + 对应 code 的统一响应体。
#
# 为什么不让 service 直接 return 一个失败结果：
#   service 里的调用链经常有好几层（api -> app_service -> service -> repo），
#   用返回值传错误就要求每一层都写 if 判断并层层往上转发，
#   代码会被这些样板淹没。抛异常可以直接从最深处跳到最外层，
#   中间层完全不感知，这也是 FastAPI 官方推荐的做法。
#
# 与「不可预期错误」的分工：
#   AppError      -> 只记 warning，不打堆栈（这是正常业务分支，不是 bug）
#   其他 Exception -> 兜底处理器记 error + 完整堆栈，对外只说「服务器内部错误」
# ============================================================================

from app.core.error_codes import ErrorCode


class AppError(Exception):
    """业务异常。

    用法::

        raise AppError(ErrorCode.EMAIL_NOT_FOUND, f"邮件不存在: {email_id}")

    message 允许省略，此时退回用枚举名（"EMAIL_NOT_FOUND"）当提示语，
    保证异常对象在任何情况下都有一个非空的可读信息，
    不会出现前端弹出空白 message 的情况。
    """

    def __init__(self, code: ErrorCode, message: str = ""):
        self.code = code
        # `message or code.name`：空字符串在 Python 里是假值，
        # 所以传 "" 和不传都会走到枚举名这个兜底分支
        self.message = message or code.name
        # 必须调用父类构造，否则 str(exc)、logging 里直接打印异常对象时
        # 拿不到内容（Exception 的字符串形式来自 args）
        super().__init__(self.message)
