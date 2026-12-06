"""引用溯源：把回答里的 ``[KB-x]`` 标记绑定到**真实的切片**。

**为什么必须有这一层**：模型输出的 ``[KB-1]`` 只是一个**字符串**，
它本身不携带任何事实 —— 「KB-1 到底指哪篇文档的哪一节」只有模型知道，
而模型**可能编造**（幻觉引用、编号错位、指向没检索到过的内容）。

因此引用必须**由系统来绑定**，而不是相信模型写下的编号：

```text
模型检索 → 拿到 N 条切片（每条带一个稳定序号）
        → 模型回答时写 [KB-1] [KB-2]
        → 系统按「第 1 条检索结果」的映射还原成真实切片
        → 校验：这个编号确实存在，且确实来自检索结果
```

**编号与切片的绑定规则**：``[KB-x]`` 的 **x 是检索结果的序号**（从 1 开始），
不是切片的 ``chunk_id``。模型看到的是「第 1 条命中」「第 2 条命中」，
这是它能可靠复述的相对位置；``chunk_id`` 是数据库自增号，
模型既看不到也记不住。

**为什么不用「让模型自己写文档名」**：那会把「检索结果」与「模型记忆」混在一起，
一旦模型凭印象写了个文档名，系统无从判断它是检索来的还是想当然的。
**让模型只写序号，把「指代谁」的决定权留在系统手里** —— 这是唯一能
在事后检测幻觉引用的做法。

**摘要是从真实切片里截的，不是模型写的**：模型可能给一个不存在的切片编一段
看似合理的话。摘要是原文摘录，用户点开就能核对。

**无效引用要显式丢弃**：模型写了 ``[KB-9]`` 但只检索到 2 条 ——
这条引用是幻觉，**不能出现在前端的引用列表里**。
丢掉它比展示它好：展示会让用户以为文档里有那句话。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# 引用标记的正则：``[KB-1]`` / ``[KB12]`` / ``[1]`` / ``【1】``
#
# **为什么不只认 ``[KB-x]``**：模型有时会写成 ``[1]``。
# 宽松匹配能把这些也收进来，但**校验时一视同仁** ——
# 认得出不代表有效。
CITATION_PATTERN = re.compile(r"\[(?:KB[-_]?)?(\d{1,3})\]|【(\d{1,3})】")

# 引用编号的最大值
#
# **为什么有上限**：模型偶尔会写出 ``[KB-9999]`` 这种明显离谱的编号。
# 上限让它在解析阶段就被判为「无效编号」，而不是去查一个不存在的切片。
MAX_CITATION_INDEX = 200

# 摘要的最大长度（字符）
SNIPPET_MAX_CHARS = 300


@dataclass
class Citation:
    """一条引用。

    Attributes:
        index: 引用编号（对应回答里的 ``[KB-x]``，从 1 开始）。
        chunk_id: 切片 id。
        document_id: 文档 id。
        space_id: 文档库 id。
        document_name: 文档名。
        space_identify: 文档库短标识（前端拼跳转链接）。
        space_name: 文档库名。
        heading_path: 章节路径。
        snippet: 原文摘录。
        score: 检索相关度分。
        valid: 引用是否有效（指向真实存在的切片）。
    """

    index: int
    chunk_id: int = 0
    document_id: int = 0
    space_id: int = 0
    document_name: str = ""
    space_identify: str = ""
    space_name: str = ""
    heading_path: str = ""
    snippet: str = ""
    score: float = 0.0
    valid: bool = True

    def to_source(self) -> dict[str, Any]:
        """转成前端契约里的 ``AgentSource``。

        **字段名与前端 ``frontend/src/api/types.ts`` 的 ``AgentSource`` 对齐** ——
        跨进程契约，两端必须一致。

        Returns:
            引用字典。
        """
        return {
            "document_id": self.document_id,
            "title": self.document_name,
            "space": self.space_identify,
            "space_name": self.space_name,
            "snippet": self.snippet,
            # 下面三个是扩展字段：前端不用，但便于调试与「定位跳转」
            "citation_index": self.index,
            "chunk_id": self.chunk_id,
            "heading_path": self.heading_path,
        }


@dataclass
class CitationResult:
    """引用抽取结果。

    Attributes:
        citations: 有效引用列表（按引用编号升序）。
        invalid_indices: 模型写出但**没有对应检索结果**的编号 ——
            这些是幻觉引用，**不进前端列表**，但要记下来供评审与评测。
        used_indices: 回答里实际出现过的编号。
    """

    citations: list[Citation] = field(default_factory=list)
    invalid_indices: list[int] = field(default_factory=list)
    used_indices: list[int] = field(default_factory=list)

    @property
    def has_valid_citation(self) -> bool:
        """是否有至少一条有效引用。"""
        return bool(self.citations)

    def to_sources(self) -> list[dict[str, Any]]:
        """转成前端契约的引用列表。

        Returns:
            引用字典列表。
        """
        return [item.to_source() for item in self.citations]


def extract_citation_indices(answer: str) -> list[int]:
    """从回答文本里抽出引用编号。

    **为什么按出现顺序去重**：同一个引用可能被提及多次
    （「如 [KB-1] 所述……见 [KB-1]」），但引用列表里只应出现一次。

    Args:
        answer: 回答文本。

    Returns:
        编号列表（按首次出现顺序）。
    """
    if not answer:
        return []
    seen: set[int] = set()
    result: list[int] = []
    for match in CITATION_PATTERN.finditer(answer):
        raw = match.group(1) or match.group(2)
        if raw is None:
            continue
        try:
            index = int(raw)
        except ValueError:
            continue
        if index < 1 or index > MAX_CITATION_INDEX:
            continue
        if index in seen:
            continue
        seen.add(index)
        result.append(index)
    return result


def build_citations(
    answer: str,
    candidates: list[dict[str, Any]],
) -> CitationResult:
    """把回答里的引用编号绑定到真实切片。

    **核心规则**：``[KB-x]`` 的 **x 是「第 x 条检索结果」**，
    不是切片的 ``chunk_id``。``candidates`` 就是检索结果的顺序。

    Args:
        answer: 回答文本。
        candidates: 检索结果列表（按模型看到的顺序）；
            每项至少要有 ``chunk_id`` / ``document_id`` / ``space_id`` /
            ``heading_path`` / ``content``，可选 ``document_name`` /
            ``space_identify`` / ``space_name`` / ``score``。

    Returns:
        引用抽取结果。
    """
    result = CitationResult()
    used = extract_citation_indices(answer)
    result.used_indices = list(used)

    if not used:
        return result

    for index in used:
        # 编号从 1 开始，对应 candidates 的下标 index - 1
        position = index - 1
        if position < 0 or position >= len(candidates):
            # **幻觉引用**：模型引用了不存在的检索结果。
            # 丢弃它 —— 展示会让用户以为文档里有那句话。
            result.invalid_indices.append(index)
            continue
        source = candidates[position]
        if not isinstance(source, dict):
            result.invalid_indices.append(index)
            continue
        result.citations.append(
            Citation(
                index=index,
                chunk_id=int(source.get("chunk_id", 0) or 0),
                document_id=int(source.get("document_id", 0) or 0),
                space_id=int(source.get("space_id", 0) or 0),
                document_name=str(source.get("document_name", "") or ""),
                space_identify=str(source.get("space_identify", "") or ""),
                space_name=str(source.get("space_name", "") or ""),
                heading_path=str(source.get("heading_path", "") or ""),
                snippet=_make_snippet(str(source.get("content", "") or "")),
                score=float(source.get("score", 0.0) or 0.0),
                valid=True,
            )
        )

    result.citations.sort(key=lambda item: item.index)
    result.invalid_indices.sort()
    return result


def _make_snippet(content: str, limit: int = SNIPPET_MAX_CHARS) -> str:
    """从原文截一段摘要。

    **为什么截原文而不是让模型写摘要**：模型写的摘要是「它以为的内容」，
    用户点开原文核对时会发现对不上。原文摘录可核对，才是可信的引用。

    Args:
        content: 切片正文。
        limit: 最大长度。

    Returns:
        摘要文本。
    """
    text = (content or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


__all__ = [
    "CITATION_PATTERN",
    "MAX_CITATION_INDEX",
    "SNIPPET_MAX_CHARS",
    "Citation",
    "CitationResult",
    "build_citations",
    "extract_citation_indices",
]
