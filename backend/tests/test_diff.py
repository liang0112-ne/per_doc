"""行级差异计算工具单元测试。"""

from __future__ import annotations

from app.utils.diff import DIFF_DELETE, DIFF_EQUAL, DIFF_INSERT, diff_lines, split_lines


class TestSplitLines:
    """文本拆行。"""

    def test_split(self) -> None:
        assert split_lines("a\nb") == ["a", "b"]

    def test_split_none(self) -> None:
        assert split_lines(None) == []

    def test_split_empty(self) -> None:
        assert split_lines("") == []

    def test_split_normalizes_crlf(self) -> None:
        assert split_lines("a\r\nb\rc") == ["a", "b", "c"]

    def test_split_keeps_blank_lines(self) -> None:
        assert split_lines("a\n\nb") == ["a", "", "b"]


class TestDiffLines:
    """行级差异。"""

    def test_identical(self) -> None:
        result = diff_lines("a\nb", "a\nb")
        assert result.is_identical is True
        assert result.added == 0
        assert result.removed == 0
        assert all(line.kind == DIFF_EQUAL for line in result.lines)

    def test_insert(self) -> None:
        result = diff_lines("a", "a\nb")
        assert result.added == 1
        assert result.removed == 0
        inserts = [line for line in result.lines if line.kind == DIFF_INSERT]
        assert inserts[0].content == "b"
        assert inserts[0].new_line == 2
        assert inserts[0].old_line is None

    def test_delete(self) -> None:
        result = diff_lines("a\nb", "a")
        assert result.removed == 1
        deletes = [line for line in result.lines if line.kind == DIFF_DELETE]
        assert deletes[0].content == "b"
        assert deletes[0].old_line == 2
        assert deletes[0].new_line is None

    def test_replace_counts_both(self) -> None:
        result = diff_lines("a\nb", "a\nc")
        assert result.added == 1
        assert result.removed == 1

    def test_replace_order_delete_first(self) -> None:
        """替换按「先删后增」输出，与常见 diff 展示一致。"""
        result = diff_lines("a\nb", "a\nc")
        kinds = [line.kind for line in result.lines if line.kind != DIFF_EQUAL]
        assert kinds == [DIFF_DELETE, DIFF_INSERT]

    def test_empty_both_sides(self) -> None:
        result = diff_lines(None, None)
        assert result.is_identical is True
        assert result.lines == []

    def test_old_empty(self) -> None:
        result = diff_lines("", "a\nb")
        assert result.added == 2
        assert result.removed == 0

    def test_new_empty(self) -> None:
        result = diff_lines("a\nb", "")
        assert result.removed == 2
        assert result.added == 0

    def test_line_numbers_are_one_based(self) -> None:
        result = diff_lines("a\nb", "a\nb")
        assert result.lines[0].old_line == 1
        assert result.lines[1].old_line == 2
        assert result.lines[0].new_line == 1
        assert result.lines[1].new_line == 2

    def test_no_change_between_empty_and_empty(self) -> None:
        result = diff_lines("", "")
        assert result.is_identical is True
