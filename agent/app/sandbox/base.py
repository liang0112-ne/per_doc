"""沙箱契约与结果结构。

**安全边界声明（规则 A11）**：本模块实现的沙箱**不是对抗性安全边界**。
它能挡住「脚本跑飞、无限循环、吃满内存、误删宿主文件、发网络请求」，
但**挡不住蓄意构造的逃逸**。对真正的不可信代码必须升级到容器级隔离。

扩展点：``SandboxBackend`` 是 Protocol，M2 可加 Docker 后端，
通过注册表切换，**主流程代码零改动**。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable


class SandboxStatus(StrEnum):
    """沙箱执行结果的状态。

    区分「被策略拒绝」与「运行异常」是有意义的：
    前者是**预期内的**（脚本写了不该写的代码），
    后者是**需要排查的**（脚本本身有 bug 或环境有问题）。

    **为什么用 ``StrEnum``**：成员本身就是字符串，
    ``str(SandboxStatus.OK) == "ok"`` —— 不需要额外的 ``__str__`` 覆写。
    """

    OK = "ok"
    REJECTED = "rejected"
    TIMEOUT = "timeout"
    RESOURCE_EXCEEDED = "resource_exceeded"
    ERROR = "error"


@dataclass
class SandboxResult:
    """沙箱执行结果。

    Attributes:
        status: 执行状态。
        stdout: 标准输出（已按上限截断）。
        stderr: 标准错误。
        returncode: 子进程退出码；未启动时为 ``None``。
        result: 脚本返回的 ``RESULT`` 值（仅成功时有意义）。
        message: 面向人的说明（失败时给出原因）。
        violations: AST 守卫发现的违规（仅 ``REJECTED`` 时非空）。
        duration_ms: 执行耗时（毫秒）。
    """

    status: SandboxStatus = SandboxStatus.OK
    stdout: str = ""
    stderr: str = ""
    returncode: int | None = None
    result: Any = None
    message: str = ""
    violations: list[Any] = field(default_factory=list)
    duration_ms: int = 0

    @property
    def is_ok(self) -> bool:
        """是否执行成功。"""
        return self.status == SandboxStatus.OK


@runtime_checkable
class SandboxBackend(Protocol):
    """沙箱后端契约。

    实现方需要提供 ``execute``：执行一段脚本并返回结构化结果。
    """

    def execute(
        self,
        source: str,
        *,
        args: dict[str, Any] | None = None,
        timeout: int | None = None,
    ) -> SandboxResult:
        """在沙箱中执行脚本。

        Args:
            source: 脚本源码。
            args: 传给脚本的 JSON 入参。
            timeout: 覆盖默认墙钟超时（秒）。

        Returns:
            执行结果；失败时 ``status`` 非 OK 且 ``message`` 说明原因。
        """
        ...
