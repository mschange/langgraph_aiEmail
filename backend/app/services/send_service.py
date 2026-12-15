# ============================================================================
# 邮件发送服务
#
# 通过 163 的 SMTP 把审核通过的回复投递出去。
# 这是整个流程里唯一一个「对外产生真实副作用」的地方——
# 前面所有步骤（意图识别、生成草稿、上下文检索）都只在本系统内部留下数据，
# 只有这一步会把内容发给外部收件人。
#
# 注意 send_reply 是同步方法（smtplib 没有异步版本）。
# 调用方必须用 await asyncio.to_thread(...) 把它丢到线程池里执行，
# 直接在 async 函数里调用会阻塞整个事件循环——SMTP 握手 + 认证 + 投递
# 通常要一两秒，这段时间所有其他请求都会卡住。
# ============================================================================

import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import parseaddr

from app.core.config import settings
from app.core.logging import logger
from app.domain.email import Email


class SendService:

    def send_reply(self, email: Email, content: str, reply_to: str = None):
        """把 content 作为回复正文发给原邮件的发件人。

        参数：
          email     原邮件（用它的 sender 定收件人、subject 定主题）
          content   要投递的正文，来自审核通过时的草稿内容
          reply_to  原邮件的 Message-ID。传了会写 In-Reply-To 头，
                    让回复在客户端里归入同一会话；不传则是一封独立邮件
        """
        # 取裸地址。
        #
        # IMAP 取回的 From 通常是「显示名 <地址>」形式，
        # 例如 世纪恒通公司<A1072@sjht.com>。
        # 而 SMTP 的 RCPT TO 只接受裸地址，把带显示名的整串透传过去，
        # 163 会以 501/550 拒收（报错信息还不直白，容易误判成认证问题）。
        # parseaddr 返回 (显示名, 地址) 二元组，取 [1]。
        recipient = parseaddr(email.sender)[1]
        if not recipient:
            # 解析不出地址说明上游数据有问题（拿不到 RCPT TO 就无法投递），
            # 这里抛 ValueError 让它变成一条带堆栈的 500 错误。
            # 加 !r 是为了让日志里能看到原始串——常见原因是发件人字段是空的
            # 或格式异常，直接看字符串最快
            raise ValueError(f"无法从发件人解析出邮箱地址: {email.sender!r}")

        # 联调开关：把回信统一改投到自己的邮箱，做自发自收验证，不打扰真实收件人。
        #
        # 用 warning 级别而不是 info：这是一次「本应发给 A 却发给了 B」的行为偏离，
        # 必须让它在控制台上显眼到不可能被忽略——万一上线时忘了清空这个配置，
        # 所有客户的回复都会跑到同一个邮箱里，属于严重事故。
        if settings.SMTP_REPLY_OVERRIDE:
            logger.warning(
                f"SMTP_REPLY_OVERRIDE 生效，收件人 {recipient} 改投 "
                f"{settings.SMTP_REPLY_OVERRIDE}"
            )
            recipient = settings.SMTP_REPLY_OVERRIDE

        msg = MIMEMultipart()
        # From 必须是认证账号本身。163 禁止伪造发件人：
        # From 与登录用户不一致时会被直接拒绝，所以这里用配置里的 SMTP_USER，
        # 而不是原邮件的收件人地址
        msg["From"] = settings.SMTP_USER
        msg["To"] = recipient
        # 加 "Re: " 前缀是邮件客户端识别「这是一封回复」的惯例。
        # 对原主题不做前缀去重：已以 Re: 开头时会叠成 "Re: Re: xxx"，
        # 但仍能被正确归入会话
        msg["Subject"] = f"Re: {email.subject}"
        if reply_to:
            msg["In-Reply-To"] = reply_to
        # "plain" + utf-8：只发纯文本。AI 生成的是 Markdown 源码，
        # 当作纯文本投递最安全——若声明成 text/html，
        # 收件端会按 HTML 渲染，正文里的尖括号和标签就可能被当成标记执行
        msg.attach(MIMEText(content, "plain", "utf-8"))

        try:
            # SMTP_SSL：163 的 465 端口是「一开始就 TLS」的模式，
            # 对应 ssl 类；587 端口的 STARTTLS 模式要用 smtplib.SMTP + starttls()，
            # 两者不能混用
            server = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT)
            # 这里用的是授权码而不是邮箱登录密码，见 app/core/config.py 的说明
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            # 第二个参数是收件人列表（信封上的收件人，与 To 头无关）。
            # 虽然只有一个，也必须传列表
            server.sendmail(settings.SMTP_USER, [recipient], msg.as_string())
            # 显式 QUIT 让服务端立刻回收这条会话。
            # 正常路径走完就断开，异常路径下不会执行到这里，
            # 那条连接交给 GC 与超时回收
            server.quit()
            logger.info(f"Reply sent to {recipient}: {email.subject}")
        except Exception as e:
            # 记日志后原样抛出，不在这里包成 AppError：
            # 这一层拿不到「邮件现在处于什么状态」的上下文，
            # 该由调用方（审核服务）决定怎么收场，异常沿调用栈往上交
            logger.error(f"SMTP send failed: {e}")
            raise
