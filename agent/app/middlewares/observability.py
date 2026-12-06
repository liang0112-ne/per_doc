"""可观测性中间件：路由透出 + token 用量采集。

**为什么把这两件事放一起**：它们都回答「这轮到底发生了什么」，
而且都不影响模型的决策 —— 属于**旁路观察**。

**路由为什么要透出**：前端要显示「这轮由哪个智能体接的、为什么」。
路由判定发生在**装配期**（``select_definition``），而中间件跑在**运行期** ——
两者之间靠 ``HarnessState.agent_name`` / ``routing_reason`` 传递。

**用量为什么要采集**：token 消耗是**成本与配额的唯一依据**。
LangChain 的流式模式下 usage 挂在**最后一个 chunk** 上，
从流里刮取需要额外去重逻辑；**回调**的「一次调用一次触发」语义天然正确。

**为什么不用 LangChain 自带的回调机制**：那需要把回调对象注入模型实例，
而模型实例是**跨请求复用**的（按配置版本缓存）—— 回调会串到别的请求上。
自己实现一次调用一次触发的钩子更可控。

**边界**：本模块只**记录**，不**判断**。采集失败绝不能让对话失败。
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any

from langchain.agents.middleware import AgentMiddleware, Runtime

from app.graph.state import HarnessState

logger = logging.getLogger(__name__)

# 累计用量字段名
USAGE_KEYS = ("input_tokens", "output_tokens", "total_tokens")


@dataclass
class UsageAccumulator:
    """token 用量累加器。

    **为什么要按「模型调用次数」而不是「消息数」累加**：一次模型调用
    可能产生多条消息（工具调用 + 工具结果 + 再次调用），
    但 usage 是**每次模型调用**一份 —— 按消息数累加会翻倍。

    Attributes:
        calls: 模型调用次数。
        input_tokens: 输入 token 累计。
        output_tokens: 输出 token 累计。
        estimated: 是否有估算值混入（真实端点不返回 usage 时）。
        _lock: 累加锁（工具调用与模型调用可能并发）。
    """

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add(self, usage: Any) -> None:
        """累加一次模型调用的用量。

        **为什么「没有 usage」也算一次调用**：有些端点不返回 usage。
        此时 token 数是 0，但**调用次数是真实信息** ——
        它是「这一轮跑了几次模型」的唯一记录。

        Args:
            usage: usage 对象或字典；取不到有效值时按估算处理。
        """
        values = _extract_usage(usage)
        with self._lock:
            self.calls += 1
            self.input_tokens += values.get("input_tokens", 0)
            self.output_tokens += values.get("output_tokens", 0)
            # 只要**有一次**拿不到真实值，整个统计就是「混合的」——
            # 标成估算比给出一个看起来精确但偏低的数字诚实。
            if values.get("estimated"):
                self.estimated = True

    @property
    def total_tokens(self) -> int:
        """总 token 数。"""
        return self.input_tokens + self.output_tokens

    def to_dict(self) -> dict[str, Any]:
        """转成载荷。

        Returns:
            载荷字典。
        """
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "calls": self.calls,
            "estimated": self.estimated,
        }


class ObservabilityMiddleware(AgentMiddleware[HarnessState]):
    """可观测性中间件。

    Attributes:
        agent_name: 本轮选定的智能体名。
        routing_reason: 路由判定理由。
        usage: 用量累加器。
    """

    state_schema = HarnessState

    def __init__(
        self,
        *,
        agent_name: str = "",
        routing_reason: str = "",
    ) -> None:
        """初始化中间件。

        Args:
            agent_name: 本轮选定的智能体名。
            routing_reason: 路由判定理由。
        """
        self.agent_name = agent_name
        self.routing_reason = routing_reason
        self.usage = UsageAccumulator()
        self.tools = []

    @property
    def name(self) -> str:
        """中间件名。"""
        return "ObservabilityMiddleware"

    def before_agent(self, state: HarnessState, runtime: Runtime) -> dict[str, Any] | None:
        """把路由判定写进状态。

        Args:
            state: 当前状态。
            runtime: 运行时（未使用，签名对齐框架）。

        Returns:
            状态更新；没有路由信息时返回 ``None``。
        """
        if not self.agent_name and not self.routing_reason:
            return None
        return {
            "agent_name": self.agent_name,
            "routing_reason": self.routing_reason,
        }

    def after_model(self, state: HarnessState, runtime: Runtime) -> dict[str, Any] | None:
        """采集本轮模型调用的 token 用量。

        **为什么要在这里采集**：``after_model`` 在**每次模型调用后**跑一次 ——
        正好对应「一次调用一次 usage」。多轮工具调用会跑多次，累加自然成立。

        **为什么「没有 usage」也要记一次调用**：有些端点（自建推理、
        部分代理）根本不返回 usage。此时 token 数是 0，
        但**调用次数仍然是真实信息** —— 它是「这一轮跑了几次模型」的
        唯一记录。不记的话，用量事件整个消失，
        前端连「跑过模型没有」都看不出来。

        Args:
            state: 当前状态。
            runtime: 运行时（未使用，签名对齐框架）。

        Returns:
            状态更新；不需要在此返回（用量在 ``after_agent`` 汇总）。
        """
        self.usage.add(_last_usage(state))
        return None

    def after_agent(self, state: HarnessState, runtime: Runtime) -> dict[str, Any] | None:
        """把累计用量写进状态，供前端与上报使用。

        Args:
            state: 当前状态。
            runtime: 运行时（未使用，签名对齐框架）。

        Returns:
            状态更新；没有模型调用过时返回 ``None``。
        """
        if self.usage.calls == 0:
            return None
        return {"usage": self.usage.to_dict()}


def _extract_usage(usage: Any) -> dict[str, Any]:
    """从 usage 对象里取 token 数。

    **为什么要容错这么多形态**：不同厂商的 usage 结构不一样 ——
    ``usage_metadata`` 是字典、``response_metadata`` 里又是一个字典、
    还有的直接挂在属性上。逐个试，试不到就按估算处理。

    Args:
        usage: usage 对象或字典。

    Returns:
        含 ``input_tokens`` / ``output_tokens`` / ``total_tokens`` /
        ``estimated`` 的字典。
    """
    empty = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "estimated": True}

    if usage is None:
        return empty
    if isinstance(usage, dict):
        data: Any = usage
    else:
        data = getattr(usage, "usage_metadata", None)
        if not isinstance(data, dict) or not data:
            data = getattr(usage, "response_metadata", None)
            if not isinstance(data, dict):
                data = None
            else:
                nested = data.get("token_usage")
                data = nested if isinstance(nested, dict) else None
        if data is None:
            data = getattr(usage, "usage", None)

    if not isinstance(data, dict) or not data:
        return empty

    input_tokens = _as_int(data.get("input_tokens", data.get("prompt_tokens", 0)))
    output_tokens = _as_int(data.get("output_tokens", data.get("completion_tokens", 0)))
    total_tokens = _as_int(data.get("total_tokens", 0)) or (input_tokens + output_tokens)

    if input_tokens == 0 and output_tokens == 0 and total_tokens == 0:
        return empty

    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "estimated": False,
    }


def _last_usage(state: HarnessState) -> Any | None:
    """取最后一条 AI 消息的 usage。

    Args:
        state: 当前状态。

    Returns:
        usage 对象；没有时返回 ``None``。
    """
    messages = state.get("messages") or []
    for message in reversed(messages):
        if getattr(message, "type", "") != "ai":
            continue
        for attr in ("usage_metadata", "response_metadata"):
            value = getattr(message, attr, None)
            if not value:
                continue
            if isinstance(value, dict) and value:
                nested = value.get("token_usage")
                return nested if isinstance(nested, dict) else value
        return None
    return None


def _as_int(value: Any) -> int:
    """把任意值转成非负整数。

    Args:
        value: 原值。

    Returns:
        整数；无法转换时返回 0。
    """
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float):
        return max(0, int(value))
    if isinstance(value, str):
        try:
            return max(0, int(value.strip()))
        except ValueError:
            return 0
    return 0


__all__ = ["USAGE_KEYS", "ObservabilityMiddleware", "UsageAccumulator"]
