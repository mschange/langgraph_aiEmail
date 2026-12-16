# ============================================================================
# 配置服务
#
# 把 app/core/config.py 里的单例设置整理成给前端看的两个结构。
#
# 这个服务不做任何数据库操作，所以没有 __init__，方法全是 @staticmethod
# ——不需要实例化就能调用，省掉在路由里构造对象的样板。
# 用静态方法而不是模块级函数，是为了让「配置」这件事和其它 service
# 在形式上保持一致，调用方写法（XxxService.method()）统一。
# ============================================================================

from app.core.config import settings


class ConfigService:

    @staticmethod
    def get_email_config() -> dict:
        """邮箱配置（脱敏后）。

        刻意不返回 imap_password / smtp_password：
        这两个字段装的是 163 的授权码，拿到它等于能收发该邮箱的全部邮件，
        属于最高敏感级别。前端页面只需要知道「连的是哪台服务器、用哪个账号」，
        完全不需要看到授权码本身。

        这也意味着配置页无法「回显授权码后原样提交」，
        任何需要修改授权的操作都必须在服务端补全这个字段。
        """
        return {
            "imap_host": settings.IMAP_HOST,
            "imap_port": settings.IMAP_PORT,
            "imap_user": settings.IMAP_USER,
            "smtp_host": settings.SMTP_HOST,
            "smtp_port": settings.SMTP_PORT,
            "smtp_user": settings.SMTP_USER,
        }

    @staticmethod
    def get_ai_config() -> dict:
        """AI 配置（脱敏后）。

        API Key 同样不返回原文，只回一个布尔值 api_key_set，
        让前端能提示「已配置 / 未配置」。整个系统里没有任何接口
        会吐出密钥内容。
        """
        return {
            "deepseek_model": settings.DEEPSEEK_MODEL,
            "deepseek_api_base": settings.DEEPSEEK_API_BASE,
            "deepseek_temperature": settings.DEEPSEEK_TEMPERATURE,
            # bool(...) 把「空字符串」压成 False。
            # 配置单例在进程启动时就定型了，所以这个值反映的是
            # 服务启动那一刻的状态，运行中改 .env 不会让它变化
            "api_key_set": bool(settings.DEEPSEEK_API_KEY),
        }
