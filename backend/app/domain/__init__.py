# ============================================================================
# domain 包的统一出口
#
# 把三个领域模型文件里的公开名字集中导出，使用方写::
#
#     from app.domain import Email, EmailStatus, Draft, Review
#
# 而不必关心它们分别定义在哪个文件里。
#
# 这个包是全项目的「通用语言」：service、agent、repository 之间传递的
# 都是这些对象。它们不依赖数据库、不依赖 FastAPI，
# 因此可以脱离运行环境单独构造和测试。
# ============================================================================

from app.domain.email import Email, EmailStatus, IntentType
from app.domain.draft import Draft
from app.domain.review import Review, ReviewAction

__all__ = [
    "Email", "EmailStatus", "IntentType",
    "Draft",
    "Review", "ReviewAction",
]
