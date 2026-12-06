"""可观测性：追踪记录与可插拔后端。

**为什么自带而不直接用 LangSmith**：LangSmith 需要账号与出网，
而 per_doc 是自部署的个人系统。本模块提供**最小协议** +
本地 JSONL 默认实现，将来接 Langfuse 按同一协议实现即可（规则 B1）。
"""

from __future__ import annotations

from app.observability.base import NullTrace, Span, TraceBackend
from app.observability.local_trace import LocalTrace

__all__ = ["LocalTrace", "NullTrace", "Span", "TraceBackend"]
