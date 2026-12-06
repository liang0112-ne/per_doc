"""Skills 加载器与注册表测试：扫描、正文加载、渐进式、allowed-tools 映射。

用 ``tmp_path`` 建真实的 skill 目录 —— 加载器的主要风险在文件系统交互
（路径越权、缺文件、非 UTF-8），用真目录才能测到。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.skills.base import SkillManifest
from app.skills.loader import SkillLoader
from app.skills.registry import SkillRegistry


def write_skill(
    root: Path,
    name: str,
    *,
    description: str = "说明",
    body: str = "正文内容",
    allowed_tools: str | None = None,
) -> Path:
    """在 ``root`` 下建一个合法 skill 目录。"""
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    tools_line = f"allowed-tools: {allowed_tools}\n" if allowed_tools else ""
    content = (
        f"---\nname: {name}\ndescription: {description}\n{tools_line}---\n\n# {name}\n\n{body}\n"
    )
    (directory / "SKILL.md").write_text(content, encoding="utf-8")
    return directory


class TestSkillLoaderScan:
    """目录扫描。"""

    def test_scan_empty_dir(self, tmp_path: Path) -> None:
        """空目录返回空报告，无错误。"""
        report = SkillLoader(tmp_path).scan()
        assert report.manifests == []
        assert report.is_clean

    def test_scan_missing_dir(self, tmp_path: Path) -> None:
        """目录不存在不报错（当作空）。"""
        report = SkillLoader(tmp_path / "nope").scan()
        assert report.manifests == []
        assert report.is_clean

    def test_scan_finds_skills(self, tmp_path: Path) -> None:
        """扫描出全部合法 skill。"""
        write_skill(tmp_path, "alpha")
        write_skill(tmp_path, "beta")
        report = SkillLoader(tmp_path).scan()
        assert [m.name for m in report.manifests] == ["alpha", "beta"]

    def test_directory_without_skill_file_is_reported(self, tmp_path: Path) -> None:
        """缺 SKILL.md 的目录被报告并跳过。"""
        (tmp_path / "empty-dir").mkdir()
        report = SkillLoader(tmp_path).scan()
        assert report.manifests == []
        assert not report.is_clean
        assert "SKILL.md" in report.issues[0].message

    def test_invalid_skill_does_not_block_others(self, tmp_path: Path) -> None:
        """一个坏 skill 不影响好 skill 的加载。"""
        write_skill(tmp_path, "good")
        bad = tmp_path / "bad"
        bad.mkdir()
        (bad / "SKILL.md").write_text("---\nname: BAD\ndescription: 缺目录名匹配\n---\n", "utf-8")

        report = SkillLoader(tmp_path).scan()
        assert [m.name for m in report.manifests] == ["good"]
        assert not report.is_clean

    def test_hidden_directories_skipped(self, tmp_path: Path) -> None:
        """下划线/点开头的目录被跳过。"""
        write_skill(tmp_path, "_private")
        write_skill(tmp_path, ".hidden")
        report = SkillLoader(tmp_path).scan()
        assert report.manifests == []

    def test_manifest_carries_allowed_tools(self, tmp_path: Path) -> None:
        """清单带上 allowed-tools。"""
        write_skill(tmp_path, "alpha", allowed_tools="a, b")
        report = SkillLoader(tmp_path).scan()
        assert report.manifests[0].allowed_tools == ("a", "b")


class TestSkillLoaderBody:
    """正文加载（第二层）。"""

    def test_load_body(self, tmp_path: Path) -> None:
        """加载到正文内容。"""
        write_skill(tmp_path, "alpha", body="独特标记内容")
        manifest = SkillLoader(tmp_path).scan().manifests[0]
        skill = SkillLoader(tmp_path).load_body(manifest)
        assert "独特标记内容" in skill.body
        assert skill.name == "alpha"

    def test_load_body_missing_file_raises(self, tmp_path: Path) -> None:
        """文件被删后加载抛 FileNotFoundError。"""
        directory = write_skill(tmp_path, "alpha")
        manifest = SkillLoader(tmp_path).scan().manifests[0]
        (directory / "SKILL.md").unlink()
        with pytest.raises(FileNotFoundError):
            SkillLoader(tmp_path).load_body(manifest)


class TestFindScript:
    """脚本定位与路径越权防护。"""

    def test_find_existing_script(self, tmp_path: Path) -> None:
        """找到 scripts/ 下的脚本。"""
        directory = write_skill(tmp_path, "alpha")
        scripts = directory / "scripts"
        scripts.mkdir()
        (scripts / "run.py").write_text("RESULT = 1", encoding="utf-8")

        manifest = SkillLoader(tmp_path).scan().manifests[0]
        found = SkillLoader(tmp_path).find_script(manifest, "run.py")
        assert found.name == "run.py"
        assert found.parent.name == "scripts"

    def test_reject_path_traversal(self, tmp_path: Path) -> None:
        """路径穿越被拒绝。"""
        write_skill(tmp_path, "alpha")
        manifest = SkillLoader(tmp_path).scan().manifests[0]
        with pytest.raises(FileNotFoundError):
            SkillLoader(tmp_path).find_script(manifest, "../../etc/passwd")

    def test_reject_absolute_path(self, tmp_path: Path) -> None:
        """绝对路径被拒绝。"""
        write_skill(tmp_path, "alpha")
        manifest = SkillLoader(tmp_path).scan().manifests[0]
        with pytest.raises(FileNotFoundError):
            SkillLoader(tmp_path).find_script(manifest, str(tmp_path / "evil.py"))

    def test_reject_subdirectory(self, tmp_path: Path) -> None:
        """子目录路径被拒绝（只接受纯文件名）。"""
        write_skill(tmp_path, "alpha")
        manifest = SkillLoader(tmp_path).scan().manifests[0]
        with pytest.raises(FileNotFoundError):
            SkillLoader(tmp_path).find_script(manifest, "sub/run.py")

    def test_reject_missing_script(self, tmp_path: Path) -> None:
        """脚本不存在被拒绝。"""
        write_skill(tmp_path, "alpha")
        manifest = SkillLoader(tmp_path).scan().manifests[0]
        with pytest.raises(FileNotFoundError):
            SkillLoader(tmp_path).find_script(manifest, "nope.py")

    def test_reject_non_python_suffix(self, tmp_path: Path) -> None:
        """非 .py 扩展名被拒绝（MVP 只支持 Python）。"""
        directory = write_skill(tmp_path, "alpha")
        scripts = directory / "scripts"
        scripts.mkdir()
        (scripts / "run.sh").write_text("echo hi", encoding="utf-8")

        manifest = SkillLoader(tmp_path).scan().manifests[0]
        with pytest.raises(FileNotFoundError):
            SkillLoader(tmp_path).find_script(manifest, "run.sh")


class TestSkillRegistry:
    """运行时注册表。"""

    def test_load_registers_manifests(self, tmp_path: Path) -> None:
        """加载后登记了全部清单。"""
        write_skill(tmp_path, "alpha")
        write_skill(tmp_path, "beta")
        registry = SkillRegistry(loader=SkillLoader(tmp_path))
        registry.load()
        assert registry.names() == ["alpha", "beta"]
        assert registry.exists("alpha")

    def test_summary_only_has_name_and_description(self, tmp_path: Path) -> None:
        """摘要只含 name 与 description（渐进式的第一层）。"""
        write_skill(tmp_path, "alpha", body="很长的正文" * 100)
        registry = SkillRegistry(loader=SkillLoader(tmp_path))
        registry.load()
        summary = registry.summary()
        assert summary == [
            {"name": "alpha", "description": "说明"},
        ]

    def test_body_not_loaded_until_requested(self, tmp_path: Path) -> None:
        """正文在命中前不加载 —— 这就是渐进式。"""
        write_skill(tmp_path, "alpha", body="独特标记")
        registry = SkillRegistry(loader=SkillLoader(tmp_path))
        registry.load()

        assert registry._bodies == {}
        assert registry.load_body("alpha") is not None
        assert "alpha" in registry._bodies

    def test_load_body_cached(self, tmp_path: Path) -> None:
        """正文只读一次（缓存命中）。"""
        write_skill(tmp_path, "alpha")
        registry = SkillRegistry(loader=SkillLoader(tmp_path))
        registry.load()

        first = registry.load_body("alpha")
        second = registry.load_body("alpha")
        assert first is second

    def test_load_body_unknown_skill_returns_none(self, tmp_path: Path) -> None:
        """加载不存在的 skill 返回 None。"""
        registry = SkillRegistry(loader=SkillLoader(tmp_path))
        registry.load()
        assert registry.load_body("nope") is None

    def test_prompt_blocks_contain_body(self, tmp_path: Path) -> None:
        """指令块包含正文。"""
        write_skill(tmp_path, "alpha", body="执行步骤一二三")
        registry = SkillRegistry(loader=SkillLoader(tmp_path))
        registry.load()

        blocks = registry.prompt_blocks(["alpha"])
        assert len(blocks) == 1
        assert "执行步骤一二三" in blocks[0]
        assert 'name="alpha"' in blocks[0]

    def test_prompt_blocks_skip_unknown(self, tmp_path: Path) -> None:
        """不存在的 skill 被跳过而非报错。"""
        registry = SkillRegistry(loader=SkillLoader(tmp_path))
        registry.load()
        assert registry.prompt_blocks(["nope"]) == []


class TestAllowedToolsMapping:
    """``allowed-tools`` → 工具白名单映射。"""

    def test_no_declaration_means_no_restriction(self, tmp_path: Path) -> None:
        """未声明 allowed-tools 时不收窄。"""
        write_skill(tmp_path, "alpha")
        registry = SkillRegistry(loader=SkillLoader(tmp_path))
        registry.load()
        assert registry.allowed_tools("alpha") is None
        assert registry.resolve_tool_names("alpha", ["a", "b"]) == ["a", "b"]

    def test_declaration_restricts_tools(self, tmp_path: Path) -> None:
        """声明后只保留白名单内的工具。"""
        write_skill(tmp_path, "alpha", allowed_tools="a")
        registry = SkillRegistry(loader=SkillLoader(tmp_path))
        registry.load()
        assert registry.resolve_tool_names("alpha", ["a", "b", "c"]) == ["a"]

    def test_unknown_declared_tool_dropped(self, tmp_path: Path) -> None:
        """声明了不存在的工具时取交集，不暴露不存在的工具名。"""
        write_skill(tmp_path, "alpha", allowed_tools="a, not-exist")
        registry = SkillRegistry(loader=SkillLoader(tmp_path))
        registry.load()
        assert registry.resolve_tool_names("alpha", ["a", "b"]) == ["a"]

    def test_no_skill_means_all_tools(self, tmp_path: Path) -> None:
        """未启用 skill 时给全部工具。"""
        registry = SkillRegistry(loader=SkillLoader(tmp_path))
        registry.load()
        assert registry.resolve_tool_names(None, ["a", "b"]) == ["a", "b"]


class TestManifestSummary:
    """清单摘要。"""

    def test_summary_dict(self) -> None:
        """摘要结构正确。"""
        manifest = SkillManifest(name="a", description="b")
        assert manifest.summary() == {"name": "a", "description": "b"}
