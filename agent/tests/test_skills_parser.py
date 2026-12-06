"""SKILL.md 解析器测试：frontmatter 拆分 + 字段校验。

解析器是**纯函数**，因此可以穷举测试 —— 不需要真的建目录、起进程。
"""

from __future__ import annotations

import pytest

from app.skills.parser import (
    normalize_allowed_tools,
    parse_skill_markdown,
    split_frontmatter,
    validate_frontmatter,
)

VALID_SKILL = """---
name: kb-answer
description: 回答关于文档库内容的问题。当用户询问具体功能时使用。
allowed-tools: search_documents, get_document
---

# 知识库问答

正文内容。
"""


class TestSplitFrontmatter:
    """frontmatter 拆分。"""

    def test_split_valid(self) -> None:
        """正常拆分：frontmatter 与正文分开。"""
        raw, body = split_frontmatter(VALID_SKILL)
        assert "name: kb-answer" in raw
        assert body.strip().startswith("# 知识库问答")

    def test_no_frontmatter_returns_whole_as_body(self) -> None:
        """没有 frontmatter 时整篇都是正文。"""
        raw, body = split_frontmatter("# 只有正文\n\n没有 frontmatter")
        assert raw == ""
        assert body == "# 只有正文\n\n没有 frontmatter"

    def test_horizontal_rule_in_body_is_not_frontmatter(self) -> None:
        """正文里的水平线不能被误判为 frontmatter 结束。"""
        text = "---\nname: a\n---\n\n第一段\n\n---\n\n第二段\n"
        raw, body = split_frontmatter(text)
        assert "name: a" in raw
        assert "第一段" in body
        assert "第二段" in body

    def test_unterminated_frontmatter_treated_as_body(self) -> None:
        """有起始分隔符但没有结束分隔符 —— 整篇当正文。"""
        text = "---\nname: a\ndescription: b\n"
        raw, body = split_frontmatter(text)
        assert raw == ""
        assert body == text

    def test_bom_is_stripped(self) -> None:
        """带 BOM 的文件也能正确拆分。"""
        raw, body = split_frontmatter("\ufeff" + VALID_SKILL)
        assert "name: kb-answer" in raw
        assert "知识库问答" in body


class TestValidateFrontmatter:
    """字段校验。"""

    def test_valid_passes(self) -> None:
        """合法字段没有错误。"""
        errors = validate_frontmatter(
            {"name": "kb-answer", "description": "说明"},
            directory_name="kb-answer",
        )
        assert errors == []

    def test_missing_name(self) -> None:
        """缺 name 报错。"""
        errors = validate_frontmatter({"description": "说明"})
        assert any("name" in error.message for error in errors)

    def test_missing_description(self) -> None:
        """缺 description 报错。"""
        errors = validate_frontmatter({"name": "a"})
        assert any("description" in error.message for error in errors)

    @pytest.mark.parametrize("bad_name", ["KB-Answer", "kb_answer", "-kb", "kb-", "kb answer"])
    def test_invalid_name_pattern(self, bad_name: str) -> None:
        """name 必须是小写字母/数字/连字符。"""
        errors = validate_frontmatter({"name": bad_name, "description": "说明"})
        assert any("不合法" in error.message for error in errors)

    def test_name_too_long(self) -> None:
        """name 超长报错。"""
        errors = validate_frontmatter({"name": "a" * 65, "description": "说明"})
        assert any("超过上限" in error.message for error in errors)

    def test_description_too_long(self) -> None:
        """description 超长报错。"""
        errors = validate_frontmatter({"name": "a", "description": "x" * 1025})
        assert any("超过上限" in error.message for error in errors)

    def test_name_mismatch_directory(self) -> None:
        """name 与目录名不一致时报错。"""
        errors = validate_frontmatter(
            {"name": "kb-answer", "description": "说明"},
            directory_name="other-dir",
        )
        assert any("不一致" in error.message for error in errors)

    def test_allowed_tools_wrong_type(self) -> None:
        """allowed-tools 类型不对时报错。"""
        errors = validate_frontmatter(
            {"name": "a", "description": "说明", "allowed-tools": 123},
        )
        assert any("allowed-tools" in error.message for error in errors)


class TestNormalizeAllowedTools:
    """``allowed-tools`` 归一化。"""

    def test_comma_separated(self) -> None:
        """逗号分隔字符串。"""
        assert normalize_allowed_tools("a, b ,c") == ("a", "b", "c")

    def test_list_form(self) -> None:
        """YAML 列表。"""
        assert normalize_allowed_tools(["a", "b"]) == ("a", "b")

    def test_none_returns_empty(self) -> None:
        """未声明返回空元组。"""
        assert normalize_allowed_tools(None) == ()

    def test_deduplicates_and_keeps_order(self) -> None:
        """去重且保序。"""
        assert normalize_allowed_tools("b, a, b") == ("b", "a")

    def test_empty_items_dropped(self) -> None:
        """空项被丢弃。"""
        assert normalize_allowed_tools("a,,  ,b") == ("a", "b")


class TestParseSkillMarkdown:
    """整体解析。"""

    def test_valid_skill(self) -> None:
        """合法 skill 解析成功。"""
        result = parse_skill_markdown(VALID_SKILL, directory_name="kb-answer")
        assert result.is_ok
        assert result.frontmatter["name"] == "kb-answer"
        assert result.body.strip().startswith("# 知识库问答")

    def test_body_stripped_of_frontmatter(self) -> None:
        """正文不含 frontmatter。"""
        result = parse_skill_markdown(VALID_SKILL)
        assert "allowed-tools" not in result.body
        assert "---" not in result.body

    def test_invalid_yaml_reports_error(self) -> None:
        """YAML 语法错误被报告而非抛出。"""
        result = parse_skill_markdown("---\nname: [unclosed\n---\n\n正文")
        assert not result.is_ok
        assert any("YAML" in message for message in errors_of(result))

    def test_frontmatter_not_mapping(self) -> None:
        """frontmatter 不是字典时报错。"""
        result = parse_skill_markdown("---\n- a\n- b\n---\n\n正文")
        assert not result.is_ok
        assert any("映射" in message for message in errors_of(result))

    def test_missing_fields_reports_all(self) -> None:
        """多个字段缺失时全部报告。"""
        result = parse_skill_markdown("---\nfoo: bar\n---\n\n正文")
        assert len(result.errors) == 2


def errors_of(result: object) -> list[str]:
    """取出错误消息列表（测试辅助）。"""
    return [error.message for error in result.errors]  # type: ignore[attr-defined]
