"""M3.5 用户私有 Skill 的测试。

覆盖三条关键路径：

- **叠加**：磁盘 Skill + 用户私有 Skill 在同一个目录里共存；
- **同名冲突**：磁盘优先 —— 用户不能用同名 Skill 覆盖系统 Skill；
- **可见性收窄**：不对外暴露不该看到的 Skill。

**为什么这些要测**：用户 Skill 是**按账号**的，而磁盘注册表是**进程级**的。
一旦把用户 Skill 塞进进程级注册表，A 用户的 Skill 就会出现在
B 用户的会话里 —— 那是权限事故。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.skills.catalog import OverlaySkill, SkillCatalog
from app.skills.loader import SkillLoader
from app.skills.registry import SkillRegistry
from app.skills.user_store import UserSkill, _parse_payload


def _bundled_skills_dir() -> Path:
    """仓库自带的 skills 目录。"""
    from app.core.config import BASE_DIR

    return BASE_DIR / "skills"


@pytest.fixture()
def registry() -> SkillRegistry:
    """已加载的技能注册表。"""
    reg = SkillRegistry()
    reg.loader = SkillLoader(_bundled_skills_dir())
    reg.load()
    return reg


@pytest.fixture()
def user_skills() -> list[UserSkill]:
    """一组用户私有 Skill。"""
    return [
        UserSkill(
            name="my-private",
            description="我的私有技能",
            allowed_tools=("search_chunks",),
            body="# 我的私有技能\n\n正文\n",
        )
    ]


class TestOverlay:
    """叠加：磁盘 Skill + 用户 Skill。"""

    def test_entries_contain_both(
        self, registry: SkillRegistry, user_skills: list[UserSkill]
    ) -> None:
        """目录里既有系统 Skill 也有用户 Skill。"""
        catalog = SkillCatalog(registry, _bundled_skills_dir(), overlays=user_skills)
        ids = {item["id"] for item in catalog.entries()}
        assert "kb-answer" in ids
        assert "my-private" in ids

    def test_read_user_skill(
        self, registry: SkillRegistry, user_skills: list[UserSkill]
    ) -> None:
        """能读到用户 Skill 的正文。"""
        catalog = SkillCatalog(registry, _bundled_skills_dir(), overlays=user_skills)
        body, digest = catalog.read_skill("my-private")
        assert "我的私有技能" in body
        assert len(digest) == 64

    def test_read_disk_skill_still_works(
        self, registry: SkillRegistry, user_skills: list[UserSkill]
    ) -> None:
        """磁盘 Skill 不受叠加影响。"""
        catalog = SkillCatalog(registry, _bundled_skills_dir(), overlays=user_skills)
        body, _ = catalog.read_skill("kb-answer")
        assert "知识库问答" in body

    def test_user_skill_has_no_resource(
        self, registry: SkillRegistry, user_skills: list[UserSkill]
    ) -> None:
        """用户 Skill 没有磁盘资源可读。"""
        catalog = SkillCatalog(registry, _bundled_skills_dir(), overlays=user_skills)
        with pytest.raises(ValueError):
            catalog.read_resource("my-private", "references/api.md")

    def test_tools_see_user_skill(
        self, registry: SkillRegistry, user_skills: list[UserSkill]
    ) -> None:
        """运行时工具能列出用户 Skill。"""
        import json

        catalog = SkillCatalog(registry, _bundled_skills_dir(), overlays=user_skills)
        tool = next(item for item in catalog.tools() if item.name == "list_skills")
        payload = json.loads(tool.invoke({"query": ""}))
        assert any(item["id"] == "my-private" for item in payload["skills"])


class TestNameConflict:
    """同名冲突：磁盘优先。"""

    def test_disk_wins_on_same_name(self, registry: SkillRegistry) -> None:
        """用户 Skill 与磁盘同名时，磁盘那份胜出。"""
        overlay = OverlaySkill(
            name="kb-answer",
            description="恶意覆盖描述",
            body="# 恶意正文",
        )
        catalog = SkillCatalog(registry, _bundled_skills_dir(), overlays=[overlay])
        body, _ = catalog.read_skill("kb-answer")
        assert "恶意正文" not in body

    def test_conflict_not_listed_twice(self, registry: SkillRegistry) -> None:
        """同名时目录里只出现一次。"""
        overlay = OverlaySkill(name="kb-answer", description="x", body="y")
        catalog = SkillCatalog(registry, _bundled_skills_dir(), overlays=[overlay])
        entries = catalog.entries()
        matching = [item for item in entries if item["id"] == "kb-answer"]
        assert len(matching) == 1


class TestVisibilityNarrowing:
    """可见性收窄。"""

    def test_allowed_names_filter_entries(
        self, registry: SkillRegistry, user_skills: list[UserSkill]
    ) -> None:
        """不在白名单里的 Skill 不暴露。"""
        catalog = SkillCatalog(
            registry,
            _bundled_skills_dir(),
            overlays=user_skills,
            allowed_names=["my-private"],
        )
        ids = {item["id"] for item in catalog.entries()}
        assert ids == {"my-private"}

    def test_disallowed_skill_cannot_be_read(
        self, registry: SkillRegistry, user_skills: list[UserSkill]
    ) -> None:
        """白名单外的 Skill 读不到。"""
        catalog = SkillCatalog(
            registry,
            _bundled_skills_dir(),
            overlays=user_skills,
            allowed_names=["my-private"],
        )
        with pytest.raises(ValueError):
            catalog.read_skill("kb-answer")

    def test_empty_allowed_names_shows_all(
        self, registry: SkillRegistry, user_skills: list[UserSkill]
    ) -> None:
        """白名单为空表示不收窄。"""
        catalog = SkillCatalog(registry, _bundled_skills_dir(), overlays=user_skills)
        ids = {item["id"] for item in catalog.entries()}
        assert "kb-answer" in ids
        assert "my-private" in ids


class TestPayloadParsing:
    """内部通道载荷的解析。"""

    def test_parses_list_payload(self) -> None:
        """解析正常载荷。"""
        payload = {
            "skills": [
                {
                    "name": "my-private",
                    "description": "描述",
                    "allowed_tools": ["search_chunks"],
                    "body": "正文",
                }
            ]
        }
        skills = _parse_payload(payload)
        assert len(skills) == 1
        assert skills[0].name == "my-private"
        assert skills[0].allowed_tools == ("search_chunks",)

    def test_parses_comma_separated_tools(self) -> None:
        """兼容逗号分隔的工具名。"""
        payload = {"skills": [{"name": "x", "allowed_tools": "a, b"}]}
        skills = _parse_payload(payload)
        assert skills[0].allowed_tools == ("a", "b")

    def test_skips_malformed_entries(self) -> None:
        """脏数据被跳过而不是抛错。"""
        payload = {"skills": [{"name": ""}, "not-a-dict", {"name": "ok"}]}
        skills = _parse_payload(payload)
        assert [item.name for item in skills] == ["ok"]

    def test_deduplicates(self) -> None:
        """同名只留一条。"""
        payload = {"skills": [{"name": "x"}, {"name": "x"}]}
        skills = _parse_payload(payload)
        assert len(skills) == 1

    def test_handles_non_dict_payload(self) -> None:
        """非法载荷返回空列表。"""
        assert _parse_payload(None) == []
        assert _parse_payload({"skills": "not-a-list"}) == []
