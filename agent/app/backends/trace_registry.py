"""可观测性后端的注册表。

**规则 B2**：业务代码不判断「是不是 Langfuse」。

**默认后端是本地 JSONL**（``app.observability.local_trace``）——
零外部依赖，数据留在本机。Langfuse 后端是**插槽**。

**为什么追踪默认开着**：智能体的执行链路长（模型 → 工具 → 审批 → 恢复），
出问题时的排查成本极高；而 JSONL 的写入成本几乎可以忽略。
真正需要关掉时，用 ``NullTrace`` 显式替换。
"""

from __future__ import annotations

import threading

from app.backends.registry import BackendRegistry
from app.core.config import settings
from app.observability.base import Span, TraceBackend
from app.observability.local_trace import LocalTrace

# 可观测性后端注册表
trace_registry: BackendRegistry[TraceBackend] = BackendRegistry(name="trace", default="local")

# 进程级追踪后端单例
_trace: TraceBackend | None = None
_trace_lock = threading.Lock()


def _build_local() -> TraceBackend:
    """构造默认的本地 JSONL 追踪后端。"""
    return LocalTrace(settings.db_file.parent / "traces.jsonl")


def _build_null() -> TraceBackend:
    """构造空追踪后端（什么都不记）。"""
    from app.observability.base import NullTrace

    return NullTrace()


trace_registry.register("local", _build_local)
trace_registry.register("null", _build_null)


def get_trace(name: str | None = None) -> TraceBackend:
    """按名取追踪后端（默认后端是**进程级单例**）。

    Args:
        name: 后端名；为空时用默认后端。

    Returns:
        追踪后端实例。

    Raises:
        ValueError: 后端未注册。
    """
    global _trace
    if name is not None and name != trace_registry.default_name:
        return trace_registry.create(name)
    with _trace_lock:
        if _trace is None:
            _trace = trace_registry.create()
        return _trace


def reset_trace() -> None:
    """丢弃进程级追踪后端单例（测试用）。"""
    global _trace
    with _trace_lock:
        _trace = None


class Tracer:
    """追踪门面：给业务代码一个「记一笔」的入口。

    **为什么要有门面而不是直接用后端**：业务代码不该知道后端是不是单例、
    失败要不要吞异常。这些都在这里统一处理掉。
    """

    def __init__(self, backend: TraceBackend | None = None) -> None:
        """初始化追踪器。

        Args:
            backend: 追踪后端；为空时取进程级默认后端。
        """
        self._backend = backend

    @property
    def backend(self) -> TraceBackend:
        """当前后端。"""
        if self._backend is None:
            self._backend = get_trace()
        return self._backend

    def record(
        self,
        name: str,
        *,
        phase: str = "",
        **attributes: object,
    ) -> None:
        """记录一条追踪。

        Args:
            name: 事件名。
            phase: 所处阶段。
            **attributes: 结构化属性。
        """
        span = Span(name=name, phase=phase, attributes=dict(attributes))
        try:
            self.backend.record(span)
        except Exception:  # noqa: BLE001 - 追踪失败绝不影响主流程
            return

    def timed(self, name: str, *, phase: str = "") -> _TimedContext:
        """返回一个计时段上下文管理器。

        Args:
            name: 事件名。
            phase: 所处阶段。

        Returns:
            上下文管理器；``with`` 退出时自动记录耗时。
        """
        return _TimedContext(self, name, phase)


class _TimedContext:
    """计时段上下文管理器。

    **为什么用上下文管理器而不是装饰器**：装饰器会改变函数签名，
    在中间件这种「方法签名由框架约定」的场合用不了。
    """

    def __init__(self, tracer: Tracer, name: str, phase: str) -> None:
        """初始化计时器。

        Args:
            tracer: 追踪门面。
            name: 事件名。
            phase: 所处阶段。
        """
        self._tracer = tracer
        self._name = name
        self._phase = phase
        self._started = 0.0

    def __enter__(self) -> _TimedContext:
        """开始计时。"""
        import time

        self._started = time.monotonic()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        """结束计时并记录。

        Args:
            exc_type: 异常类型。
            exc: 异常实例。
            tb: 异常回溯。
        """
        import time

        duration = int((time.monotonic() - self._started) * 1000)
        error = ""
        if exc_type is not None:
            type_name = getattr(exc_type, "__name__", None) or type(exc).__name__
            error = f"{type_name}: {exc}"
        span = Span(
            name=self._name,
            phase=self._phase,
            duration_ms=duration,
            error=error,
        )
        try:
            self._tracer.backend.record(span)
        except Exception:  # noqa: BLE001 - 追踪失败绝不影响主流程
            return


__all__ = [
    "TraceBackend",
    "Tracer",
    "get_trace",
    "reset_trace",
    "trace_registry",
]
