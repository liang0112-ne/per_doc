"""可插拔后端：Store / Sandbox / Observability 的注册与获取。

**规则 B1 / B2 的落点**：三个底座各自有独立的注册表，
但入口统一在这里 —— 业务代码只 import 本模块。

**为什么不做一个泛型注册表**：Python 的泛型参数在运行时会被擦除，
一个「什么类型都行」的注册表会让 mypy 完全失去检查能力。
分成三个类型明确的注册表，代价是多写三个小文件，
换来的是**换后端时类型错误立刻暴露**。
"""

from __future__ import annotations

from app.backends.registry import BackendRegistry
from app.backends.sandbox_registry import get_sandbox, sandbox_registry
from app.backends.store_registry import get_store, reset_store, store_registry
from app.backends.trace_registry import Tracer, get_trace, reset_trace, trace_registry

__all__ = [
    "BackendRegistry",
    "Tracer",
    "get_sandbox",
    "get_store",
    "get_trace",
    "reset_store",
    "reset_trace",
    "sandbox_registry",
    "store_registry",
    "trace_registry",
]
