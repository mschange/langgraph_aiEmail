# ============================================================================
# db 包的统一出口
#
# 把 mysql.py（连接层）和 models.py（ORM 模型）的名字重新导出，
# 让使用方写成一行::
#
#     from app.db import get_db, EmailORM
#
# 而不是::
#
#     from app.db.mysql import get_db
#     from app.db.models import EmailORM
#
# 好处除了少写一行，更重要的是「调用方不需要知道内部怎么分文件」。
# 连接层与模型层内部怎么调整（比如拆出 engine.py / session.py，
# 或者把模型按表分文件），只要这个文件里的导出名字不变，
# 全项目其他地方的 import 一行都不用改。
#
# __all__ 的作用：
#   1. 显式声明这个包的公开 API，`from app.db import *` 只会拿到列出的名字；
#   2. 给阅读者和静态检查工具一份清单——没列进去的就是内部实现细节。
# ============================================================================

from app.db.mysql import (
    AsyncSessionLocal,
    Base,
    DATABASE_URL,
    engine,
    get_db,
    init_db,
)
from app.db.models import EmailORM, DraftORM, ReviewORM

__all__ = [
    # 连接与会话
    "AsyncSessionLocal",
    "Base",
    "DATABASE_URL",
    "engine",
    "get_db",
    "init_db",
    # ORM 模型
    "EmailORM",
    "DraftORM",
    "ReviewORM",
]
