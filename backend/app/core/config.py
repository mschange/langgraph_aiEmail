# ============================================================================
# 全局配置
#
# 所有可调参数集中在这一处声明，代码里一律 `from app.core.config import settings`
# 取值，不允许在业务代码里写死主机名、端口、密钥。
#
# 取值优先级（pydantic-settings 的固定行为，从高到低）：
#   1. 进程环境变量        export MYSQL_HOST=xxx
#   2. .env 文件里的同名项
#   3. 本文件里写的字段默认值
#
# 第 1 条最容易踩坑：如果 shell 的 rc 文件（.zshrc / .bash_profile）里
# export 过同名变量，它会静默盖掉 .env 的值，而且从代码和 .env 上完全看不出
# 异常表现（比如明明 .env 里配了正确的 Key，请求却一直报鉴权失败）。
# 排查这类问题时先执行 `env | grep 变量名` 确认环境里到底有什么。
#
# 关于密钥：
#   .env 已加入 .gitignore，真实授权码 / API Key 只存在于本地 .env；
#   仓库里的 .env.example 只放占位符。本文件的默认值一律为空字符串，
#   绝不写任何真实凭据，否则一旦提交就等于泄漏。
# ============================================================================

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # ------------------------------------------------------------------
    # App：应用元信息
    # ------------------------------------------------------------------
    APP_NAME: str = "邮件智能回复系统"
    # development / production，标识当前运行环境
    APP_ENV: str = "development"
    DEBUG: bool = True

    # ------------------------------------------------------------------
    # MySQL：业务主库（邮件、草稿、审核记录都在这里）
    # ------------------------------------------------------------------
    # 默认 localhost 是给「本机直接跑 uvicorn」用的。
    # 在 docker compose 里必须改成服务名 mysql——容器内的 localhost
    # 指向容器自己，连不到宿主机上的数据库，这是最常见的一个部署坑。
    MYSQL_HOST: str = "localhost"
    MYSQL_PORT: int = 3306
    MYSQL_USER: str = "root"
    MYSQL_PASSWORD: str = ""
    MYSQL_DATABASE: str = "email_ai"

    # 连接池参数。asyncmy 建立一条 MySQL 连接要经历 TCP + 握手 + 认证，
    # 每个请求都新建连接的话延迟和数据库连接数都扛不住，所以常驻一个池。
    MYSQL_POOL_SIZE: int = 10       # 池内常驻连接数
    MYSQL_MAX_OVERFLOW: int = 20    # 高峰时允许临时超出常驻数的连接，用完即关
    MYSQL_POOL_TIMEOUT: int = 30    # 池满时最多等多少秒，超时抛异常而不是无限挂住
    # 连接最长存活时间（秒）。MySQL 服务端 wait_timeout 默认 8 小时会单方面
    # 断开空闲连接，客户端并不知情，下次取出来用就报
    # "MySQL server has gone away"。设成 3600 让池在服务端动手之前
    # 主动把老连接换掉。（配合 mysql.py 里的 pool_pre_ping 双保险。）
    MYSQL_POOL_RECYCLE: int = 3600
    MYSQL_ECHO: bool = False        # True 时把每条 SQL 打到日志，只在排查 ORM 行为时临时开

    # ------------------------------------------------------------------
    # 163 邮箱
    #
    # 注意 *_PASSWORD 填的是「授权码」而不是邮箱登录密码。
    # 163 要求先在网页端设置里开启 IMAP/SMTP 服务并单独生成授权码，
    # 用登录密码连会被拒。
    # ------------------------------------------------------------------
    IMAP_HOST: str = "imap.163.com"
    IMAP_PORT: int = 993            # 993 = IMAP over SSL，163 不提供明文 143
    IMAP_USER: str = ""
    IMAP_PASSWORD: str = ""
    SMTP_HOST: str = "smtp.163.com"
    SMTP_PORT: int = 465            # 465 = SMTP over SSL（对应代码里的 SMTP_SSL）
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    # 回信收件人覆盖：非空时所有回复都改投到这个地址，用于联调期自发自收，
    # 避免 AI 草稿误发给真实客户；置空则按原邮件发件人投递。
    # 这是个安全阀：AI 生成的内容在审核环节万一被误点「通过」，
    # 有它在就不会真的打扰到外部收件人。上线前务必确认为空。
    SMTP_REPLY_OVERRIDE: str = ""

    # ------------------------------------------------------------------
    # DeepSeek：意图识别与草稿生成都走它
    # 官方 API 兼容 OpenAI 的 /chat/completions 协议，
    # 所以换模型供应商时只需要改这三个值加 llm.py 的调用方式。
    # ------------------------------------------------------------------
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_API_BASE: str = "https://api.deepseek.com"
    # deepseek-chat 是对话模型；deepseek-reasoner 是推理模型，
    # 更慢也更贵，本系统的两个任务（分类、写信）用不到
    DEEPSEEK_MODEL: str = "deepseek-chat"
    # 0.7 是折中：太低回复千篇一律像模板，太高容易编造事实。
    # 意图分类其实更适合调低（要的是稳定），生成回复适合稍高（要的是自然），
    # 两处共用这一个值。
    DEEPSEEK_TEMPERATURE: float = 0.7

    # pydantic v2 用 model_config，不再认内部 class Config。
    # 这两个值和文档一致：从进程工作目录读 .env，编码固定 utf-8。
    # 路径相对于启动时的工作目录，不是相对于本文件——
    # 所以必须在 backend/ 目录下启动 uvicorn，换目录就会读不到 .env，
    # 表现为所有配置都退回默认值（数据库连不上、Key 为空）。
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )


# 模块级单例。
#
# 整个进程只实例化一次，之后所有 import 拿到的都是同一个对象，
# 好处是配置只解析一遍、各处取值一致。
#
# 代价是它是「启动时快照」：进程跑起来之后再改 .env 不会生效，必须重启。
# 配置接口因此定位为「只读回显」——变更配置统一走 .env 文件 + 重启这一条
# 路径；运行时改配置则要连带解决「谁去更新这个单例、已经建好的连接池
# 和 LLM 客户端怎么重建」这一串问题，复杂度不值得摊到所有取值方。
settings = Settings()
