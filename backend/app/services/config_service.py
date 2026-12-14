from app.core.config import get_settings
from app.schemas.response import AIConfigDTO, EmailConfigDTO


class ConfigService:
    """配置只读，并且脱敏。密钥永远不离开服务端。"""

    def get_email(self) -> EmailConfigDTO:
        settings = get_settings()
        return EmailConfigDTO(
            imap_host=settings.imap_host,
            imap_port=settings.imap_port,
            imap_user=settings.imap_user,
            imap_folder=settings.imap_folder,
            imap_password_configured=bool(settings.imap_password),
            smtp_host=settings.smtp_host,
            smtp_port=settings.smtp_port,
            smtp_user=settings.smtp_user,
            smtp_from=settings.smtp_from or settings.smtp_user,
            smtp_password_configured=bool(settings.smtp_password),
        )

    def get_ai(self) -> AIConfigDTO:
        settings = get_settings()
        return AIConfigDTO(
            provider="deepseek",
            base_url=settings.deepseek_base_url,
            model=settings.deepseek_model,
            api_key_configured=bool(settings.deepseek_api_key),
        )

    def get_email_config(self) -> EmailConfigDTO:
        return self.get_email()

    def get_ai_config(self) -> AIConfigDTO:
        return self.get_ai()
