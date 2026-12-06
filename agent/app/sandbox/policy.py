"""沙箱策略：资源上限与允许范围。

策略是**纯数据**（不可变 dataclass），由配置构造。
把它与执行逻辑分开，是为了让「策略」可以被单独检查与测试，
而不必真的跑一个进程。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.config import settings

# 允许透传给子进程的环境变量名。
#
# 注意：这些不是「可选的便利变量」，而是**子进程能启动的最低要求**。
# 缺少 SYSTEMROOT（Windows）会让 Python 初始化随机数种子失败，
# 子进程直接崩在 "failed to get random numbers"，沙箱表现为「脚本没输出」。
# 因此这组变量是**构造策略时的默认值**，不是空集。
DEFAULT_ALLOWED_ENVIRONMENT = frozenset(
    {
        "PATH",
        "SYSTEMROOT",
        "COMSPEC",
        "TEMP",
        "TMP",
        "HOME",
        "LANG",
        "PYTHONIOENCODING",
        "PYTHONUTF8",
    }
)


@dataclass(frozen=True)
class SandboxPolicy:
    """沙箱策略。

    Attributes:
        enabled: 是否启用沙箱。为 False 时脚本**不会被执行**
            （而不是「无限制执行」）—— 关掉沙箱等于关掉脚本功能。
        timeout_seconds: 墙钟超时（秒），超时后 kill 整个进程树。
        max_memory_mb: 内存上限（MB）。
        max_output_bytes: stdout 输出上限（字节），超出即截断并报错。
        allowed_modules: 允许 import 的模块名。
        max_processes: 子进程数上限。
        allowed_environment: 允许透传给子进程的环境变量名。
    """

    enabled: bool = True
    timeout_seconds: int = 30
    max_memory_mb: int = 256
    max_output_bytes: int = 1048576
    allowed_modules: frozenset[str] = field(default_factory=frozenset)
    max_processes: int = 16
    allowed_environment: frozenset[str] = DEFAULT_ALLOWED_ENVIRONMENT

    @classmethod
    def from_settings(cls) -> SandboxPolicy:
        """从配置构造策略。"""
        return cls(
            enabled=settings.sandbox_enabled,
            timeout_seconds=settings.sandbox_timeout,
            max_memory_mb=settings.sandbox_max_memory_mb,
            max_output_bytes=settings.sandbox_max_output_bytes,
            allowed_modules=frozenset(settings.sandbox_allowed_modules),
            max_processes=16,
            # 只透传 PATH 与系统根目录等基本变量；代理密钥等一律不传。
            # SYSTEMROOT / COMSPEC 在 Windows 上是必需的 ——
            # 缺少 SYSTEMROOT 会让 Python 初始化随机数种子失败，
            # 子进程直接崩在 "failed to get random numbers"。
            allowed_environment=DEFAULT_ALLOWED_ENVIRONMENT,
        )
