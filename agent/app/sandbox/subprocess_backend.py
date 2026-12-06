"""沙箱执行后端：子进程隔离 + 资源限制。

四层防护（对应 AGENT_PLAN D11）：

| 层 | 手段 | 挡什么 |
|---|---|---|
| L1 语法层 | ``ast_guard`` AST 白名单 | 危险导入 / 危险内建 / 逃逸属性 / 显式死循环 |
| L2 受限内建 | 只注入白名单内建 | 危险可调用对象 |
| L3 进程隔离 | 独立子进程 + 独立临时工作目录 | 崩溃、误删宿主文件 |
| L4 资源限制 | 墙钟超时 + 内存上限 + 输出上限 + 进程数上限 | 死循环、OOM、超大输出 |

**安全边界（规则 A11）**：本后端**不是对抗性安全边界**，
挡得住「脚本跑飞」，挡不住「蓄意逃逸」。对真正的不可信代码需容器级隔离。

跨平台实现差异：
    - Linux / macOS：用 ``resource.setrlimit`` 限制地址空间、CPU 与进程数
    - Windows：用 Job Object（``ctypes`` 调 ``kernel32``）限制内存与子进程数

无第三方依赖，全部用标准库。
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, cast

from app.sandbox.ast_guard import check_source
from app.sandbox.base import SandboxResult, SandboxStatus
from app.sandbox.limits import (
    build_preexec_fn,
    child_environment,
    make_job,
    terminate_job,
)
from app.sandbox.policy import SandboxPolicy

logger = logging.getLogger(__name__)

# 子进程内的引导代码：读 stdin 的 JSON 入参，执行用户脚本，打印 JSON 结果。
#
# 为什么用「包装器 + 用户脚本」而不是直接 exec 用户脚本：
#   - 用户脚本的返回值需要被可靠地捕获（直接 exec 拿不到返回值）
#   - 结果输出需要与「日志」区分（stdout 混在一起会导致解析困难）
#   - 可以在同一进程内注入受限内建
#
# ★ 关键设计：``import`` 语句在运行期必须经过 ``__import__``，
#   而完全禁掉它会让「允许导入白名单模块」这个能力无法实现。
#   因此这里提供的是一个**带白名单校验的** ``__import__``：
#   即使脚本用非常规方式绕过 AST 检查，运行期仍会被这道闸拦住。
#   两层校验（L1 语法层 + 运行期内建层）互为补充。
_RUNNER_TEMPLATE = '''
import builtins
import json
import sys

_ALLOWED_BUILTINS = {
    "abs", "all", "any", "ascii", "bin", "bool", "bytearray", "bytes", "callable",
    "chr", "complex", "dict", "divmod", "enumerate", "filter", "float", "format",
    "frozenset", "hash", "hex", "int", "isinstance", "issubclass", "iter", "len",
    "list", "map", "max", "min", "next", "oct", "ord", "pow", "print", "range",
    "repr", "reversed", "round", "set", "slice", "sorted", "str", "sum", "tuple",
    "type", "zip", "True", "False", "None", "Exception", "ValueError", "TypeError",
    "KeyError", "IndexError", "ZeroDivisionError", "ArithmeticError", "AttributeError",
    "StopIteration", "RuntimeError", "NotImplementedError", "AssertionError",
    "OverflowError", "OSError", "IOError", "UnicodeDecodeError", "UnicodeEncodeError",
}

# 构造受限内建：只保留白名单里的名字
_safe_builtins = {
    name: getattr(builtins, name)
    for name in _ALLOWED_BUILTINS
    if hasattr(builtins, name)
}

# 运行期的模块导入闸门：即使绕过 AST 检查，也只能导入白名单内的模块
_allowed_modules = set()


def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    """受限的 __import__：只放行白名单模块。

    两道校验并存的理由：
        L1 AST 层挡住「明面上的」危险 import；
        运行期这道闸挡住「变形」的 import（如 getattr 拼出来的）。
        单独任何一层都不够，两层叠加才够。
    """
    root = name.split(".")[0].lower()
    if root not in _allowed_modules:
        raise ImportError("module %r is not allowed in sandbox" % name)
    return builtins.__import__(name, globals, locals, fromlist, level)


_safe_builtins["__import__"] = _guarded_import


def _run():
    """执行用户脚本并输出 JSON 结果。"""
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception as exc:
        print(json.dumps({"ok": False, "error": "invalid_input: %s" % exc}), flush=True)
        return

    global _allowed_modules
    _allowed_modules = {str(m).lower() for m in (payload.get("allowed_modules") or [])}

    args = payload.get("args") or {}
    namespace = {"__builtins__": _safe_builtins, "INPUT": args}
    try:
        source = payload.get("source") or ""
        code = compile(source, "<skill-script>", "exec")
        exec(code, namespace)
        result = namespace.get("RESULT")
        print(json.dumps({"ok": True, "result": result}, ensure_ascii=False), flush=True)
    except BaseException as exc:
        print(
            json.dumps(
                {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)},
                ensure_ascii=False,
            ),
            flush=True,
        )


_run()
'''


class SubprocessSandboxBackend:
    """子进程沙箱后端。"""

    def __init__(self, policy: SandboxPolicy | None = None) -> None:
        self._policy = policy or SandboxPolicy.from_settings()

    @property
    def policy(self) -> SandboxPolicy:
        """当前策略。"""
        return self._policy

    def execute(
        self,
        source: str,
        *,
        args: dict[str, Any] | None = None,
        timeout: int | None = None,
    ) -> SandboxResult:
        """在子进程中执行脚本。

        Args:
            source: 脚本源码。
            args: JSON 入参，脚本中以 ``INPUT`` 变量访问。
            timeout: 覆盖默认墙钟超时（秒）。

        Returns:
            执行结果。
        """
        if not self._policy.enabled:
            return SandboxResult(
                status=SandboxStatus.REJECTED,
                message="沙箱已禁用，脚本不予执行",
            )

        # L1：AST 白名单校验
        violations = check_source(source, self._policy.allowed_modules)
        if violations:
            return SandboxResult(
                status=SandboxStatus.REJECTED,
                message=f"脚本被安全策略拒绝：{violations[0].message}",
                violations=violations,
            )

        limit = timeout or self._policy.timeout_seconds
        started = time.monotonic()

        # L3：独立临时工作目录，运行后回收
        workdir = Path(tempfile.mkdtemp(prefix="per_doc_sandbox_"))
        try:
            result = self._run_subprocess(source, args or {}, limit, workdir)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

        result.duration_ms = int((time.monotonic() - started) * 1000)
        return result

    def _run_subprocess(
        self,
        source: str,
        args: dict[str, Any],
        timeout: int,
        workdir: Path,
    ) -> SandboxResult:
        """启动子进程并收集结果。"""
        payload = json.dumps(
            {
                "source": source,
                "args": args,
                "allowed_modules": sorted(self._policy.allowed_modules),
            },
            ensure_ascii=False,
        )
        env = child_environment(self._build_env())

        # L4：资源限制。POSIX 走 preexec_fn 的 rlimit；Windows 走 Job Object。
        preexec_fn = build_preexec_fn(self._policy.max_memory_mb, self._policy.max_processes)
        job = make_job(self._policy.max_memory_mb, self._policy.max_processes)

        try:
            process = subprocess.Popen(  # noqa: S603 - 命令是固定的解释器路径，无注入面
                [sys.executable, "-I", "-S", "-c", _RUNNER_TEMPLATE],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(workdir),
                env=env,
                text=True,
                encoding="utf-8",
                errors="replace",
                preexec_fn=preexec_fn,
            )
        except OSError as exc:
            terminate_job(job)
            logger.warning("启动沙箱子进程失败：%s", type(exc).__name__)
            return SandboxResult(
                status=SandboxStatus.ERROR,
                message=f"无法启动沙箱子进程：{type(exc).__name__}",
            )

        # Windows：把子进程加入 Job Object，之后它受内存与进程数限制
        if job is not None:
            try:
                job.assign(process.pid)
            except OSError as exc:
                logger.warning("进程加入 Job Object 失败：%s", exc)

        try:
            stdout, stderr = process.communicate(input=payload, timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_process_tree(process)
            stdout, stderr = process.communicate()
            return SandboxResult(
                status=SandboxStatus.TIMEOUT,
                stdout=_truncate(stdout, self._policy.max_output_bytes),
                stderr=_truncate(stderr, self._policy.max_output_bytes),
                message=f"脚本执行超时（超过 {timeout} 秒）已终止",
            )
        finally:
            # 关闭 Job Object 会终止作业内所有进程 —— 回收「脚本自己 fork 出来的后代」
            terminate_job(job)

        truncated_stdout = _truncate(stdout, self._policy.max_output_bytes)
        truncated_stderr = _truncate(stderr, self._policy.max_output_bytes)

        return self._interpret(process.returncode, truncated_stdout, truncated_stderr)

    def _interpret(
        self,
        returncode: int | None,
        stdout: str,
        stderr: str,
    ) -> SandboxResult:
        """把子进程的退出码与输出翻译成结构化结果。"""
        if stdout.strip():
            try:
                parsed = json.loads(stdout.strip().splitlines()[-1])
            except (ValueError, IndexError):
                parsed = None
            if isinstance(parsed, dict):
                if parsed.get("ok"):
                    return SandboxResult(
                        status=SandboxStatus.OK,
                        stdout=stdout,
                        stderr=stderr,
                        returncode=returncode,
                        result=parsed.get("result"),
                    )
                error = str(parsed.get("error", "脚本执行失败"))
                status = (
                    SandboxStatus.RESOURCE_EXCEEDED
                    if "MemoryError" in error
                    else SandboxStatus.ERROR
                )
                return SandboxResult(
                    status=status,
                    stdout=stdout,
                    stderr=stderr,
                    returncode=returncode,
                    message=f"脚本执行失败：{error}",
                )

        # 没有可解析的 JSON 输出：脚本可能没跑到打印，或被外部终止
        if returncode is not None and returncode < 0:
            return SandboxResult(
                status=SandboxStatus.RESOURCE_EXCEEDED,
                stdout=stdout,
                stderr=stderr,
                returncode=returncode,
                message=f"脚本被信号 {returncode} 终止（可能超出资源限制）",
            )
        return SandboxResult(
            status=SandboxStatus.ERROR,
            stdout=stdout,
            stderr=stderr,
            returncode=returncode,
            message="脚本未产生可解析的结果",
        )

    def _build_env(self) -> dict[str, str]:
        """构造子进程环境变量：白名单过滤。

        不继承完整环境 —— 否则模型密钥、代理设置等会泄漏给脚本。
        """
        env: dict[str, str] = {}
        for name in self._policy.allowed_environment:
            value = os.environ.get(name)
            if value is not None:
                env[name] = value
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        # 沙箱内不走任何代理
        env["no_proxy"] = "*"
        return env


def _truncate(text: str | None, limit: int) -> str:
    """按字节上限截断输出。"""
    if not text:
        return ""
    encoded = text.encode("utf-8")
    if len(encoded) <= limit:
        return text
    truncated = encoded[:limit].decode("utf-8", errors="ignore")
    return f"{truncated}\n[输出超过 {limit} 字节，已截断]"


def _kill_process_tree(process: subprocess.Popen[str]) -> None:
    """终止子进程及其后代进程。

    Windows 用 ``taskkill /T`` 杀进程树；POSIX 用进程组 kill。
    """
    if process.poll() is not None:
        return
    try:
        if platform.system() == "Windows":
            # 用 shutil.which 解析绝对路径，避免 S607（部分可执行路径）告警
            taskkill = shutil.which("taskkill") or "taskkill"
            subprocess.run(  # noqa: S603 - 固定命令，无注入面
                [taskkill, "/F", "/T", "/PID", str(process.pid)],
                capture_output=True,
                timeout=10,
                check=False,
            )
        else:
            import signal

            # os.killpg / os.getpgid 仅 POSIX 存在，Windows 上静态检查会误报
            os_any = cast(Any, os)
            signal_any = cast(Any, signal)
            os_any.killpg(os_any.getpgid(process.pid), signal_any.SIGKILL)
    except (OSError, subprocess.SubprocessError, AttributeError):
        # 兜底：至少杀掉主进程
        with contextlib.suppress(OSError):
            process.kill()
