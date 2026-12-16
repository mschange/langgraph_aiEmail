# ============================================================================
# 日志配置
#
# 全项目统一 `from app.core.logging import logger` 取这个 logger，
# 不要各自 logging.getLogger(__name__)。原因见文件末尾 propagate 那段。
#
# 输出策略是「双通道」：
#   文件 error.log  只收 ERROR 及以上，带堆栈，用于事后排查
#   控制台 stdout   收 INFO 及以上，用于开发时实时观察
#
# 为什么必须有控制台这一路：
#   logging 的过滤发生在两层——logger 自身一层，每个 handler 各一层。
#   如果只挂一个 level=ERROR 的文件 handler，那么 INFO / WARNING 级别的
#   记录在 handler 这一层就被丢掉，不会有任何输出。
#   而本项目里恰恰有几条很关键的 WARNING（比如「回信已被改投到 xxx」
#   这种安全提示、业务异常的记录），只落 ERROR 文件的话它们会彻底消失。
# ============================================================================

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

# 日志目录固定在 backend/logs，不跟随启动时的工作目录变化。
#
# 用 __file__ 反推而不是写相对路径 "logs"：相对路径是相对于进程 CWD 的，
# 从项目根目录启动 uvicorn 会生成 ./logs，从 backend/ 启动会生成
# backend/logs，两处都有日志文件、排查时不知道看哪个。
# resolve() 先把软链接和 .. 都规范化掉，保证拿到的是唯一的绝对路径。
# parent.parent.parent = core -> app -> backend
LOG_DIR = Path(__file__).resolve().parent.parent.parent / "logs"
# 导入即建目录。exist_ok=True 让第二次及以后的 import 不报错，
# 也让多个 worker 进程同时启动时不会互相踩。
LOG_DIR.mkdir(exist_ok=True)

# 统一格式。带上 %(name)s 就能分清每条日志来自哪个 logger：
# 本项目统一用 "email_ai" 这个名字，uvicorn、SQLAlchemy 等第三方库
# 也各有各的 logger 名，混在同一个文件里一眼可辨。
FORMAT = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s - %(message)s")

# ---------------------------------------------------------------------------
# 通道一：错误落盘
# ---------------------------------------------------------------------------
# 用 RotatingFileHandler 而不是普通 FileHandler：普通 handler 会让文件
# 无限增长，跑久了能把磁盘写满。这里单文件上限 10MB，最多保留 5 个历史
# （error.log.1 ~ error.log.5），总占用封顶约 60MB。
file_handler = RotatingFileHandler(
    LOG_DIR / "error.log",
    maxBytes=10 * 1024 * 1024,
    backupCount=5,
    # 必须显式指定 utf-8。日志里有中文（异常提示语、邮件主题），
    # 不指定的话会用平台默认编码，在某些环境下写中文直接抛 UnicodeEncodeError，
    # 结果是「为了记一条错误日志反而制造了一个新错误」。
    encoding="utf-8",
)
file_handler.setLevel(logging.ERROR)
file_handler.setFormatter(FORMAT)

# ---------------------------------------------------------------------------
# 通道二：控制台
# ---------------------------------------------------------------------------
# 写 stdout 而不是 stderr：docker compose / uvicorn 这类环境两者都会收集，
# 但有些日志采集配置只跟 stdout，写 stdout 兼容性更好。
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(FORMAT)

# ---------------------------------------------------------------------------
# 组装 logger
# ---------------------------------------------------------------------------
# 用固定名字 "email_ai" 而不是 __name__，这样全项目所有模块
# import 到的都是同一个 logger 实例（logging 内部按名字缓存），
# handler 也只会被挂一次。
logger = logging.getLogger("email_ai")
# logger 自身的级别设成 INFO：这是第一道闸，
# 低于 INFO 的记录（DEBUG）在这里就被拦掉，不会分发给任何 handler。
logger.setLevel(logging.INFO)
logger.addHandler(file_handler)
logger.addHandler(console_handler)
# 关掉向 root logger 冒泡。
# 不设这一条的话，uvicorn 启动时给 root 挂的 handler 会再收一遍，
# 同一条日志在控制台打印两次。
logger.propagate = False
