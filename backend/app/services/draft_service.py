"""草稿生成服务：把「原邮件 + 意图判断 + 检索上下文」拼成提示词，调 DeepSeek 生成回复草稿。

它在 Pipeline 中的位置是「生成回复草稿」那一步：上游是意图识别（可能还带文档搜索 / BUG 跟踪
产出的上下文），下游是把结果落库成 drafts 记录并创建 review 待审。

与 IntentService 的三个关键差异（这两条链路虽然都是调 DeepSeek，但定位不同）：

1. temperature 取值来源不同
   - 本服务读配置 ``settings.DEEPSEEK_TEMPERATURE``（默认 0.7），刻意偏高。
     写回复需要一点"人味"，措辞略有变化反而自然，每次生成都完全一样才奇怪。
   - 意图识别则硬编码 0.3，分类任务要的是稳定复现，不是文采。
2. 失败处理策略相反
   - 本服务 ``raise``：草稿是本系统的核心产物，生成失败必须让调用方知道。
     吞掉异常返回一句空草稿，会让人工审核环节面对一份内容为空的东西，
     比直接报错更难排查。
   - 意图识别则降级为 unknown 继续走：分类失败不该阻断整条流水线。
3. 输入输出形态不同
   - 本服务接收的是 ``intent_result: dict``（IntentService 的原始返回值），
     而不是 IntentResult 领域对象——因为 Pipeline 里流传的就是 dict。
"""

import httpx
from app.core.config import settings
from app.core.logging import logger


# 提示词模板。注意这是 ``str.format()`` 的模板，占据位是单层花括号 {name}。
# 提示词正文里如果需要出现字面花括号（例如要求模型输出 JSON 示例），必须写成 {{ }}，
# 否则 format() 会把它当成占位符抛 KeyError。本模板不需要输出 JSON，故没有双花括号。
GENERATE_PROMPT = """你是专业的邮件回复助手。请根据以下信息生成回复草稿：

## 原始邮件
主题: {subject}
发件人: {sender}
正文: {body}

## 意图分析
意图类型: {intent}
判断理由: {reason}

## 参考上下文
{context}

## 要求
- 回复要专业、简洁、有礼貌
- 如果涉及文档，请附上文档链接
- 如果涉及 BUG，请说明当前处理状态
- 使用中文回复

请生成回复内容："""


class DraftService:
    """无状态服务，不持有数据库会话。

    它只负责"把提示词变成一段文本"；落库、建审核记录这些带事务的动作
    在 ProcessService 里完成。
    """

    async def generate(self, email, intent_result: dict, context: str = "") -> dict:
        """根据邮件与意图结果生成回复草稿。

        :param email: 领域对象 Email，需要 subject / sender / body_text
        :param intent_result: IntentService.classify 的返回值，
                              至少包含 "intent"（IntentType 枚举）与 "reason"
        :param context: 文档搜索 / BUG 跟踪产出的上下文文本；为空表示无需外部信息
        :return: {"content": 草稿正文, "tokens_used": 本次消耗的总 token 数}
        """
        prompt = GENERATE_PROMPT.format(
            subject=email.subject,
            sender=email.sender,
            # 截断到 3000 字符：邮件正文动辄上万字（转发链、签名档），
            # 全量拼进去既烧 token 又容易超出模型上下文窗口。
            # 3000 足够覆盖正常商务邮件的正文主体。
            body=email.body_text[:3000],
            # intent 是 IntentType 枚举，要取 .value 转成字符串才能格式化。
            # 直接 format 枚举会输出 "IntentType.DOC_SEARCH" 这种带类名的形式，
            # 模型也能懂但不如 "doc_search" 干净。
            intent=intent_result["intent"].value,
            # reason 用 .get 而不是 []，因为它是可选的说明性字段；
            # 缺失时给空串，模板里就只剩一行 "判断理由: "，不影响整体结构。
            reason=intent_result.get("reason", ""),
            # context 为空时给一句显式占位。如果留空白，
            # "## 参考上下文" 这个标题下面就什么都没有，
            # 模型可能误以为信息被截断了而自行编造内容。
            context=context or "无额外上下文",
        )
        try:
            # 超时 60 秒：生成类请求的输出长度远大于分类请求（分类只回一行 JSON），
            # 慢一些是正常的，不能沿用意图识别的 30 秒。
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.post(
                    # 三点说明这个 URL 的拼接约定：
                    # 1. settings.DEEPSEEK_API_BASE 的值不含 /v1（默认 https://api.deepseek.com），
                    #    版本段由这里补上；
                    # 2. 因此若要从 OpenAI 换到某个兼容网关，只需改 BASE，不必动代码；
                    # 3. intent_service.py 里用的是同一套拼接，两边必须保持一致，
                    #    否则换 BASE 时会出现一个改了一个没改的漏网之鱼。
                    f"{settings.DEEPSEEK_API_BASE}/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {settings.DEEPSEEK_API_KEY}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": settings.DEEPSEEK_MODEL,
                        "messages": [{"role": "user", "content": prompt}],
                        # 与意图识别不同，这里用配置里的温度（默认 0.7）。
                        # 草稿是给人当写作文本的，适度随机更自然。
                        "temperature": settings.DEEPSEEK_TEMPERATURE,
                    },
                )
                # 先查 HTTP 状态再取 body：401/402/429 这类错误，
                # 响应体里没有 choices 字段，直接下标取值会抛
                # KeyError/IndexError，把"密钥失效"误报成"响应格式异常"。
                resp.raise_for_status()
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                # usage 字段在正常情况下一定有，但不同供应商/网关的实现有差异，
                # 用链式 get 兜底为 0，避免因为一个统计字段缺失让整次生成失败。
                tokens = data.get("usage", {}).get("total_tokens", 0)
                return {"content": content, "tokens_used": tokens}
        except Exception as e:
            logger.error(f"Draft generate failed: {e}")
            # 关键差异点：这里必须 raise，不能像意图识别那样吞异常返回占位值。
            # 调用方（ProcessService）捕获后会做两件事：
            # 把邮件状态从 processing 回退成 pending，并向接口层报错。
            # 如果这里返回空草稿，用户会在审核列表里看到一条空白记录，
            # 既不知道出了什么错，也失去了重试的入口。
            raise
