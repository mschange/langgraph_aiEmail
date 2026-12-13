# ============================================================================
# 意图识别服务
#
# 流程的第一个 AI 节点：判断这封邮件想让收件人做什么，
# 结果决定后面要不要去检索外部知识。
#
#   doc_search -> 去查文档库，把命中片段作为上下文
#   bug_track  -> 去查缺陷系统，把相关记录作为上下文
#   general    -> 不需要外部上下文，直接生成
#   unknown    -> 无法判断，当作一般邮件处理
#
# 直接用 httpx 调 DeepSeek 的 /v1/chat/completions（兼容 OpenAI 协议），
# 没有引入 openai / langchain 的 SDK：这里只需要发一个 POST 解析一段 JSON，
# 用 SDK 反而要多维护一层依赖和它自己的异常体系。
# ============================================================================

import json

import httpx

from app.core.config import settings
from app.core.logging import logger
from app.domain.email import Email, IntentType


# 提示词。
#
# 两点需要留意，改的时候别踩：
#
# 1. 这段字符串会走 .format()，所以「字面量花括号」必须写成双层。
#    最后那行的 {{"intent": ...}} 在格式化之后才变成 {"intent": ...}。
#    如果直接写成单层，.format() 会把 {"intent"...} 当成占位符解析，
#    因为找不到叫 "intent" 的变量而抛 KeyError。
#
# 2. 枚举取值和 IntentType 的成员值一一对应（doc_search / bug_track /
#    general / unknown）。改动这里的用词就要同步改枚举，
#    否则下面 IntentType(intent_str) 会落到 ValueError 分支、全部变成 unknown。
INTENT_PROMPT = """分析以下邮件内容，判断发件人的意图类型：
- doc_search: 需要查找文档/资料/知识
- bug_track: 需要跟踪/查询 BUG 状态
- general: 一般性沟通/问候/通知
- unknown: 无法判断

邮件主题: {subject}
邮件正文: {body}

请以 JSON 格式返回: {{"intent": "类型", "confidence": 0.0~1.0, "reason": "判断理由"}}"""


class IntentService:
    """意图分类。无状态、不碰数据库，每次调用直接发一次 HTTP 请求。"""

    async def classify(self, email: Email) -> dict:
        """对一封邮件做意图分类。

        返回 dict 而不是 pydantic 模型：
            {"intent": IntentType, "confidence": float, "reason": str}
        这个结果最终会被写进 PipelineState 一起往下传，
        用普通 dict 在 LangGraph 的节点间传递最省事。

        这个方法设计成「永远返回结果、不抛异常」：
        模型调用失败时降级为 unknown，让流程继续走完并产出一份草稿。
        """
        prompt = INTENT_PROMPT.format(
            # 只取正文前 2000 字。
            # 两方面的考虑：一是 token 成本与延迟随长度线性增长；
            # 二是判断意图通常看开头就够（对方一般开头就说明来意），
            # 长邮件后面的引用历史和签名档对分类没有帮助，反而是噪声。
            subject=email.subject, body=email.body_text[:2000],
        )
        try:
            # 每次调用建一个客户端。代价是失去连接复用（每次重新 TLS 握手），
            # 换来的是无需管理客户端的生命周期——不需要考虑在 FastAPI 的
            # lifespan 里创建和关闭。这个接口调用频率很低，值得。
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(
                    f"{settings.DEEPSEEK_API_BASE}/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {settings.DEEPSEEK_API_KEY}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": settings.DEEPSEEK_MODEL,
                        "messages": [{"role": "user", "content": prompt}],
                        # 刻意写死 0.3，没有用配置里的 DEEPSEEK_TEMPERATURE（0.7）。
                        # 分类任务要的是稳定复现——同一封邮件每次都应该得到
                        # 同样的标签；0.7 会让结果在边界样本上跳动，
                        # 表现为「重跑一次意向就变了」。
                        # 生成回复才需要高一点的温度来避免模板化。
                        "temperature": 0.3,
                    },
                )
                # 状态码不是 2xx 就抛异常。不加这一步的话，
                # 401（Key 无效）/ 429（限流）的响应体同样能被解析出 JSON，
                # 后续的 ["choices"] 取值会抛 KeyError，
                # 日志里看到的就成了一个莫名其妙的 KeyError 而不是真实的鉴权问题
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]

                # 提取 JSON。
                #
                # 提示词里要求了「以 JSON 格式返回」，但模型经常会加上
                # 解释性的前后缀，或者用 markdown 代码块包起来。
                # 与其在提示词里反复强调、或者写正则去匹配各种变体，
                # 不如直接取「第一个 { 到最后一个 }」之间的内容再解析——
                # 只要响应里有且仅有一个 JSON 对象，这个方法就成立。
                start = content.find("{")
                end = content.rfind("}") + 1
                result = json.loads(content[start:end])

                # 模型返回的标签可能不在枚举里（拼写错误、自由发挥、
                # 或者中英文混用）。这里主动转枚举，转不动就归到 unknown，
                # 不让一个非法标签把整条流程打断
                intent_str = result.get("intent", "unknown")
                try:
                    intent = IntentType(intent_str)
                except ValueError:
                    intent = IntentType.UNKNOWN
                return {
                    "intent": intent,
                    "confidence": float(result.get("confidence", 0.0)),
                    "reason": result.get("reason", ""),
                }
        except Exception as e:
            # 降级而不是上抛。
            #
            # 意图识别的价值是「给草稿提供更好的上下文」，
            # 它失败不代表这封邮件没法回——按一般邮件生成一份草稿
            # 仍然是有用的产出，比整条流程报错、让邮件卡在 processing 状态好得多。
            #
            # reason 里带上异常原文，这样前端展示「判断理由」时
            # 能直接看出是模型调用出了问题，而不是真的判断不出意图
            logger.error(f"Intent classify failed: {e}")
            return {"intent": IntentType.UNKNOWN, "confidence": 0.0, "reason": str(e)}

