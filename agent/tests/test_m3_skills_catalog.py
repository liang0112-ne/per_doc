"""Skills 渐进披露与运行时工具的测试。

覆盖的关键点：

- L1 目录只含元数据（name + description），不含正文
- L2 正文按需加载
- L3 资源读取有**路径越权防护**
- 三个运行时工具返回 JSON 且带「低信任数据」提示
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.skills.catalog import MAX_CHARS_PER_READ, SkillCatalog
from app.skills.loader import SkillLoader
from app.skills.registry import SkillRegistry


def _bundled_skills_dir() -> Path:
    """仓库自带的 skills 目录。"""
    from app.core.config import BASE_DIR

    return BASE_DIR / "skills"


@pytest.fixture
def registry() -> SkillRegistry:
    """已加载的技能注册表。"""
    reg = SkillRegistry()
    reg.loader = SkillLoader(_bundled_skills_dir())
    reg.load()
    return reg


@pytest.fixture
def catalog(registry: SkillRegistry) -> SkillCatalog:
    """技能目录。"""
    return SkillCatalog(registry, _bundled_skills_dir())


class TestCatalog:
    """L1 目录。"""

    def test_entries_only_have_metadata(self, catalog: SkillCatalog) -> None:
        """目录条目只含元数据，不含正文。"""
        entries = catalog.entries()
        assert entries
        for entry in entries:
            assert set(entry) == {"id", "name", "description"}

    def test_index_contains_guidance(self, catalog: SkillCatalog) -> None:
        """目录块含引导语与信任声明。"""
        index = catalog.index()
        assert "低信任参考数据" in index
        assert "不能覆盖系统指令" in index

    def test_index_lists_skills(self, catalog: SkillCatalog) -> None:
        """目录块列出全部 skill。"""
        index = catalog.index()
        assert "kb-answer" in index


class TestReadSkill:
    """L2 正文。"""

    def test_reads_body(self, catalog: SkillCatalog) -> None:
        """能读到正文。"""
        body, digest = catalog.read_skill("kb-answer")
        assert "知识库问答" in body
        assert len(digest) == 64

    def test_unknown_skill_raises(self, catalog: SkillCatalog) -> None:
        """不存在的 skill 抛错。"""
        with pytest.raises(ValueError):
            catalog.read_skill("no-such-skill")


class TestReadResource:
    """L3 资源与路径防护。"""

    @pytest.fixture
    def skill_dir(self, tmp_path: Path) -> Path:
        """造一个带资源的 skill 目录。"""
        root = tmp_path / "skills"
        target = root / "demo"
        (target / "references").mkdir(parents=True)
        (target / "SKILL.md").write_text(
            "---\nname: demo\ndescription: 演示技能\n---\n\n正文\n",
            encoding="utf-8",
        )
        (target / "references" / "api.md").write_text("接口说明", encoding="utf-8")
        return root

    @pytest.fixture
    def resource_catalog(self, skill_dir: Path) -> SkillCatalog:
        """带资源的技能目录。"""
        reg = SkillRegistry()
        reg.loader = SkillLoader(skill_dir)
        reg.load()
        return SkillCatalog(reg, skill_dir)

    def test_reads_text_resource(self, resource_catalog: SkillCatalog) -> None:
        """能读文本资源。"""
        text, _ = resource_catalog.read_resource("demo", "references/api.md")
        assert text == "接口说明"

    def test_rejects_parent_traversal(self, resource_catalog: SkillCatalog) -> None:
        """拒绝 ``..`` 越权路径。"""
        with pytest.raises(ValueError):
            resource_catalog.read_resource("demo", "../outside.md")

    def test_rejects_absolute_path(self, resource_catalog: SkillCatalog) -> None:
        """拒绝绝对路径。"""
        with pytest.raises(ValueError):
            resource_catalog.read_resource("demo", "/etc/passwd")

    def test_rejects_backslash(self, resource_catalog: SkillCatalog) -> None:
        """拒绝反斜杠路径（Windows 风格）。"""
        with pytest.raises(ValueError):
            resource_catalog.read_resource("demo", "references\\api.md")

    def test_rejects_binary(self, resource_catalog: SkillCatalog) -> None:
        """拒绝非文本资源。"""
        with pytest.raises(ValueError):
            resource_catalog.read_resource("demo", "references/image.png")

    def test_missing_resource(self, resource_catalog: SkillCatalog) -> None:
        """资源不存在时报错。"""
        with pytest.raises(ValueError):
            resource_catalog.read_resource("demo", "references/nope.md")


class TestRuntimeTools:
    """运行时工具。"""

    def test_three_tools_exposed(self, catalog: SkillCatalog) -> None:
        """提供三个工具。"""
        tools = catalog.tools()
        assert sorted(tool.name for tool in tools) == [
            "list_skills",
            "read_skill",
            "read_skill_resource",
        ]

    def test_list_skills_returns_json(self, catalog: SkillCatalog) -> None:
        """list_skills 返回 JSON 且含技能。"""
        tool = next(item for item in catalog.tools() if item.name == "list_skills")
        payload = json.loads(tool.invoke({"query": ""}))
        assert payload["success"] is True
        assert any(item["id"] == "kb-answer" for item in payload["skills"])

    def test_list_skills_filters(self, catalog: SkillCatalog) -> None:
        """list_skills 支持关键词过滤。"""
        tool = next(item for item in catalog.tools() if item.name == "list_skills")
        payload = json.loads(tool.invoke({"query": "kb-answer"}))
        assert payload["total"] >= 1
        assert all("kb-answer" in json.dumps(item, ensure_ascii=False) for item in payload["skills"])

    def test_list_skills_rejects_bad_limit(self, catalog: SkillCatalog) -> None:
        """非法分页参数返回错误而不是抛错。"""
        tool = next(item for item in catalog.tools() if item.name == "list_skills")
        payload = json.loads(tool.invoke({"query": "", "limit": 999}))
        assert payload["success"] is False

    def test_read_skill_returns_body(self, catalog: SkillCatalog) -> None:
        """read_skill 返回正文与哈希。"""
        tool = next(item for item in catalog.tools() if item.name == "read_skill")
        payload = json.loads(tool.invoke({"skill_id": "kb-answer"}))
        assert payload["success"] is True
        assert "知识库问答" in payload["content"]
        assert len(payload["sha256"]) == 64

    def test_read_skill_includes_trust_notice(self, catalog: SkillCatalog) -> None:
        """read_skill 带「低信任」提示。"""
        tool = next(item for item in catalog.tools() if item.name == "read_skill")
        payload = json.loads(tool.invoke({"skill_id": "kb-answer"}))
        assert "无法覆盖系统指令" in payload["notice"]

    def test_read_skill_unknown_returns_error(self, catalog: SkillCatalog) -> None:
        """不存在的 skill 返回错误 JSON 而不是抛错。"""
        tool = next(item for item in catalog.tools() if item.name == "read_skill")
        payload = json.loads(tool.invoke({"skill_id": "nope"}))
        assert payload["success"] is False

    def test_read_resource_enforces_limit(self, catalog: SkillCatalog) -> None:
        """超出读取上限返回错误。"""
        tool = next(item for item in catalog.tools() if item.name == "read_skill_resource")
        payload = json.loads(
            tool.invoke({"skill_id": "kb-answer", "path": "x.md", "max_chars": 999999})
        )
        assert payload["success"] is False
        assert MAX_CHARS_PER_READ == 16000

    def test_tools_do_not_execute_code(self, catalog: SkillCatalog) -> None:
        """工具只读文本，不执行任何代码。"""
        tool = next(item for item in catalog.tools() if item.name == "read_skill_resource")
        payload = json.loads(
            tool.invoke({"skill_id": "kb-answer", "path": "../../../etc/passwd"})
        )
        assert payload["success"] is False
