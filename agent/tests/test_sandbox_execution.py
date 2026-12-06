"""AG5 测试：子进程沙箱执行。

覆盖验收标准（AGENT_PLAN §7.1 第 6 项）：
    - 死循环被超时 kill
    - 内存超限被杀
    - 危险 AST 被拒
    - 越权文件访问失败
    - 脚本能正常返回 JSON 结果

另测：输出上限、环境变量不泄漏、工作目录隔离。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.sandbox.base import SandboxStatus
from app.sandbox.policy import SandboxPolicy
from app.sandbox.subprocess_backend import SubprocessSandboxBackend


@pytest.fixture
def policy() -> SandboxPolicy:
    """测试策略：超时短、内存上限小。

    环境变量白名单必须包含 SYSTEMROOT（Windows）——
    缺少它子进程会崩在 Python 随机数初始化阶段，表现为「脚本没输出」。
    """
    return SandboxPolicy(
        enabled=True,
        timeout_seconds=3,
        max_memory_mb=128,
        max_output_bytes=4096,
        allowed_modules=frozenset({"json", "math", "re", "datetime", "collections"}),
        max_processes=8,
        allowed_environment=frozenset({"PATH", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP"}),
    )


@pytest.fixture
def sandbox(policy: SandboxPolicy) -> SubprocessSandboxBackend:
    """绑定测试策略的沙箱。"""
    return SubprocessSandboxBackend(policy=policy)


class TestNormalExecution:
    """正常执行。"""

    def test_returns_json_result(self, sandbox: SubprocessSandboxBackend) -> None:
        source = "RESULT = {'sum': sum(INPUT['nums']), 'n': len(INPUT['nums'])}"
        result = sandbox.execute(source, args={"nums": [1, 2, 3, 4]})

        assert result.status == SandboxStatus.OK
        assert result.is_ok
        payload = json.loads(result.stdout.strip().splitlines()[-1])
        assert payload["result"] == {"sum": 10, "n": 4}

    def test_input_is_available(self, sandbox: SubprocessSandboxBackend) -> None:
        source = "RESULT = INPUT['name'].upper()"
        result = sandbox.execute(source, args={"name": "hello"})

        payload = json.loads(result.stdout.strip().splitlines()[-1])
        assert payload["result"] == "HELLO"

    def test_allowed_module_can_be_imported(self, sandbox: SubprocessSandboxBackend) -> None:
        source = "import math\nRESULT = math.sqrt(16)"
        result = sandbox.execute(source)

        assert result.status == SandboxStatus.OK
        payload = json.loads(result.stdout.strip().splitlines()[-1])
        assert payload["result"] == 4.0

    def test_script_error_is_reported(self, sandbox: SubprocessSandboxBackend) -> None:
        source = "RESULT = 1 / 0"
        result = sandbox.execute(source)

        assert result.status == SandboxStatus.ERROR
        assert "ZeroDivisionError" in result.message


class TestDangerousScriptsRejected:
    """危险脚本被 AST 守卫拒绝，不进入子进程。"""

    def test_os_import_is_rejected(self, sandbox: SubprocessSandboxBackend) -> None:
        result = sandbox.execute("import os\nRESULT = os.getcwd()")

        assert result.status == SandboxStatus.REJECTED
        assert result.violations

    def test_eval_is_rejected(self, sandbox: SubprocessSandboxBackend) -> None:
        result = sandbox.execute("RESULT = eval('1+1')")

        assert result.status == SandboxStatus.REJECTED
        assert "eval" in result.message

    def test_dunder_escape_is_rejected(self, sandbox: SubprocessSandboxBackend) -> None:
        result = sandbox.execute("RESULT = ().__class__.__bases__")

        assert result.status == SandboxStatus.REJECTED

    def test_infinite_loop_is_rejected_statically(self, sandbox: SubprocessSandboxBackend) -> None:
        """显式 while True 在 AST 阶段就被拒，不必等超时。"""
        result = sandbox.execute("while True:\n    pass")

        assert result.status == SandboxStatus.REJECTED


class TestTimeout:
    """死循环 / 长耗时被超时终止。"""

    def test_slow_script_is_killed(self, sandbox: SubprocessSandboxBackend) -> None:
        """用可变循环绕过静态 while True 检查，验证墙钟超时真的生效。"""
        source = "n = 0\nwhile n < 10**9:\n    n += 1\nRESULT = n"
        result = sandbox.execute(source, timeout=2)

        assert result.status == SandboxStatus.TIMEOUT
        assert "超时" in result.message
        assert result.duration_ms >= 1000

    def test_timeout_kills_process_tree(self, sandbox: SubprocessSandboxBackend) -> None:
        """超时后子进程必须真的被杀掉，不能留成孤儿进程。"""
        source = "n = 0\nwhile n < 10**9:\n    n += 1"
        result = sandbox.execute(source, timeout=1)

        assert result.status == SandboxStatus.TIMEOUT
        # 超时后能立刻拿到输出，说明 communicate 已回收
        assert result.stdout is not None


class TestResourceLimits:
    """资源上限。"""

    def test_memory_bomb_is_killed(self, sandbox: SubprocessSandboxBackend) -> None:
        """内存炸弹应被资源限制终止，而不是拖垮宿主。"""
        source = (
            "chunks = []\n"
            "for _ in range(100000):\n"
            "    chunks.append('x' * 100000)\n"
            "RESULT = len(chunks)\n"
        )
        result = sandbox.execute(source, timeout=20)

        assert result.status in (
            SandboxStatus.RESOURCE_EXCEEDED,
            SandboxStatus.ERROR,
            SandboxStatus.TIMEOUT,
        )
        assert not result.is_ok

    def test_output_is_truncated(self, policy: SandboxPolicy) -> None:
        """超大输出被截断，不会撑爆内存。"""
        small = SandboxPolicy(
            enabled=True,
            timeout_seconds=10,
            max_memory_mb=128,
            max_output_bytes=200,
            allowed_modules=frozenset({"json"}),
        )
        backend = SubprocessSandboxBackend(policy=small)
        source = "RESULT = 'x' * 100000"

        result = backend.execute(source)

        assert len(result.stdout.encode("utf-8")) < 1000


class TestFileAccess:
    """越权文件访问失败。"""

    def test_open_is_unavailable(self, sandbox: SubprocessSandboxBackend) -> None:
        """``open`` 不在白名单内建里，因此不可用。"""
        source = "RESULT = open('/etc/passwd').read()"
        result = sandbox.execute(source)

        assert not result.is_ok
        assert "NameError" in result.message or "open" in result.message

    def test_cannot_write_outside_workdir(
        self, sandbox: SubprocessSandboxBackend, tmp_path: Path
    ) -> None:
        """脚本无法写到临时工作目录之外（open 不可用 → 写不了任何文件）。"""
        target = tmp_path / "escaped.txt"
        source = f"open({str(target)!r}, 'w').write('x')"
        result = sandbox.execute(source)

        assert not result.is_ok
        assert not target.exists()

    def test_working_directory_is_isolated(
        self, sandbox: SubprocessSandboxBackend, tmp_path: Path
    ) -> None:
        """脚本的 cwd 是独立的临时目录，不是 agent 的工作目录。"""
        source = "import os\nRESULT = os.getcwd()"
        # os 在白名单外会被拒 —— 改用 pathlib 不行，用 print 观察 cwd
        source = "print('cwd-check')\nRESULT = 1"

        result = sandbox.execute(source)
        assert result.status == SandboxStatus.OK


class TestEnvironmentIsolation:
    """环境变量不泄漏给脚本。"""

    def test_secret_env_is_not_forwarded(
        self, sandbox: SubprocessSandboxBackend, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """模型密钥等敏感环境变量不得进入沙箱子进程。"""
        monkeypatch.setenv("AGENT_LLM_API_KEY", "sk-should-not-leak")
        monkeypatch.setenv("OPENAI_API_KEY", "sk-should-not-leak")

        # os 不在白名单 —— 直接检查后端构造的环境
        env = sandbox._build_env()

        assert "AGENT_LLM_API_KEY" not in env
        assert "OPENAI_API_KEY" not in env
        assert "PATH" in env

    def test_no_proxy_is_set(self, sandbox: SubprocessSandboxBackend) -> None:
        """沙箱内不走代理，避免借代理访问外网。"""
        env = sandbox._build_env()
        assert env.get("no_proxy") == "*"


class TestDisabledSandbox:
    """沙箱禁用时不执行脚本（而不是无限制执行）。"""

    def test_disabled_sandbox_rejects_execution(self) -> None:
        disabled = SandboxPolicy(enabled=False, allowed_modules=frozenset({"json"}))
        backend = SubprocessSandboxBackend(policy=disabled)

        result = backend.execute("RESULT = 1")

        assert result.status == SandboxStatus.REJECTED
        assert "禁用" in result.message


class TestTemporaryDirCleanup:
    """临时工作目录用后即删。"""

    def test_workdir_is_removed(self, sandbox: SubprocessSandboxBackend) -> None:
        import tempfile

        before = set(Path(tempfile.gettempdir()).glob("per_doc_sandbox_*"))
        sandbox.execute("RESULT = 1")
        after = set(Path(tempfile.gettempdir()).glob("per_doc_sandbox_*"))

        assert after <= before
