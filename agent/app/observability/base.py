"""可观测性契约：追踪记录的结构与后端协议。

**为什么需要它**：智能体的一轮对话可能跨越多个模型调用、若干次工具调用、
甚至若干次审批挂起与恢复。出了问题要回答「当时到底发生了什么」，
就得有一份结构化的执行记录 —— 而不是翻日志。

**为什么不直接用 LangSmith**：LangSmith 是云端服务，需要账号与出网，
而 per_doc 是自部署的个人系统（Windows 开箱即用是硬要求）。
因此这里定义**自己的最小协议**，默认实现是本地 JSONL 文件，
将来要接 Langfuse 时按同一协议实现一个后端即可（规则 B1）。

**边界声明**：本模块只做**记录**，不做**判断**。它不应该影响主流程 ——
追踪失败绝不能让对话失败，因此所有写盘操作都吞异常。
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass
class Span:
    """一条追踪记录。

    Attributes:
        name: 事件名（如 ``model_call`` / ``tool_call`` / ``approval_wait``）。
        phase: 所处阶段（``planning`` / ``executing`` / ``reviewing`` / ``result``）。
        attributes: 结构化属性（耗时、token 数等）。
        started_at: 起始时间戳（秒）。
        duration_ms: 耗时（毫秒）。
        error: 错误信息；无错误时为空串。
    """

    name: str
    phase: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)
    started_at: float = field(default_factory=time.time)
    duration_ms: int = 0
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        """转成可 JSON 序列化的字典。"""
        return asdict(self)


@runtime_checkable
class TraceBackend(Protocol):
    """追踪后端契约。

    实现方只需提供 ``record``；其余方法都是可选的派生能力。
    """

    def record(self, span: Span) -> None:
        """记录一条追踪。

        Args:
            span: 追踪记录。

        Note:
            实现**不应抛异常** —— 追踪失败不影响主流程。
        """
        ...


class NullTrace:
    """空追踪后端：什么都不记。

    **用途**：在不需要追踪时关闭开销（例如单测）。
    与「写盘失败」不同 —— 这是**主动关闭**，不会产生任何 IO。
    """

    @property
    def name(self) -> str:
        """后端名。"""
        return "null"

    def record(self, span: Span) -> None:
        """丢弃记录。

        Args:
            span: 追踪记录（被忽略）。
        """


__all__ = ["NullTrace", "Span", "TraceBackend"]
