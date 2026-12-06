"""kb_qa 评测集。

**离线**（不联网、不调模型）：``python -m evals.kb_qa.run``
**在线**（需要模型与 per_doc）：``python -m evals.kb_qa.run_live``

**离线评测测什么、不测什么**（重要，不要误读指标）：

| | 离线 | 在线 |
|---|---|---|
| 引用协议是否正确 | 是 | 是 |
| 引用编号是否越界 | 是 | 是 |
| 幻觉引用能否被检出 | 是 | 是 |
| 检索排序是否合理 | 否 | 是 |
| 回答是否切题 | 否（假模型按理想作答） | 是 |
| 幻觉文档名是否被检出 | 是（判定器层面） | 是 |

所以离线的「100% 通过」**不能**说成「问答质量 100%」——
它只说明**协议与判定链路是通的**。
"""

from evals.kb_qa.grader import (
    EvalCase,
    EvalResult,
    EvalSummary,
    evaluate_answer,
    load_dataset,
    summarize,
)

__all__ = [
    "EvalCase",
    "EvalResult",
    "EvalSummary",
    "evaluate_answer",
    "load_dataset",
    "summarize",
]
