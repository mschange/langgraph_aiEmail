# ============================================================================
# 草稿领域模型
#
# 一封邮件可以有多条草稿：每次「重新处理」都会新增一条，
# 而不是覆盖旧的。这样保留了 AI 每次生成的原始结果，
# 便于对比调 prompt 前后的效果，也避免误操作把可用草稿冲掉。
# 取用时按 created_at 倒序拿最新那条。
#
# 草稿和审核是一对一：生成草稿的同时创建一条 action 为 NULL 的审核记录，
# 「待审核队列」查的就是这些 action 为空的记录。
# ============================================================================

from __future__ import annotations

from datetime import datetime
from typing import Optional, Any

from pydantic import BaseModel, ConfigDict, Field

import uuid

from app.core.config import settings


class Draft(BaseModel):
    """一条 AI 生成的回复草稿。"""

    # 关掉 pydantic v2 的「受保护命名空间」检查。
    #
    # pydantic 默认把 `model_` 前缀保留给自己（model_dump、model_validate 等），
    # 字段名以 model_ 开头时会打印一条 UserWarning，
    # 提示可能与未来的内置方法冲突。本类的 model_used 正好撞上，
    # 于是每次构造对象都会刷一条警告日志，把真正有用的日志淹掉。
    #
    # 设成空元组表示「不保护任何前缀」，警告消失。
    # 改名（比如叫 llm_model）也能解决，但那要同时改数据库列名和前端字段，
    # 代价远大于一行配置。
    model_config = ConfigDict(protected_namespaces=())

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    # 所属邮件的 id。没有数据库外键约束，由应用层保证一致性
    email_id: str = ""
    content: str = ""

    # 用 default_factory 读配置，而不是把 settings.DEEPSEEK_MODEL 直接写成 default：
    # default 在类定义时就求值，之后即使配置单例被替换也不会跟着变；
    # default_factory 在每次实例化时调用，取到的是当时的配置值。
    model_used: str = Field(default_factory=lambda: settings.DEEPSEEK_MODEL)

    tokens_used: int = 0
    # 生成这条草稿时引用到的外部上下文（文档搜索命中的片段、BUG 记录等），
    # 存成 JSON 而不是拆表：这些内容只用于回溯展示，从不参与查询条件，
    # 拆表会带来 join 成本却换不到任何检索能力。
    context_sources: dict[str, Any] = {}
    # 每次人工改写正文就 +1，用来区分「AI 原文」和「被人动过的版本」
    version: int = 1
    created_at: Optional[datetime] = None
