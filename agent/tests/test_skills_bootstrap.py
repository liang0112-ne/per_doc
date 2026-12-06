"""Skills 启动装配测试：严格模式 / 非严格模式 / 自带 skill。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.skills.bootstrap import BootstrapResult, SkillsLoadError, bootstrap_skills
from app.skills.loader import SkillLoader


def write_valid_skill(root: Path, name: str) -> None:
    """建一个合法 skill。"""
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: 说明\n---\n\n正文\n",
        encoding="utf-8",
    )


def write_invalid_skill(root: Path, name: str) -> None:
    """建一个格式非法的 skill（name 与目录名不一致）。"""
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(
        "---\nname: other-name\ndescription: 说明\n---\n\n正文\n",
        encoding="utf-8",
    )


class TestBootstrap:
    """启动装配。"""

    def test_registers_valid_skills(self, tmp_path: Path) -> None:
        """合法 skill 被登记进全局注册表。"""
        write_valid_skill(tmp_path, "alpha")
        write_valid_skill(tmp_path, "beta")

        result = bootstrap_skills(tmp_path)
        assert isinstance(result, BootstrapResult)
        assert result.skill_names == ["alpha", "beta"]

    def test_strict_mode_raises_on_invalid(self, tmp_path: Path) -> None:
        """严格模式下非法 skill 让启动失败。"""
        write_invalid_skill(tmp_path, "bad")
        with pytest.raises(SkillsLoadError) as exc:
            bootstrap_skills(tmp_path, strict=True)
        assert "bad" in str(exc.value)

    def test_non_strict_mode_skips_invalid(self, tmp_path: Path) -> None:
        """非严格模式下跳过非法 skill，但问题留在报告里。"""
        write_valid_skill(tmp_path, "good")
        write_invalid_skill(tmp_path, "bad")

        result = bootstrap_skills(tmp_path, strict=False)
        assert result.skill_names == ["good"]
        assert not result.report.is_clean

    def test_reload_replaces_previous(self, tmp_path: Path) -> None:
        """重复装配不残留上一次的 skill。"""
        write_valid_skill(tmp_path, "alpha")
        bootstrap_skills(tmp_path)

        empty = tmp_path / "empty"
        empty.mkdir()
        result = bootstrap_skills(empty)
        assert result.skill_names == []

    def test_error_message_points_to_skill(self, tmp_path: Path) -> None:
        """错误信息里含 skill 名与具体原因。"""
        write_invalid_skill(tmp_path, "bad")
        with pytest.raises(SkillsLoadError) as exc:
            bootstrap_skills(tmp_path)
        message = str(exc.value)
        assert "bad" in message
        assert "不一致" in message


class TestBundledSkill:
    """自带 skill（仓库里的 ``agent/skills/``）。

    注意：测试夹具把 ``AGENT_SKILLS_DIR`` 指向临时目录，
    因此这里直接用仓库里的真实路径，而不是配置值。
    """

    @property
    def bundled_dir(self) -> Path:
        """仓库自带的 skills 目录。"""
        from app.core.config import BASE_DIR

        return BASE_DIR / "skills"

    def test_bundled_skill_is_valid(self) -> None:
        """仓库自带的 kb-answer skill 格式合法且能被加载。"""
        loader = SkillLoader(self.bundled_dir)
        report = loader.scan()
        assert report.is_clean, f"自带 skill 存在格式问题：{report.issues}"
        assert "kb-answer" in [manifest.name for manifest in report.manifests]

    def test_bundled_skill_declares_allowed_tools(self) -> None:
        """自带 skill 声明了 allowed-tools（收窄工具能力）。"""
        loader = SkillLoader(self.bundled_dir)
        report = loader.scan()
        manifest = next(m for m in report.manifests if m.name == "kb-answer")
        assert set(manifest.allowed_tools) == {
            "search_chunks",
            "read_chunk_neighbors",
            "get_document",
            "list_spaces",
        }

    def test_bundled_skill_body_loads(self) -> None:
        """自带 skill 的正文能正常加载并渲染成指令块。"""
        loader = SkillLoader(self.bundled_dir)
        report = loader.scan()
        manifest = next(m for m in report.manifests if m.name == "kb-answer")

        skill = loader.load_body(manifest)
        assert "知识库问答" in skill.body
        assert 'name="kb-answer"' in skill.to_prompt_block()
