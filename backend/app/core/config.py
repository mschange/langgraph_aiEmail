from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BASE_DIR / ".env"


class Settings(BaseSettings):
    """环境变量到强类型配置。密钥只在服务端使用，接口层负责脱敏。"""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE) if ENV_FILE.exists() else None,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "邮件智能回复"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "email"
    mysql_password: str = "email"
    mysql_db: str = "email_ai"

    imap_host: str = "imap.163.com"
    imap_port: int = 993
    imap_user: str = ""
    imap_password: str = ""
    imap_folder: str = "INBOX"

    smtp_host: str = "smtp.163.com"
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    # 联调时把所有回信改投到这个地址。留空才按原发件人真实投递。
    smtp_reply_override: str = ""

    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"
    deepseek_temperature: float = 0.7

    mysql_echo: bool = False
    mysql_pool_size: int = 5
    mysql_max_overflow: int = 10
    mysql_pool_timeout: int = 30
    mysql_pool_recycle: int = 3600

    log_dir: str = "logs"

    @property
    def MYSQL_HOST(self) -> str:
        return self.mysql_host

    @property
    def MYSQL_PORT(self) -> int:
        return self.mysql_port

    @property
    def MYSQL_USER(self) -> str:
        return self.mysql_user

    @property
    def MYSQL_PASSWORD(self) -> str:
        return self.mysql_password

    @property
    def MYSQL_DATABASE(self) -> str:
        return self.mysql_db

    @property
    def MYSQL_ECHO(self) -> bool:
        return self.mysql_echo

    @property
    def MYSQL_POOL_SIZE(self) -> int:
        return self.mysql_pool_size

    @property
    def MYSQL_MAX_OVERFLOW(self) -> int:
        return self.mysql_max_overflow

    @property
    def MYSQL_POOL_TIMEOUT(self) -> int:
        return self.mysql_pool_timeout

    @property
    def MYSQL_POOL_RECYCLE(self) -> int:
        return self.mysql_pool_recycle

    @property
    def DEEPSEEK_MODEL(self) -> str:
        return self.deepseek_model

    @property
    def DEEPSEEK_API_KEY(self) -> str:
        return self.deepseek_api_key

    @property
    def DEEPSEEK_API_BASE(self) -> str:
        base = self.deepseek_base_url.rstrip("/")
        if base.endswith("/v1"):
            base = base[:-3]
        return base

    @property
    def DEEPSEEK_TEMPERATURE(self) -> float:
        return self.deepseek_temperature

    @property
    def IMAP_HOST(self) -> str:
        return self.imap_host

    @property
    def IMAP_PORT(self) -> int:
        return self.imap_port

    @property
    def IMAP_USER(self) -> str:
        return self.imap_user

    @property
    def IMAP_PASSWORD(self) -> str:
        return self.imap_password

    @property
    def SMTP_HOST(self) -> str:
        return self.smtp_host

    @property
    def SMTP_PORT(self) -> int:
        return self.smtp_port

    @property
    def SMTP_USER(self) -> str:
        return self.smtp_user

    @property
    def SMTP_PASSWORD(self) -> str:
        return self.smtp_password

    @property
    def SMTP_REPLY_OVERRIDE(self) -> str:
        return self.smtp_reply_override

    @property
    def database_url(self) -> str:
        user = quote_plus(self.mysql_user)
        password = quote_plus(self.mysql_password)
        return (
            f"mysql+asyncmy://{user}:{password}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_db}?charset=utf8mb4"
        )

    @property
    def log_path(self) -> Path:
        path = Path(self.log_dir)
        if not path.is_absolute():
            path = BASE_DIR / path
        return path


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
