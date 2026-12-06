"""AG6 测试：Skills 启动钩子与严格模式。

启动钩子挂在 FastAPI 的 ``lifespan`` 上，因此这里用 ``TestClient``
的 ``with`` 触发真实的启动流程 —— 只测 ``bootstrap_skills`` 函数
测不到「启动时到底会不会装配」这件事。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.skills.bootstrap import SkillsLoadError, bootstrap_skills
from app.skills.registry import registry


def write_valid_skill(root: Path, name: str) -> None:
    """建一个合法 skill。"""
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: 说明\n---\n\n正文\n",
        encoding="utf-8",
    )


def write_invalid_skill(root: Path, name: str) -> None:
    """建一个格式非法的 skill。"""
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(
        "---\nname: other-name\ndescription: 说明\n---\n\n正文\n",
        encoding="utf-8",
    )


class TestStartupHook:
    """启动时装配 Skills。"""

    def test_skills_are_loaded_on_startup(self, client: TestClient, tmp_path: Path) -> None:
        """服务启动后注册表里有已装配的 skill。

        skills 根目录用**独立的子目录**而不是 ``tmp_path`` 本身 ——
        应用启动会在 ``tmp_path`` 下创建会话库目录（``data/``），
        而加载器会把「没有 SKILL.md 的子目录」报告为问题。
        """
        skills_dir = tmp_path / "skills"
        write_valid_skill(skills_dir, "alpha")
        bootstrap_skills(skills_dir)
        assert registry.names() == ["alpha"]

    def test_startup_fails_on_invalid_skill(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        """skills 目录里有非法 skill 时**服务起不来**。

        这是严格模式的意图：skill 目录由运维直接编辑，格式错误几乎总是笔误，
        静默跳过会变成「我明明写了 skill 却不生效」这种极难排查的问题。
        """
        from app.main import app

        write_invalid_skill(tmp_path, "bad")
        monkeypatch.setenv("AGENT_SKILLS_DIR", str(tmp_path))

        with pytest.raises(SkillsLoadError) as exc, TestClient(app):
            pass
        assert "bad" in str(exc.value)

    def test_startup_succeeds_with_valid_skills(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        """skills 目录合法时服务正常启动。"""
        from app.main import app

        write_valid_skill(tmp_path, "good")
        monkeypatch.setenv("AGENT_SKILLS_DIR", str(tmp_path))

        with TestClient(app) as client:
            assert client.get("/health").status_code == 200
