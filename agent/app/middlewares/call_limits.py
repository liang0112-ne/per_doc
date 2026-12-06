"""调用次数护栏：工具调用与模型调用上限。

**为什么需要**：模型可能陷入「调工具 → 看结果 → 再调同一个工具」的循环。
每次循环都消耗 token 且延迟递增，而用户看到的只是「转圈」。

**为什么不用 LangChain 原生的 ``ToolCallLimitMiddleware``**：原生版本在
超限时**直接抛异常**中断整轮对话。这里改成**优雅降级** ——
超限后注入一条提示让模型收尾，把已经拿到的结果整理成回答。

**为什么这个差别重要**：用户在问答场景下更想要「一个基于已有信息的回答」，
而不是一个 500 错误。异常中断会让整轮对话白跑。

**计数口径**：

- 工具调用按**实际发生的调用**计数（含失败重试）；
- 模型调用按**每次请求模型**计数（含评审环节的复核调用）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from langchain.agents.middleware import AgentMiddleware, Runtime
from langchain_core.messages import ToolMessage

from app.graph.state import HarnessState

logger = logging.getLogger(__name__)

# 超限时的提示语
LIMIT_HINT = "已达到本轮的工具调用上限。请**停止继续调用工具**，" "用已经获得的信息给出完整回答；若信息不足，明确说明缺什么。"


@dataclass
class CallBudget:
    """调用预算。

    Attributes:
        max_tool_calls: 工具调用上限。
        max_model_calls: 模型调用上限。
        tool_calls: 已用工具调用数。
        model_calls: 已用模型调用数。
    """

    max_tool_calls: int = 8
    max_model_calls: int = 12
    tool_calls: int = 0
    model_calls: int = 0

    @property
    def tool_exhausted(self) -> bool:
        """工具预算是否耗尽。"""
        return self.tool_calls >= self.max_tool_calls

    @property
    def model_exhausted(self) -> bool:
        """模型预算是否耗尽。"""
        return self.model_calls >= self.max_model_calls


@dataclass
class CallLimitMiddleware(AgentMiddleware[HarnessState]):
    """调用次数护栏中间件。

    Attributes:
        budget: 调用预算。
        _tool_names: 需要计数的工具名（空表示全部）。
    """

    state_schema = HarnessState
    budget: CallBudget = field(default_factory=CallBudget)
    _tool_names: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        """中间件名。"""
        return "CallLimitMiddleware"

    def _counts(self, tool_name: str) -> bool:
        """某个工具调用是否计入预算。

        Args:
            tool_name: 工具名。

        Returns:
            是否计数。
        """
        if not self._tool_names:
            return True
        return tool_name in self._tool_names

    def before_model(self, state: HarnessState, runtime: Runtime) -> dict[str, Any] | None:
        """模型调用前检查预算。

        Args:
            state: 当前状态。
            runtime: 运行时。

        Returns:
            状态更新；未超限时返回 ``None``。
        """
        self.budget.model_calls += 1
        if self.budget.model_exhausted:
            logger.info("已达模型调用上限 %s", self.budget.max_model_calls)
        return None

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        """工具调用前检查预算，超限则直接返回提示（同步）。

        Args:
            request: 工具调用请求。
            handler: 下游处理函数。

        Returns:
            工具结果消息。
        """
        blocked = self._check(request)
        if blocked is not None:
            return blocked
        return handler(request)

    async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
        """工具调用前检查预算，超限则直接返回提示（异步）。

        **为什么必须有这个方法**：LangChain 的中间件基类里，
        ``awrap_tool_call`` 默认抛 ``NotImplementedError``。
        本服务跑的是 **async**（``agent.astream``）——
        只实现同步版的话，**每一次工具调用都会崩**。

        Args:
            request: 工具调用请求。
            handler: 下游处理函数（异步）。

        Returns:
            工具结果消息。
        """
        blocked = self._check(request)
        if blocked is not None:
            return blocked
        return await handler(request)

    def _check(self, request: Any) -> ToolMessage | None:
        """检查预算并计数。

        **为什么抽出来**：同步与异步两个入口的判定逻辑**必须完全一致** ——
        两份实现迟早会漂移，而漂移的表现是「同步能限流、异步不能」。

        Args:
            request: 工具调用请求。

        Returns:
            超限时返回提示消息；未超限返回 ``None``。
        """
        tool_name = getattr(request, "tool_call", None)
        name = ""
        if isinstance(tool_name, dict):
            name = str(tool_name.get("name", ""))
        elif tool_name is not None:
            name = str(getattr(tool_name, "name", ""))

        if self._counts(name):
            self.budget.tool_calls += 1

        if self.budget.tool_exhausted:
            logger.info("已达工具调用上限 %s", self.budget.max_tool_calls)
            return ToolMessage(
                content=LIMIT_HINT,
                tool_call_id=_tool_call_id(request),
                name=name or "unknown",
                status="error",
            )

        return None


def _tool_call_id(request: Any) -> str:
    """取工具调用 id。

    Args:
        request: 工具调用请求。

    Returns:
        调用 id；取不到时返回空串。
    """
    call = getattr(request, "tool_call", None)
    if isinstance(call, dict):
        return str(call.get("id", ""))
    return str(getattr(call, "id", "") or "")


__all__ = ["LIMIT_HINT", "CallBudget", "CallLimitMiddleware"]
