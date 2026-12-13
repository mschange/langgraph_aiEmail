"""邮件读取服务：通过 IMAP 协议连接 163 邮箱，把未读邮件解析成领域对象。

这是整条流水线的源头——「读取邮件」那一步。

关于目录结构的一点说明：设计稿里曾把 IMAP 客户端单独放在 utils/imap_client.py，
但实际实现把它合进了本文件。理由是：这个"客户端"只服务于邮件同步这一个场景，
没有第二处调用方，拆成独立文件只会增加跳转成本。真正需要抽象的边界是
"数据库"和"LLM"，不是"每一个第三方协议"。

163 邮箱的两个已知坑，都在本文件里处理：
1. 登录后必须发 ID 命令上报客户端标识，否则后续命令返回 "Unsafe Login"；
2. 未读邮件的序号只能通过 search 拿，且顺序需要反转才是"从新到旧"。
"""

import imaplib
import email as email_lib
from email.header import decode_header
from app.core.config import settings
from app.core.logging import logger
from app.domain.email import Email

# 163 要求登录后上报客户端标识，imaplib 默认未注册 ID 命令。
#
# 为什么必须写这一行：imaplib 内部维护一张「命令 -> 允许的状态」白名单，
# 只有注册过的命令才会被 _command() 放行。ID 是 RFC 2971 定义的扩展命令，
# 标准库里没有预置；不注册就调用，会直接抛 "command ID not supported"。
#
# 为什么值写成 ("AUTH",)：白名单的值是"该命令允许在哪些状态下发送"。
# ID 命令规定只能在已认证状态下发送，所以这里填 AUTH。
# imaplib.Commands 是模块级全局字典，本行在 import 时执行一次即可。
imaplib.Commands["ID"] = ("AUTH",)


def _decode_str(s: str) -> str:
    """解码邮件头里的编码字符串。

    邮件头（Subject / From / To）里的中文不是直接写 UTF-8 的，
    而是按 RFC 2047 编码成 "=?gbk?B?xxxx?=" 这样的形式。
    decode_header 返回的是 (part, charset) 列表，一个头可能被切成多段
    （比如"回复：测试"混了中英文，就可能拆成两段不同字符集），
    所以必须逐段解码再拼接，不能整体 decode。

    charset 兜底为 utf-8：极少数老旧邮件会省略字符集声明，
    此时 decode_header 返回 charset=None；不兜底会直接抛 TypeError。
    """
    parts = decode_header(s)
    return "".join(
        p.decode(c or "utf-8") if isinstance(p, bytes) else p
        for p, c in parts
    )


def _connect() -> imaplib.IMAP4_SSL:
    """连接并登录 163 IMAP，返回已选中 INBOX 的连接。"""
    # 993 是 IMAP over SSL 的标准端口。163 也提供 143 端口（STARTTLS），
    # 但直接用 SSL 端口更省事，不需要额外的 starttls 握手步骤。
    conn = imaplib.IMAP4_SSL(settings.IMAP_HOST, settings.IMAP_PORT)
    # 这里填的是"授权码"而不是登录密码——163 在开启 IMAP 服务时生成的
    # 那串独立口令。用真正的登录密码会认证失败。
    conn.login(settings.IMAP_USER, settings.IMAP_PASSWORD)
    # 顺序不能调换：ID 必须在 login 之后、select 之前。
    # 放在 login 之前会被服务端以"未认证状态不允许此命令"拒绝。
    _report_client_id(conn)
    # select 是"选中某个邮箱文件夹"，不 select 就没法 search/fetch。
    # 固定查 INBOX（收件箱），不扫其他自定义文件夹。
    conn.select("INBOX")
    return conn


def _report_client_id(conn: imaplib.IMAP4_SSL) -> None:
    """发送 IMAP ID；163 缺少这一步会在后续命令返回 Unsafe Login。"""
    # 字段必须成对出现：奇数个元素会拼出不合法的参数串被服务端拒绝。
    # 这些值只是"自报家门"，服务端不做真实性校验，填什么几乎都可以，
    # 但格式必须是 name/value 交替。
    fields = ("name", "email-ai", "version", "1.0.0", "vendor", "email-ai-client")
    # 拼成 IMAP 的列表字面量语法："name" "email-ai" "version" "1.0.0" ...
    # 再整体套一层括号。
    #
    # 为什么用带下划线的私有方法（_simple_command / _untagged_response）：
    # imaplib 没有为 ID 提供公开 API（正是因为它没注册这个命令）。
    # 这是标准库长期存在的空白，社区通行做法就是调这两个内部方法。
    # 风险提示：它们属于 CPython 实现细节，跨大版本升级时需要回归验证。
    typ, dat = conn._simple_command("ID", '("' + '" "'.join(fields) + '")')
    # 回执是 untagged 形式，必须显式收取，否则它会滞留在连接缓冲区里，
    # 污染下一条命令的响应解析（表现为莫名其妙地读到上一条的残留）。
    conn._untagged_response(typ, dat, "ID")


class EmailService:
    """IMAP 同步的封装。同步（阻塞）实现，不写 async def。

    这是刻意的：imaplib 是纯阻塞的 socket 库，硬包成 async 只会得到
    "假装异步"的结果。正确做法是保持同步签名，由调用方
    （EmailAppService.sync_emails）用 asyncio.to_thread 挪到线程池执行，
    这样事件循环不会被整个同步过程卡住。
    """

    def fetch_unread(self, limit: int = 50) -> list[Email]:
        """拉取最近的未读邮件，最多 limit 封，按时间从新到旧返回。"""
        conn = _connect()
        try:
            # search(None, "UNSEEN")：不加筛选条件（None），只要未读的。
            # 返回的 msg_ids[0] 是一串空格分隔的序号字节串
            # （如 b"1 3 5 8"），不是真正的 UID——注意这一点，
            # 本次实现是用序号做定位的。
            _, msg_ids = conn.search(None, "UNSEEN")
            # 取最后 limit 个：序号是递增分配的，越靠后越新，
            # 所以 [-limit:] 拿到的是"最新的 limit 封"。
            # msg_ids[0] 为空字节串表示没有未读邮件，此时直接给空列表，
            # 否则 .split() 虽不会报错，但后面 reversed 处理逻辑没必要走。
            ids = msg_ids[0].split()[-limit:] if msg_ids[0] else []

            emails = []
            # 再反转一次，让最终列表是"新的在前"。
            # 如果不反转，看到的是"最新的在最后"，前端渲染列表时要倒着遍历，很别扭。
            for mid in reversed(ids):
                # RFC822 是"取整封原始邮件"的取法。
                # 响应结构是 [(b'1 (RFC822 {12345}', b'<原始邮件字节>'), b')']，
                # 所以取 data[0][1] 拿第二段——邮件正文的那一段。
                # 这种"嵌套列表取下标"是 imaplib 最难读的部分，别被绕进去。
                _, data = conn.fetch(mid, "(RFC822)")
                raw = data[0][1]
                # message_from_bytes 接 bytes 而不是 str，
                # 因为原始邮件里混着多种编码，必须先按字节收下来再逐段解码。
                msg = email_lib.message_from_bytes(raw)
                subject = _decode_str(msg.get("Subject", ""))
                sender = _decode_str(msg.get("From", ""))
                # To 头可能是 "a@x.com, b@y.com" 这种逗号分隔的多值形式，
                # 这里简单按逗号切分。注意：如果某个显示名里本身带逗号
                # （如 'Doe, John <a@x.com>'），这种切法会切错——
                # 属于已接受的简化，实际收发场景里极少见。
                recipients = [_decode_str(m) for m in msg.get("To", "").split(",")]
                body_text = ""
                body_html = ""
                if msg.is_multipart():
                    # 多部分邮件的标准结构：正文通常是 text/plain 与 text/html
                    # 两个并列的部分，各自还可能嵌套在 multipart/alternative 里。
                    # walk() 会深度遍历所有叶子部分，不用自己处理嵌套层级。
                    for part in msg.walk():
                        ct = part.get_content_type()
                        # 「取第一个匹配的部分」——用 not body_text 作为判据。
                        # 有些邮件会带两个 text/plain（比如正文 + 自动附加的免责声明），
                        # 我们只要第一个（也就是真正被当作正文的那份）。
                        if ct == "text/plain" and not body_text:
                            payload = part.get_payload(decode=True)
                            if payload:
                                # errors="replace"：遇到无法解码的字节就替换成
                                # U+FFFD，而不是抛 UnicodeDecodeError。
                                # 这一点是必须的：一封正文里混了非法字节的邮件
                                # 不该让整次同步失败，把 50 封里已经拿到的 49 封
                                # 全部丢掉。
                                body_text = payload.decode("utf-8", errors="replace")
                        elif ct == "text/html" and not body_html:
                            payload = part.get_payload(decode=True)
                            if payload:
                                body_html = payload.decode("utf-8", errors="replace")
                else:
                    # 单部分邮件没有 text/plain 的类型声明，整个 payload 就是正文。
                    # 这种邮件在老系统里很常见。
                    payload = msg.get_payload(decode=True)
                    if payload:
                        body_text = payload.decode("utf-8", errors="replace")

                emails.append(Email(
                    # 这里存的是 IMAP 序号（如 "42"），不是真正意义上的 UID。
                    # 序号在同一会话内有效，但会随删信而变化；
                    # 对"同一连接内同步一轮"的用法来说够用。
                    uid=mid.decode(),
                    subject=subject,
                    sender=sender,
                    recipients=recipients,
                    body_text=body_text,
                    body_html=body_html,
                ))
            return emails
        except Exception as e:
            logger.error(f"IMAP fetch failed: {e}")
            # 不吞异常：同步失败（网络断、授权码失效、被限流）
            # 必须让上层知道，前端才能提示"同步失败"而不是"同步成功，0 封新邮件"。
            raise
        finally:
            # 用 finally 保证无论成功失败都关连接。
            # 不关的话服务端会攒着会话，163 对并发 IMAP 连接数有限制，
            # 攒多了会拒绝新连接。
            try:
                conn.logout()
            except Exception:
                # logout 本身失败（比如连接已经断了）不用管，
                # 更不能让它盖住上面正在抛出的原始异常。
                # 异常处理里的"清理动作"吞掉自己的异常，是标准做法。
                pass

    def mark_as_read(self, uid: str):
        """把某封邮件标记为已读（加 \\Seen 标志）。"""
        conn = _connect()
        try:
            # "+FLAGS" 是"追加标志位"的语义（改成 "-FLAGS" 就是移除）。
            # "\\Seen" 在 Python 源码里表示"反斜杠 + Seen"这两个语义字符；
            # 这里必须写双反斜杠，写成单反斜杠会被当成无效转义序列，
            # 触发 SyntaxWarning（Python 3.12 起）且语义容易看错。
            conn.store(uid, "+FLAGS", "\\Seen")
        finally:
            try:
                conn.logout()
            except Exception:
                pass
