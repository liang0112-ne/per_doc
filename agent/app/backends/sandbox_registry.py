"""沙箱后端的注册表。

**规则 B2**：业务代码不判断「是不是 Docker 沙箱」，只向注册表要实现。

**默认后端是子进程沙箱**（``app.sandbox.subprocess_backend``）——
它零外部依赖，Windows 开箱即用。Docker 后端是**插槽**：
将来实现时只需在这里追加一行注册。

**为什么沙箱策略与后端分开**：策略（超时、内存上限、模块白名单）是**业务配置**，
从数据库的 ``sandbox`` 分组读取；后端是**实现**。两者混在一起会让
「换后端」变成「改策略」，而这两件事的变更频率完全不同。
"""

from __future__ import annotations

from app.backends.registry import BackendRegistry
from app.sandbox.base import SandboxBackend
from app.sandbox.subprocess_backend import SubprocessSandboxBackend

# 沙箱后端注册表
sandbox_registry: BackendRegistry[SandboxBackend] = BackendRegistry(
    name="sandbox", default="subprocess"
)


def _build_subprocess() -> SandboxBackend:
    """构造默认的子进程沙箱后端。"""
    return SubprocessSandboxBackend()


sandbox_registry.register("subprocess", _build_subprocess)


def get_sandbox(name: str | None = None) -> SandboxBackend:
    """按名取沙箱后端。

    Args:
        name: 后端名；为空时用默认后端。

    Returns:
        沙箱后端实例。

    Raises:
        ValueError: 后端未注册。
    """
    return sandbox_registry.create(name)


__all__ = ["get_sandbox", "sandbox_registry"]
