"""模型接入层：档案驱动的 OpenAI 兼容客户端。

**规则 A12 的边界**：本包**不从环境变量**读取 ``base_url`` / ``api_key`` / ``model``，
档案一律来自 ``app.config``（内部通道拉取器）。

M1 阶段提供**极简**的 OpenAI 兼容调用能力（``factory.ModelClient``）；
M3 引入 LangChain 内核后，上层的 ChatModel 抽象由新内核接管，
而本包的 ``profiles``（档案解析与降级链）保持不变。
"""

from __future__ import annotations

from app.llm.factory import ChatMessage, ChatResult, ModelClient, build_client
from app.llm.profiles import ModelProfile, ProfileSet

__all__ = [
    "ChatMessage",
    "ChatResult",
    "ModelClient",
    "ModelProfile",
    "ProfileSet",
    "build_client",
]
