"""模型实例工厂：按档案创建 OpenAI 兼容客户端。

**规则 A12 的落点**：本模块**不读环境变量**取 ``base_url`` / ``api_key`` / ``model``。
档案由 ``app.config``（内部通道拉取器）提供。

**为什么自带极简 HTTP 客户端而不装 langchain**：
M1 只需要「按档案发起一次 OpenAI 兼容调用」的能力，
而 M3 才引入 LangChain 化的 ChatModel 抽象。现在引入 langchain 会让
「档案驱动」这件事被框架的全局配置（``OPENAI_API_KEY`` 等环境变量）污染 ——
那正是规则 A12 要消除的东西。

因此这里用 ``httpx`` 实现一个**最小**的 OpenAI 兼容调用器：
请求体、鉴权头、超时、重试语义都显式写死，不依赖任何隐式全局状态。
M3 引入 LangChain 时，本模块保留为「档案 → 端点参数」的解析层，
上层的 ChatModel 构造由新内核接管。

**重试语义**：只对网络错误与 5xx 重试，4xx 不重试 ——
鉴权失败重试多少次都不会成功，只会浪费额度。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import settings
from app.core.exceptions import ModelError
from app.llm.profiles import ModelProfile

logger = logging.getLogger(__name__)

# 网络错误 / 5xx 的重试次数；4xx 不重试
DEFAULT_MAX_RETRIES = 2


@dataclass(frozen=True)
class ChatMessage:
    """一条对话消息。

    Attributes:
        role: 角色（``system`` / ``user`` / ``assistant`` / ``tool``）。
        content: 文本内容。
    """

    role: str
    content: str


@dataclass(frozen=True)
class ChatResult:
    """一次模型调用的结果。

    Attributes:
        content: 模型的文本输出。
        model: 端点回报的模型名。
        prompt_tokens: 输入 token 数；端点未回报时为 0。
        completion_tokens: 输出 token 数；端点未回报时为 0。
    """

    content: str
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        """总 token 数。"""
        return self.prompt_tokens + self.completion_tokens


class ModelClient:
    """按档案发起的 OpenAI 兼容客户端。

    **它是无状态的**：档案在构造时固定下来，不在调用之间漂移。
    需要换档案时由上层重建实例 —— 这保证「一次会话内用同一套配置」，
    避免中途换模型导致上下文与计费口径混乱。
    """

    def __init__(
        self,
        profile: ModelProfile,
        *,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        """初始化客户端。

        Args:
            profile: 模型档案。
            max_retries: 网络错误 / 5xx 的重试次数。

        Raises:
            ModelError: 档案不可用（缺端点 / 模型名 / Key）。
        """
        if not profile.base_url or not profile.model:
            raise ModelError("模型档案缺少端点地址或模型名")
        self._profile = profile
        self._max_retries = max_retries

    @property
    def profile(self) -> ModelProfile:
        """当前档案。"""
        return self._profile

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | None = None,
    ) -> ChatResult:
        """发起一次对话调用。

        Args:
            messages: 消息列表。
            tools: 工具定义（OpenAI 兼容格式）。
            tool_choice: 工具选择策略；``"required"`` 表示强制调用工具（规则 B8）。

        Returns:
            调用结果。

        Raises:
            ModelError: 端点报错、响应不可解析等。
        """
        body: dict[str, Any] = {
            "model": self._profile.model,
            "messages": [
                {"role": item.role, "content": item.content} for item in messages
            ],
            "temperature": self._profile.temperature,
            "max_tokens": self._profile.max_tokens,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice or "auto"
        return self._request(body)

    def _request(self, body: dict[str, Any]) -> ChatResult:
        """发送请求并解析响应（含重试）。"""
        url = f"{self._profile.base_url}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._profile.api_key}",
        }
        timeout = httpx.Timeout(self._profile.timeout)

        last_error: str = ""
        for attempt in range(self._max_retries + 1):
            try:
                with httpx.Client(timeout=timeout) as client:
                    response = client.post(url, json=body, headers=headers)
            except httpx.HTTPError as exc:
                last_error = type(exc).__name__
                logger.warning(
                    "模型调用失败 (attempt=%s/%s): %s",
                    attempt + 1,
                    self._max_retries + 1,
                    last_error,
                )
                if attempt >= self._max_retries:
                    break
                continue

            if response.status_code >= 500 and attempt < self._max_retries:
                # 5xx 是服务端临时故障，重试有意义
                last_error = f"HTTP {response.status_code}"
                continue
            if response.status_code >= 400:
                # 4xx 重试无意义，直接翻译成可读错误
                raise ModelError(self._explain(response.status_code))
            return self._parse(response)

        raise ModelError(f"模型服务不可用（{last_error or '未知原因'}）")

    def _parse(self, response: httpx.Response) -> ChatResult:
        """解析 OpenAI 兼容响应。"""
        try:
            payload = response.json()
        except (ValueError, json.JSONDecodeError) as exc:
            raise ModelError("模型服务返回了无法解析的响应") from exc
        if not isinstance(payload, dict):
            raise ModelError("模型服务返回了非法响应")
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ModelError("模型服务未返回任何结果")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = ""
        if isinstance(message, dict):
            content = str(message.get("content") or "")
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            usage = {}
        return ChatResult(
            content=content,
            model=str(payload.get("model", self._profile.model)),
            prompt_tokens=int(usage.get("prompt_tokens", 0) or 0),
            completion_tokens=int(usage.get("completion_tokens", 0) or 0),
        )

    @staticmethod
    def _explain(status_code: int) -> str:
        """把状态码翻译成可读错误。"""
        if status_code in (401, 403):
            return "模型鉴权失败：API Key 无效或无权限"
        if status_code == 404:
            return "模型端点不存在：请检查 Base URL 与模型名"
        if status_code == 429:
            return "模型触发限流：请稍后重试或检查账户额度"
        if status_code >= 500:
            return "模型服务返回服务端错误"
        return f"模型服务拒绝了请求（HTTP {status_code}）"


def build_client(profile: ModelProfile) -> ModelClient:
    """按档案创建客户端。

    重试次数取自 agent 的运行配置（``AGENT_LLM_MAX_RETRIES``）——
    它是「与模型选择无关」的运行参数，不属于规则 A12 管辖的「模型配置」。

    Args:
        profile: 模型档案。

    Returns:
        模型客户端。
    """
    return ModelClient(profile, max_retries=settings.llm_max_retries)


__all__ = [
    "ChatMessage",
    "ChatResult",
    "ModelClient",
    "build_client",
]
