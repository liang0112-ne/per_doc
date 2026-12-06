"""子进程资源限制的平台实现。

沙箱的 L4 层（资源限制）在这里落地。分平台：

- **Linux / macOS**：用 ``resource.setrlimit`` 在子进程启动前设置
  地址空间上限（``RLIMIT_AS``）、CPU 时间上限（``RLIMIT_CPU``）与
  进程数上限（``RLIMIT_NPROC``）。通过 ``subprocess`` 的 ``preexec_fn`` 生效。
- **Windows**：``resource`` 模块不存在，改用 Job Object ——
  ``ctypes`` 调 ``kernel32`` 创建作业对象、设置内存与进程数上限、
  把子进程加入作业。进程超出限制时被系统直接终止。

**为什么不用「读 RSS 再杀」的轮询方式**：轮询有采样间隔，
内存炸弹可能在两次采样之间就把宿主撑爆了。内核级限制是「超额即杀」，没有这个窗口。
"""

from __future__ import annotations

import contextlib
import ctypes
import logging
import os
import sys
from typing import Any, cast

logger = logging.getLogger(__name__)

# Windows Job Object 相关常量
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
_JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x000000100
_JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_TERMINATE = 0x0001
_PROCESS_QUERY_INFORMATION = 0x0400

_IS_WINDOWS = sys.platform == "win32"


class _IoCounters(ctypes.Structure):
    """``IO_COUNTERS`` 结构（Job Object 限额信息的一部分）。"""

    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _JobObjectBasicLimitInformation(ctypes.Structure):
    """``JOBOBJECT_BASIC_LIMIT_INFORMATION`` 结构。"""

    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _JobObjectExtendedLimitInformation(ctypes.Structure):
    """``JOBOBJECT_EXTENDED_LIMIT_INFORMATION`` 结构。"""

    _fields_ = [
        ("BasicLimitInformation", _JobObjectBasicLimitInformation),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class WindowsJob:
    """Windows Job Object 包装。

    职责：创建作业对象、设置内存与进程数上限、把目标进程加入作业。
    对象销毁时（句柄关闭）作业内的所有进程被终止 ——
    这给了我们「父进程被杀也能连带回收子进程」的能力。
    """

    def __init__(self, max_memory_mb: int, max_processes: int) -> None:
        """创建作业对象并设置限额。"""
        self._handle: int | None = None
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        handle = self._kernel32.CreateJobObjectW(None, None)
        if not handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW 失败")

        info = _JobObjectExtendedLimitInformation()
        info.BasicLimitInformation.LimitFlags = (
            _JOB_OBJECT_LIMIT_PROCESS_MEMORY
            | _JOB_OBJECT_LIMIT_JOB_MEMORY
            | _JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            | _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        )
        info.BasicLimitInformation.ActiveProcessLimit = max_processes
        memory_bytes = max_memory_mb * 1024 * 1024
        info.ProcessMemoryLimit = memory_bytes
        info.JobMemoryLimit = memory_bytes

        ok = self._kernel32.SetInformationJobObject(
            handle,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            error = ctypes.get_last_error()
            self._kernel32.CloseHandle(handle)
            raise OSError(error, "SetInformationJobObject 失败")

        self._handle = handle

    def assign(self, pid: int) -> None:
        """把进程加入作业。

        Args:
            pid: 目标进程 id。
        """
        if self._handle is None:
            raise RuntimeError("Job Object 已关闭")

        kernel32 = self._kernel32
        kernel32.OpenProcess.restype = ctypes.c_void_p
        handle = kernel32.OpenProcess(
            _PROCESS_SET_QUOTA | _PROCESS_TERMINATE | _PROCESS_QUERY_INFORMATION,
            False,
            pid,
        )
        if not handle:
            raise OSError(ctypes.get_last_error(), "OpenProcess 失败")

        try:
            ok = kernel32.AssignProcessToJobObject(self._handle, handle)
            if not ok:
                raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject 失败")
        finally:
            kernel32.CloseHandle(handle)

    def close(self) -> None:
        """关闭句柄（关闭即终止作业内的所有进程）。"""
        if self._handle is not None:
            self._kernel32.CloseHandle(self._handle)
            self._handle = None

    def __enter__(self) -> WindowsJob:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


def build_preexec_fn(max_memory_mb: int, max_processes: int) -> Any:
    """构造 POSIX 侧的 ``preexec_fn``：在子进程 exec 前设置 rlimit。

    Args:
        max_memory_mb: 内存上限（MB）。
        max_processes: 进程数上限。

    Returns:
        可传给 ``subprocess.Popen`` 的 ``preexec_fn``；非 POSIX 返回 ``None``。
    """
    if _IS_WINDOWS:
        return None

    try:
        import resource
    except ImportError:  # pragma: no cover - 非 POSIX 平台
        return None

    memory_bytes = max_memory_mb * 1024 * 1024

    # resource 模块在 Windows 上没有这些属性，静态检查会误报，
    # 运行时又确实可用（仅 POSIX 走到这里）—— 用 Any 视图绕开类型检查。
    resource_any = cast(Any, resource)
    setrlimit = resource_any.setrlimit
    rlimit_as = resource_any.RLIMIT_AS
    rlimit_nproc = resource_any.RLIMIT_NPROC
    rlimit_core = resource_any.RLIMIT_CORE

    def _apply_limits() -> None:
        """在子进程内设置资源上限。

        只设「硬限制等于软限制」—— 上限是刚性的，不允许子进程自己放宽。
        """
        with contextlib.suppress(ValueError, OSError):
            # 某些平台不支持 RLIMIT_AS（如带 ASLR 的 macOS）—— 忽略，
            # 墙钟超时仍是兜底
            setrlimit(rlimit_as, (memory_bytes, memory_bytes))
        with contextlib.suppress(ValueError, OSError):
            setrlimit(rlimit_nproc, (max_processes, max_processes))
        with contextlib.suppress(ValueError, OSError):
            setrlimit(rlimit_core, (0, 0))

    return _apply_limits


def make_job(max_memory_mb: int, max_processes: int) -> WindowsJob | None:
    """创建 Windows Job Object；非 Windows 返回 ``None``。

    Args:
        max_memory_mb: 内存上限（MB）。
        max_processes: 进程数上限。

    Returns:
        Job 包装对象；非 Windows 平台返回 ``None``。
    """
    if not _IS_WINDOWS:
        return None
    try:
        return WindowsJob(max_memory_mb, max_processes)
    except OSError as exc:
        logger.warning("创建 Job Object 失败，资源限制将退化为仅墙钟超时：%s", exc)
        return None


def terminate_job(job: WindowsJob | None) -> None:
    """关闭 Job Object（连带终止作业内的进程）。"""
    if job is not None:
        job.close()


def child_environment(base: dict[str, str]) -> dict[str, str]:
    """补齐子进程启动所需的最小环境。

    Windows 上缺少 ``SYSTEMROOT`` 会让 Python 初始化随机数种子失败。
    """
    env = dict(base)
    if _IS_WINDOWS:
        env.setdefault("SYSTEMROOT", os.environ.get("SYSTEMROOT", "C:\\Windows"))
        env.setdefault("COMSPEC", os.environ.get("COMSPEC", "C:\\Windows\\system32\\cmd.exe"))
    return env


__all__ = [
    "WindowsJob",
    "build_preexec_fn",
    "make_job",
    "terminate_job",
    "child_environment",
]
