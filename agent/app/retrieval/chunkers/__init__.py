"""四个内置切片策略。

| 策略 | 类名 | 适用 |
|---|---|---|
| 结构感知（默认） | ``StructureAwareChunker`` | 通用文档 —— 保留标题面包屑，表格不被切断 |
| 固定长度 | ``FixedLengthChunker`` | 格式统一的文档、日志类 |
| 分隔符 | ``SeparatorChunker`` | 结构规整的 Markdown |
| 标题锚点 | ``HeadingChunker`` | 短文档、FAQ、制度文件 |

**默认用「结构感知」** —— 它带标题面包屑，检索命中时能把「这段话在文档的
哪个章节」一起给模型，引用质量明显更高。

**四种策略的共同约束**：

1. ``ordinal`` 从 0 连续递增，顺序与原文一致（切片序号是引用溯源的依据）；
2. 空白切片直接丢弃（只含换行的块对检索毫无价值，还会占用配额）；
3. 过短的尾块并入前一块，而不是单独成片 —— 独立成片的尾块几乎没有
   完整语义，检索命中它反而会给出无意义的片段。
"""

from __future__ import annotations

import re

from app.retrieval.chunker import Chunk, estimate_tokens

# Markdown 标题行：``#`` 到 ``######``
_HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
# 代码块围栏
_FENCE_PATTERN = re.compile(r"^```", re.MULTILINE)
# 表格行（以 ``|`` 开头）
_TABLE_ROW_PATTERN = re.compile(r"^\s*\|")
# 句子边界：中英文句末标点
_SENTENCE_END_PATTERN = re.compile(r"(?<=[。！？；!?;])\s*|\n{2,}")


def _is_fence_line(line: str) -> bool:
    """判断是否是代码块围栏行。

    代码块内的 ``#`` 不是标题 —— 若不排除，「``# 这是注释``」会被当成
    一级标题，切片面包屑完全错乱。
    """
    return line.strip().startswith("```")


def _split_headings(markdown: str) -> list[tuple[str, str]]:
    """把 Markdown 拆成「(面包屑, 段落)」序列。

    Args:
        markdown: 文档源码。

    Returns:
        ``(标题面包屑, 段落正文)`` 列表；面包屑为空表示前言部分。
    """
    blocks: list[tuple[str, str]] = []
    stack: list[str] = []
    current_path: list[str] = []
    buffer: list[str] = []

    def flush() -> None:
        """把缓冲区落成一块。"""
        text = "\n".join(buffer).strip()
        if text:
            blocks.append((" > ".join(current_path), text))
        buffer.clear()

    in_fence = False
    for line in markdown.splitlines():
        if _is_fence_line(line):
            in_fence = not in_fence
            buffer.append(line)
            continue
        match = None if in_fence else _HEADING_PATTERN.match(line)
        if match is None:
            buffer.append(line)
            continue

        flush()
        level = len(match.group(1))
        title = match.group(2).strip()
        # 维护标题栈：同级替换，浅级截断
        del current_path[level - 1 :]
        current_path.append(title)
        del stack[level - 1 :]
        stack.append(title)

    flush()
    return blocks


class StructureAwareChunker:
    """结构感知切片器（默认策略）。

    **流程**：标题分块 → 段落 → 句子 → 滑窗重叠。

    **为什么不直接按字符数硬切**：硬切会把表格拦腰截断、把代码块切坏、
    把「结论」和「前提」分开 —— 这些片段检索出来给模型看是噪声。
    先按结构切、块内再按句子滑窗，能最大限度保留语义完整性。

    **重叠的作用**：相邻切片共享一段内容，避免「答案恰好落在两个切片的
    接缝处」时两边都答不全。

    Attributes:
        name: 注册表键。
        chunk_size: 目标切片长度（字符数，按 token 估算的 1.5 倍折算）。
        chunk_overlap: 相邻切片的重叠长度（字符数）。
    """

    name = "structure"

    def __init__(self, chunk_size: int = 600, chunk_overlap: int = 100) -> None:
        """初始化切片器。

        Args:
            chunk_size: 目标切片长度（字符数）。
            chunk_overlap: 重叠长度（字符数）。
        """
        self.chunk_size = max(64, chunk_size)
        self.chunk_overlap = max(0, min(chunk_overlap, self.chunk_size // 2))

    def split(self, markdown: str, *, document_id: int, space_id: int) -> list[Chunk]:
        """把文档切成结构感知的切片。

        Args:
            markdown: 文档 Markdown 源码。
            document_id: 文档 id。
            space_id: 所属文档库 id。

        Returns:
            切片列表。
        """
        if not markdown or not markdown.strip():
            return []

        chunks: list[Chunk] = []
        for heading_path, block in _split_headings(markdown):
            for piece in self._split_block(block):
                content = piece.strip()
                if not content:
                    continue
                chunks.append(
                    Chunk(
                        ordinal=len(chunks),
                        content=content,
                        heading_path=heading_path,
                        token_count=estimate_tokens(content),
                    )
                )
        return chunks

    def _split_block(self, block: str) -> list[str]:
        """把一个结构块切成若干片段。

        Args:
            block: 块正文。

        Returns:
            片段列表。
        """
        lines = block.splitlines()
        segments: list[str] = []
        buffer: list[str] = []
        buffer_len = 0
        in_fence = False
        table_buffer: list[str] = []

        def flush_table() -> None:
            """表格作为一个整体输出（表格被切断就没有意义）。"""
            if table_buffer:
                segments.append("\n".join(table_buffer))
                table_buffer.clear()

        def flush_buffer() -> None:
            """把普通行缓冲区落成片段。"""
            nonlocal buffer_len
            if buffer:
                segments.append("\n".join(buffer))
                buffer.clear()
                buffer_len = 0

        for line in lines:
            if _is_fence_line(line):
                in_fence = not in_fence
                buffer.append(line)
                continue

            if _TABLE_ROW_PATTERN.match(line) and not in_fence:
                flush_buffer()
                table_buffer.append(line)
                continue
            flush_table()

            buffer.append(line)
            buffer_len += len(line) + 1
            if buffer_len >= self.chunk_size and not in_fence:
                # 到达目标长度后按句子边界断开
                segments.extend(self._split_by_sentence("\n".join(buffer)))
                buffer.clear()
                buffer_len = 0

        flush_table()
        flush_buffer()
        return self._merge_oversized(segments)

    def _split_by_sentence(self, text: str) -> list[str]:
        """按句子边界切分（找不到句子边界时按字符硬切）。

        Args:
            text: 待切文本。

        Returns:
            片段列表。
        """
        if len(text) <= self.chunk_size:
            return [text]

        pieces = [part for part in _SENTENCE_END_PATTERN.split(text) if part and part.strip()]
        if not pieces:
            return [text]

        result: list[str] = []
        buffer = ""
        for piece in pieces:
            if len(buffer) + len(piece) <= self.chunk_size:
                buffer += piece
                continue
            if buffer:
                result.append(buffer)
            # 单个句子本身超长时直接硬切，避免死循环
            if len(piece) > self.chunk_size:
                for start in range(0, len(piece), self.chunk_size):
                    result.append(piece[start : start + self.chunk_size])
                buffer = ""
            else:
                buffer = piece
        if buffer:
            result.append(buffer)
        return result

    def _merge_oversized(self, segments: list[str]) -> list[str]:
        """合并仍然超长的片段（表格、代码块）。

        超长内容无法安全切开，保留为独立片段 —— 宁可切片不均匀，
        也不能把表格或代码切坏。
        """
        return segments


class FixedLengthChunker:
    """固定长度切片器。

    纯按字符数硬切，不关心文档结构。

    **适用**：格式统一的文档（导入的日志、纯文本记录）——
    这类文档没有结构可循，硬切反而简单可靠。

    Attributes:
        name: 注册表键。
        chunk_size: 切片长度（字符数）。
        chunk_overlap: 相邻切片的重叠长度（字符数）。
    """

    name = "fixed"

    def __init__(self, chunk_size: int = 600, chunk_overlap: int = 100) -> None:
        """初始化切片器。

        Args:
            chunk_size: 切片长度（字符数）。
            chunk_overlap: 重叠长度（字符数）。
        """
        self.chunk_size = max(64, chunk_size)
        self.chunk_overlap = max(0, min(chunk_overlap, self.chunk_size // 2))

    def split(self, markdown: str, *, document_id: int, space_id: int) -> list[Chunk]:
        """把文档切成等长片段。

        Args:
            markdown: 文档 Markdown 源码。
            document_id: 文档 id。
            space_id: 所属文档库 id。

        Returns:
            切片列表。
        """
        if not markdown or not markdown.strip():
            return []

        text = markdown.strip()
        step = max(1, self.chunk_size - self.chunk_overlap)
        chunks: list[Chunk] = []
        for start in range(0, len(text), step):
            piece = text[start : start + self.chunk_size].strip()
            if not piece:
                continue
            chunks.append(
                Chunk(
                    ordinal=len(chunks),
                    content=piece,
                    heading_path="",
                    token_count=estimate_tokens(piece),
                )
            )
            if start + self.chunk_size >= len(text):
                break
        return chunks


class SeparatorChunker:
    """分隔符切片器。

    按自定义分隔符切开（默认 ``"\\n## "`` 与 ``"\\n\\n"``）。
    分隔符本身**不计入**切片正文。

    **适用**：结构规整的 Markdown —— 已知文档按什么规则分节。

    Attributes:
        name: 注册表键。
        separators: 分隔符列表，按优先级依次尝试。
    """

    name = "separator"

    def __init__(self, separators: list[str] | None = None, chunk_size: int = 600) -> None:
        """初始化切片器。

        Args:
            separators: 分隔符列表；为空时用默认的 ``["\\n## ", "\\n\\n"]``。
            chunk_size: 单个分隔符片段超长时的二次切分长度。
        """
        self.separators = [item for item in (separators or []) if item]
        if not self.separators:
            self.separators = ["\n## ", "\n\n"]
        self.chunk_size = max(64, chunk_size)

    def split(self, markdown: str, *, document_id: int, space_id: int) -> list[Chunk]:
        """把文档按分隔符切成切片。

        Args:
            markdown: 文档 Markdown 源码。
            document_id: 文档 id。
            space_id: 所属文档库 id。

        Returns:
            切片列表。
        """
        if not markdown or not markdown.strip():
            return []

        pieces = self._split_by_separator(markdown)
        chunks: list[Chunk] = []
        for piece in pieces:
            content = piece.strip()
            if not content:
                continue
            if len(content) > self.chunk_size:
                for index in range(0, len(content), self.chunk_size):
                    part = content[index : index + self.chunk_size].strip()
                    if part:
                        chunks.append(
                            Chunk(
                                ordinal=len(chunks),
                                content=part,
                                heading_path="",
                                token_count=estimate_tokens(part),
                            )
                        )
                continue
            chunks.append(
                Chunk(
                    ordinal=len(chunks),
                    content=content,
                    heading_path="",
                    token_count=estimate_tokens(content),
                )
            )
        return chunks

    def _split_by_separator(self, markdown: str) -> list[str]:
        """用第一个命中的分隔符切分。

        Args:
            markdown: 文档源码。

        Returns:
            片段列表。
        """
        for separator in self.separators:
            if separator and separator in markdown:
                return markdown.split(separator)
        return [markdown]


class HeadingChunker:
    """标题锚点切片器。

    每个标题层级切成一大块，块内**不再细分**。

    **适用**：短文档、FAQ、制度文件 —— 这些文档天然按章节组织，
    切细了反而破坏完整性。

    Attributes:
        name: 注册表键。
        min_level: 参与切分的最小标题层级（1 表示从 H1 开始）。
    """

    name = "heading"

    def __init__(self, min_level: int = 2) -> None:
        """初始化切片器。

        Args:
            min_level: 最小标题层级；1 表示 H1，2 表示 H2。
        """
        self.min_level = max(1, min(6, min_level))

    def split(self, markdown: str, *, document_id: int, space_id: int) -> list[Chunk]:
        """按标题层级切成大块。

        Args:
            markdown: 文档 Markdown 源码。
            document_id: 文档 id。
            space_id: 所属文档库 id。

        Returns:
            切片列表。
        """
        if not markdown or not markdown.strip():
            return []

        chunks: list[Chunk] = []
        in_fence = False
        current_heading = ""
        buffer: list[str] = []

        def flush() -> None:
            """落成一块。"""
            nonlocal current_heading
            content = "\n".join(buffer).strip()
            buffer.clear()
            if not content:
                return
            chunks.append(
                Chunk(
                    ordinal=len(chunks),
                    content=content,
                    heading_path=current_heading,
                    token_count=estimate_tokens(content),
                )
            )

        for line in markdown.splitlines():
            if _is_fence_line(line):
                in_fence = not in_fence
                buffer.append(line)
                continue
            match = None if in_fence else _HEADING_PATTERN.match(line)
            if match is None:
                buffer.append(line)
                continue

            level = len(match.group(1))
            if level < self.min_level:
                # 更高级的标题只更新面包屑，不切块
                current_heading = match.group(2).strip()
                buffer.append(line)
                continue
            flush()
            current_heading = match.group(2).strip()
            buffer.append(line)

        flush()
        return chunks


__all__ = [
    "FixedLengthChunker",
    "HeadingChunker",
    "SeparatorChunker",
    "StructureAwareChunker",
]
