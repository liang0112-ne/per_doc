"""Skill 脚本执行测试：交沙箱执行 + 路径越权防护 + 失败处理。

这些用例真的起子进程（走真沙箱），因为「脚本有没有被沙箱拦住」
只有真跑才能验证 —— mock 掉沙箱就等于把要测的东西测没了。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.sandbox.base import SandboxStatus
from app.skills.loader import SkillLoader
from app.skills.registry import SkillRegistry
from app.skills.script_runner import SkillScriptRunner


def write_skill_with_script(
    root: Path,
    name: str,
    script_name: str,
    source: str,
    *,
    allowed_tools: str | None = None,
) -> Path:
    """建一个带脚本的 skill 目录。"""
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    tools_line = f"allowed-tools: {allowed_tools}\n" if allowed_tools else ""
    (directory / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: 说明\n{tools_line}---\n\n正文\n",
        encoding="utf-8",
    )
    scripts = directory / "scripts"
    scripts.mkdir(exist_ok=True)
    (scripts / script_name).write_text(source, encoding="utf-8")
    return directory


@pytest.fixture
def runner(tmp_path: Path) -> SkillScriptRunner:
    """基于临时 skills 目录的执行器。"""
    loader = SkillLoader(tmp_path)
    registry = SkillRegistry(loader=loader)
    registry.load()
    return SkillScriptRunner(loader=loader)


class TestScriptExecution:
    """脚本执行。"""

    def test_returns_result_value(self, tmp_path: Path, runner: SkillScriptRunner) -> None:
        """脚本的 RESULT 被正确取回。"""
        write_skill_with_script(
            tmp_path,
            "alpha",
            "run.py",
            "RESULT = {'total': 3, 'items': ['a', 'b', 'c']}",
        )
        manifest = runner._loader.scan().manifests[0]  # noqa: SLF001 - 测试取内部状态

        outcome = runner.run(manifest, "run.py")
        assert outcome.is_ok
        assert outcome.status == SandboxStatus.OK
        assert outcome.result == {"total": 3, "items": ["a", "b", "c"]}

    def test_args_reach_script(self, tmp_path: Path, runner: SkillScriptRunner) -> None:
        """入参以 INPUT 变量传入脚本。"""
        write_skill_with_script(
            tmp_path,
            "alpha",
            "run.py",
            "RESULT = INPUT['keyword']",
        )
        manifest = runner._loader.scan().manifests[0]  # noqa: SLF001

        outcome = runner.run(manifest, "run.py", args={"keyword": "超时"})
        assert outcome.is_ok
        assert outcome.result == "超时"

    def test_dangerous_script_is_rejected(self, tmp_path: Path, runner: SkillScriptRunner) -> None:
        """危险脚本被 AST 守卫拒绝（规则 A9）。"""
        write_skill_with_script(
            tmp_path,
            "alpha",
            "evil.py",
            "import os\nRESULT = os.listdir('/')",
        )
        manifest = runner._loader.scan().manifests[0]  # noqa: SLF001

        outcome = runner.run(manifest, "evil.py")
        assert outcome.status == SandboxStatus.REJECTED
        assert not outcome.is_ok

    def test_infinite_loop_is_rejected_by_ast(
        self, tmp_path: Path, runner: SkillScriptRunner
    ) -> None:
        """``while True`` 在 AST 层就被拒绝（不占子进程资源）。"""
        write_skill_with_script(
            tmp_path,
            "alpha",
            "loop.py",
            "while True:\n    pass\n",
        )
        manifest = runner._loader.scan().manifests[0]  # noqa: SLF001

        outcome = runner.run(manifest, "loop.py")
        assert outcome.status == SandboxStatus.REJECTED
        assert not outcome.is_ok

    def test_indirect_infinite_loop_is_killed_by_timeout(
        self, tmp_path: Path, runner: SkillScriptRunner
    ) -> None:
        """AST 层看不出的死循环由墙钟超时兜底。

        ``while flag:`` 里的 flag 是变量而非字面量，AST 检查抓不到，
        只能靠超时 —— 这正是「L1 语法层 + L4 资源限制」两层都要有的原因。
        """
        write_skill_with_script(
            tmp_path,
            "alpha",
            "loop.py",
            "flag = True\nwhile flag:\n    pass\n",
        )
        manifest = runner._loader.scan().manifests[0]  # noqa: SLF001

        outcome = runner.run(manifest, "loop.py", timeout=2)
        assert outcome.status == SandboxStatus.TIMEOUT
        assert not outcome.is_ok

    def test_script_error_is_reported(self, tmp_path: Path, runner: SkillScriptRunner) -> None:
        """脚本内部异常被转成错误结果而非抛出。"""
        write_skill_with_script(
            tmp_path,
            "alpha",
            "boom.py",
            "RESULT = 1 / 0",
        )
        manifest = runner._loader.scan().manifests[0]  # noqa: SLF001

        outcome = runner.run(manifest, "boom.py")
        assert outcome.status == SandboxStatus.ERROR
        assert not outcome.is_ok


class TestScriptPathSafety:
    """路径越权防护。"""

    def test_traversal_script_not_found(self, tmp_path: Path, runner: SkillScriptRunner) -> None:
        """路径穿越被拒绝，不会执行目录外的文件。"""
        write_skill_with_script(tmp_path, "alpha", "run.py", "RESULT = 1")
        manifest = runner._loader.scan().manifests[0]  # noqa: SLF001

        outcome = runner.run(manifest, "../../evil.py")
        assert not outcome.is_ok
        assert outcome.status == SandboxStatus.ERROR

    def test_missing_script_reported(self, tmp_path: Path, runner: SkillScriptRunner) -> None:
        """脚本不存在时给出明确说明。"""
        write_skill_with_script(tmp_path, "alpha", "run.py", "RESULT = 1")
        manifest = runner._loader.scan().manifests[0]  # noqa: SLF001

        outcome = runner.run(manifest, "nope.py")
        assert not outcome.is_ok
        assert "不存在" in outcome.message
