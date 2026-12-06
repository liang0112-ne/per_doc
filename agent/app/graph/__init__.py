"""图与状态：Harness 状态、装配、配置 DSL、会话持久化、流式翻译。

**Harness 的四个阶段**（方案 §3.3）：

```text
Planning → Executing → Reviewing → Result
              ↑___________|
                 返工（最多 1 次）
```

阶段是**纯状态字段**，不驱动不同的图分支 —— 这样「阶段 → 边」的映射
不需要维护，也更容易从 checkpoint 恢复。

**导入说明**：本模块顶层只导入**不依赖 ``app.middlewares``** 的部分
（状态、检查点、流式翻译）。``builder`` 与 ``harness_config`` 依赖中间件栈，
而中间件栈又依赖本包的配置 DSL —— 若都在顶层导入会形成循环依赖。
因此这两个用**惰性导入**（函数内导入），打破环。
"""

from __future__ import annotations

from app.graph.checkpointer import (
    CheckpointerManager,
    build_thread_id,
    get_checkpointer,
    parse_thread_id,
)
from app.graph.harness_config import (
    DEFAULT_CONFIG,
    build_rubric,
    detect_task_type,
    guard_values,
    load_harness_config,
)
from app.graph.state import HarnessState, Phase, PlanStep, build_plan
from app.graph.streaming import StreamTranslator, error_frame, sse_event


def __getattr__(name: str) -> object:
    """惰性导出 ``builder`` 里的名字。

    **为什么需要**：`app.graph.builder` 依赖 ``app.middlewares``，
    而 ``app.middlewares`` 依赖 ``app.graph.harness_config`` ——
    顶层互相导入会形成循环。惰性导出在首次访问时才真正导入。

    Args:
        name: 属性名。

    Returns:
        属性值。

    Raises:
        AttributeError: 属性不存在。
    """
    if name in {"AgentRuntime", "build_agent", "build_system_prompt", "resolve_tools"}:
        from app.graph import builder

        return getattr(builder, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "DEFAULT_CONFIG",
    "AgentRuntime",
    "CheckpointerManager",
    "HarnessState",
    "Phase",
    "PlanStep",
    "StreamTranslator",
    "build_agent",
    "build_plan",
    "build_rubric",
    "build_system_prompt",
    "build_thread_id",
    "detect_task_type",
    "error_frame",
    "get_checkpointer",
    "guard_values",
    "load_harness_config",
    "parse_thread_id",
    "resolve_tools",
    "sse_event",
]
