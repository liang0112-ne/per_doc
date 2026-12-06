"""行级差异计算工具。

纯函数工具，不依赖数据库与 FastAPI，供历史版本对比使用。

算法：基于标准库 ``difflib.SequenceMatcher`` 做行级最长公共子序列匹配，
再把 ``replace`` 操作拆成「先删后增」两段，保证前端可以按行渲染。
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

# 差异类型
DIFF_EQUAL = "equal"
DIFF_DELETE = "delete"
DIFF_INSERT = "insert"


@dataclass(frozen=True)
class DiffLine:
    """一行差异。

    Attributes:
        kind: 差异类型（equal / delete / insert）。
        content: 该行的原始文本。
        old_line: 在旧文本中的行号（从 1 开始）；新增行为 None。
        new_line: 在新文本中的行号（从 1 开始）；删除行为 None。
    """

    kind: str
    content: str
    old_line: int | None = None
    new_line: int | None = None


@dataclass(frozen=True)
class DiffResult:
    """差异结果。

    Attributes:
        lines: 逐行差异列表。
        added: 新增行数。
        removed: 删除行数。
    """

    lines: list[DiffLine]
    added: int
    removed: int

    @property
    def is_identical(self) -> bool:
        """两侧内容是否完全一致。"""
        return self.added == 0 and self.removed == 0


def split_lines(text: str | None) -> list[str]:
    """把文本拆成行列表，保留空行。

    ``None`` 视为空文本，避免调用方到处判空。
    """
    if not text:
        return []
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def diff_lines(old_text: str | None, new_text: str | None) -> DiffResult:
    """计算两段文本的行级差异。

    Args:
        old_text: 旧文本（历史版本内容）。
        new_text: 新文本（当前内容）。

    Returns:
        差异结果，含逐行差异与增删统计。
    """
    old_lines = split_lines(old_text)
    new_lines = split_lines(new_text)

    matcher = SequenceMatcher(None, old_lines, new_lines)
    lines: list[DiffLine] = []
    added = 0
    removed = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                lines.append(
                    DiffLine(
                        kind=DIFF_EQUAL,
                        content=old_lines[i1 + offset],
                        old_line=i1 + offset + 1,
                        new_line=j1 + offset + 1,
                    )
                )
            continue

        if tag == "delete":
            for index in range(i1, i2):
                lines.append(
                    DiffLine(
                        kind=DIFF_DELETE,
                        content=old_lines[index],
                        old_line=index + 1,
                    )
                )
                removed += 1
            continue

        if tag == "insert":
            for index in range(j1, j2):
                lines.append(
                    DiffLine(
                        kind=DIFF_INSERT,
                        content=new_lines[index],
                        new_line=index + 1,
                    )
                )
                added += 1
            continue

        # replace：先删后增，与常见 diff 展示顺序一致
        for index in range(i1, i2):
            lines.append(
                DiffLine(
                    kind=DIFF_DELETE,
                    content=old_lines[index],
                    old_line=index + 1,
                )
            )
            removed += 1
        for index in range(j1, j2):
            lines.append(
                DiffLine(
                    kind=DIFF_INSERT,
                    content=new_lines[index],
                    new_line=index + 1,
                )
            )
            added += 1

    return DiffResult(lines=lines, added=added, removed=removed)
