"""引用溯源模块。

**职责**：把模型写的 ``[KB-x]`` 变成**可核对**的引用。

- ``extractor`` —— 解析与绑定（纯函数，无副作用）
- ``tracker`` —— 记录本轮检索结果，供 ``extractor`` 按序号查找

**为什么分成两个模块**：绑定是**纯函数**（给答案 + 给候选 → 得到引用），
可以脱离运行时单测；而「本轮检索到了什么」是**会话状态**，
必须由中间件在工具执行时捕获 —— 两者职责不同，混在一起就难测。
"""

from app.citations.extractor import (
    Citation,
    CitationResult,
    build_citations,
    extract_citation_indices,
)
from app.citations.tracker import CitationTracker

__all__ = [
    "Citation",
    "CitationResult",
    "CitationTracker",
    "build_citations",
    "extract_citation_indices",
]
