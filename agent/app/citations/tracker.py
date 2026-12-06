"""引用追踪器：记录本轮检索到的切片。

**为什么需要它**：引用编号 ``[KB-1]`` 指的是「第 1 条检索结果」。
要还原「第 1 条」到底是哪片内容，就必须**记录检索结果的顺序** ——
而这个顺序只有**执行检索的那一刻**知道。

**为什么挂在工具执行上**：模型的回答是在检索之后产生的，
但**引用编号的语义由检索顺序决定**。如果不在检索发生的那一刻记下来，
事后无法重建（重跑一次检索可能得到不同顺序）。

**去重规则**：同一个切片被多次检索到时，**保留第一次的位置** ——
模型在第一次看到它时写下的编号，第二次看到时不会改写编号。
若把它挪到新位置，模型写的编号就与实际不符，引用全错位。

**为什么按「文档 + 序号」而不是 chunk_id 去重**：chunk_id 在索引重建后会变
（整篇替换语义），而「文档内序号」是逻辑位置，重建后不变。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class CitationTracker:
    """本轮对话的检索结果记录。

    Attributes:
        _items: 检索结果列表（按模型看到的顺序）。
        _seen: 已收录切片的去重键集合。
    """

    _items: list[dict[str, Any]] = field(default_factory=list, init=False)
    _seen: set[tuple[int, int]] = field(default_factory=set, init=False)

    def record(self, chunks: list[dict[str, Any]]) -> None:
        """记录一批检索结果。

        Args:
            chunks: 切片字典列表（按相关度排序）。
        """
        for chunk in chunks:
            if not isinstance(chunk, dict):
                continue
            chunk_id = int(chunk.get("chunk_id", 0) or 0)
            document_id = int(chunk.get("document_id", 0) or 0)
            if not chunk_id:
                continue
            key = (document_id, int(chunk.get("ordinal", 0) or 0))
            if key in self._seen:
                # 已收录过：保留第一次的位置，模型写的编号才不会错位
                continue
            self._seen.add(key)
            self._items.append(dict(chunk))

    @property
    def items(self) -> list[dict[str, Any]]:
        """按顺序返回已记录的检索结果。"""
        return list(self._items)

    def __len__(self) -> int:
        """已记录的检索结果条数。"""
        return len(self._items)

    def clear(self) -> None:
        """清空记录。"""
        self._items.clear()
        self._seen.clear()


__all__ = ["CitationTracker"]
