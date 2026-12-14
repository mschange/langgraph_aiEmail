# ============================================================================
# services 包的统一出口
#
# 这一层是业务逻辑的唯一归宿。项目里的分工是硬约定：
#
#   api/v1/*      只做「收参数 -> 调 service -> 包 Result」，不写业务判断
#   services/*    业务逻辑、事务边界、跨表编排都在这里
#   repositories/* 只有数据访问，不含业务规则
#
# 好处是接口层薄到几乎不会出错，业务规则改动只发生在 service，
# 而且 service 不依赖 FastAPI，可以脱离 HTTP 直接调用和测试。
#
# 两类 service 的区别：
#   XxxService      单一能力，不碰数据库会话（EmailService 收发邮件、
#                   IntentService 调模型、SendService 发信、DraftService 生成草稿）
#   XxxAppService   应用服务，持有一个 AsyncSession，负责编排 repository
#                   和领域对象、拼装出参 DTO（EmailAppService、DraftAppService、
#                   ReviewAppService、ProcessService）
#
# 关于导入顺序（写脚本或测试时会遇到）：
#   本包与 app.agent 之间存在双向引用——agent 的节点要用 IntentService /
#   DraftService，而 ProcessService 又要用 agent 的 pipeline。
#   从 app.main 进入时加载顺序恰好正确，服务能正常启动；
#   但如果第一句就写 `from app.agent import pipeline`，会撞上
#   "cannot import name 'pipeline' from partially initialized module"。
#   绕开办法：先 import app.services（或 app.main），再 import app.agent。
# ============================================================================

from app.services.email_service import EmailService
from app.services.intent_service import IntentService
from app.services.draft_service import DraftService
from app.services.send_service import SendService
from app.services.email_app_service import EmailAppService
from app.services.process_service import ProcessService
from app.services.draft_app_service import DraftAppService
from app.services.review_app_service import ReviewAppService
from app.services.config_service import ConfigService

__all__ = [
    # 单一能力服务
    "EmailService", "IntentService", "DraftService", "SendService",
    # 应用服务（编排 + 数据库会话）
    "EmailAppService", "ProcessService", "DraftAppService",
    "ReviewAppService", "ConfigService",
]
