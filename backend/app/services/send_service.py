import asyncio
import smtplib
from email.message import EmailMessage
from email.utils import formatdate

from app.core.config import Settings, get_settings
from app.core.error_codes import ErrorCode
from app.core.exceptions import AppError


class SendService:
    """SMTP 发信。只有审核通过的路径会调用这里。"""

    async def send(self, to_addr: str, subject: str, content: str) -> None:
        settings = get_settings()
        if not settings.smtp_host or not settings.smtp_user or not settings.smtp_password:
            raise AppError(ErrorCode.BAD_REQUEST, "SMTP 未配置完整")
        if not to_addr:
            raise AppError(ErrorCode.BAD_REQUEST, "无法解析收件人地址")
        try:
            await asyncio.to_thread(self._send, settings, to_addr, subject, content)
        except AppError:
            raise
        except Exception as exc:
            raise AppError(ErrorCode.SEND_FAILED, f"邮件发送失败：{exc}") from exc

    def _send(self, settings: Settings, to_addr: str, subject: str, content: str) -> None:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = settings.smtp_from or settings.smtp_user
        message["To"] = to_addr
        message["Date"] = formatdate(localtime=True)
        message.set_content(content)
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=30) as smtp:
                smtp.login(settings.smtp_user, settings.smtp_password)
                smtp.send_message(message)
            return
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.ehlo()
            smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(message)
