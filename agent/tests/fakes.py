"""``create_agent`` 的装配冒烟测试（用假模型，不联网）。

**为什么需要这个测试**：整条装配链（定义 → 工具 → 中间件 → 图）
有十几个模块参与，任何一处签名不对都会在**运行时**才炸。
这个测试用假模型把整条链跑通，确保「装配能成功」。

**假模型**：``langchain_core`` 的 ``GenericFakeChatModel`` 不带工具调用，
因此这里用一个自定义的假模型 —— 它返回带 ``tool_calls`` 的 AIMessage，
用来验证「工具能进入图」这件事。
"""

from __future__ import annotations

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class FakeChatModel(BaseChatModel):
    """假模型：按预设脚本返回消息。

    Attributes:
        responses: 依次返回的响应；用完则重复最后一个。
        calls: 已发生的调用次数。
    """

    responses: list[Any] = []
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        """模型类型标识。"""
        return "fake"

    def _generate(
        self,
        messages: list[Any],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        """产出一个响应。

        Args:
            messages: 消息列表。
            stop: 停止词。
            run_manager: 运行管理器。
            **kwargs: 其它参数。

        Returns:
            生成结果。
        """
        self.calls += 1
        if not self.responses:
            return ChatResult(
                generations=[ChatGeneration(message=AIMessage(content="默认回答"))],
            )
        index = min(self.calls - 1, len(self.responses) - 1)
        message = self.responses[index]
        if isinstance(message, str):
            message = AIMessage(content=message)
        return ChatResult(generations=[ChatGeneration(message=message)])

    def bind_tools(self, tools: list[Any], **kwargs: Any) -> Any:
        """绑定工具（假模型忽略）。

        Args:
            tools: 工具列表。
            **kwargs: 其它参数。

        Returns:
            自身。
        """
        return self


__all__ = ["FakeChatModel"]
