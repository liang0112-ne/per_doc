"""RAG 检索质量评测。

**与 ``evals/kb_qa`` 的分工**：

| 模块 | 测什么 | 需要模型吗 |
|---|---|---|
| ``evals/kb_qa`` | **协议级** —— 引用编号是否越界、有没有编造文档名 | 需要（可假模型） |
| ``evals/rag``（本模块） | **检索级** —— 相关切片能不能被捞上来、排得够靠前吗 | **不需要** |

**为什么分开**：协议级评测回答「引用机制对不对」，
检索级评测回答「检索机制准不准」。混在一起时，
检索不准会被误判成「引用协议有问题」，或者反过来。
"""

from evals.rag.metrics import (
    DEFAULT_KS,
    RetrievalCase,
    RetrievalCaseResult,
    RetrievalSummary,
    evaluate_case,
    evaluate_search,
    load_dataset,
    summarize,
)

__all__ = [
    "DEFAULT_KS",
    "RetrievalCase",
    "RetrievalCaseResult",
    "RetrievalSummary",
    "evaluate_case",
    "evaluate_search",
    "load_dataset",
    "summarize",
]
