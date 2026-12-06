"""检索**质量**评测：Recall@K / MRR / 命中率。

**为什么要有这个模块**：M4 交付的评测集是**协议级**的 ——
它测的是「引用编号是否越界」「有没有编造文档名」，
即「引用协议与检索结果之间的一致性」。

**但它回答不了一个问题**：「检索本身准不准」。

比如：模型引用了 `[KB-1]`，而 `[KB-1]` 确实存在 ——
**协议上完全合法**，但如果第 1 条检索结果与问题毫无关系，
答案仍然是错的。协议级评测对这种情况**完全无感**。

**这个模块测什么**：给定一个查询和一组**标注过的相关切片**，
检索返回的前 K 条里有多少是相关的（Recall@K），
以及第一条相关结果排在第几（MRR）。

**指标定义**：

| 指标 | 定义 | 回答什么问题 |
|---|---|---|
| **Recall@K** | 前 K 条里相关切片的比例 | 「相关的内容能不能被捞上来」 |
| **MRR** | 第一条相关结果的倒数排名（没捞到记 0） | 「最相关的那个排得够靠前吗」 |
| **命中率** | 至少有一条相关结果的查询比例 | 「这次检索有没有方向」 |

**为什么不用「精确率」**：问答场景下，**捞回相关**比「不捞无关」重要 ——
多捞几条让模型自己筛，代价只是 token；漏捞一条则是答错。

**为什么标注集是「文档级」而不是「切片级」**：切片是**索引策略的产物** ——
改一次切片策略，所有切片 id 全变，标注集就废了。
按文档标注则只随文档变化而失效。切片级的精确率
用「文档级相关即算命中」来近似。

**这个模块不联网、不调模型**：它只测检索。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# 标注集路径
DATASET_PATH = Path(__file__).parent / "retrieval_dataset.json"

# 默认的 K 值
DEFAULT_KS: tuple[int, ...] = (1, 3, 5, 10)


@dataclass
class RetrievalCase:
    """一条检索标注。

    Attributes:
        id: 用例标识。
        query: 查询串。
        space_ids: 限定的文档库 id；空表示不限制。
        relevant_document_ids: **相关文档 id** —— 检索命中其中任一即算相关。
        note: 备注（说明这条用例在测什么）。
    """

    id: str
    query: str
    space_ids: list[int] = field(default_factory=list)
    relevant_document_ids: list[int] = field(default_factory=list)
    note: str = ""


@dataclass
class RetrievalCaseResult:
    """一条用例的评测结果。

    Attributes:
        case_id: 用例标识。
        ranked_document_ids: 检索返回的文档 id（按排名）。
        first_relevant_rank: 第一条相关结果的排名（从 1 开始）；没有则 0。
        recall: 各 K 值的 Recall（**全部相关文档都被捞上来**的比例）。
        any_recall: 各 K 值的「命中任一相关文档」比例。
        hit: 是否至少命中一条相关结果。
    """

    case_id: str
    ranked_document_ids: list[int] = field(default_factory=list)
    first_relevant_rank: int = 0
    recall: dict[int, float] = field(default_factory=dict)
    any_recall: dict[int, float] = field(default_factory=dict)
    hit: bool = False


@dataclass
class RetrievalSummary:
    """检索质量汇总。

    Attributes:
        total: 用例总数。
        hit_count: 至少命中一条的用例数。
        recall: 各 K 值的平均 Recall（全部相关文档）。
        any_recall: 各 K 值的平均「命中任一」比例。
        mrr: 平均倒数排名。
        details: 逐条结果。
    """

    total: int = 0
    hit_count: int = 0
    recall: dict[int, float] = field(default_factory=dict)
    any_recall: dict[int, float] = field(default_factory=dict)
    mrr: float = 0.0
    details: list[RetrievalCaseResult] = field(default_factory=list)

    @property
    def hit_rate(self) -> float:
        """命中率。"""
        return self.hit_count / self.total if self.total else 0.0

    def to_dict(self) -> dict[str, Any]:
        """转成字典。

        Returns:
            汇总字典。
        """
        return {
            "total": self.total,
            "hit_count": self.hit_count,
            "hit_rate": round(self.hit_rate, 4),
            "recall": {f"recall@{k}": round(v, 4) for k, v in sorted(self.recall.items())},
            "any_recall": {
                f"any_recall@{k}": round(v, 4)
                for k, v in sorted(self.any_recall.items())
            },
            "mrr": round(self.mrr, 4),
            "details": [
                {
                    "case_id": item.case_id,
                    "hit": item.hit,
                    "first_relevant_rank": item.first_relevant_rank,
                    "ranked_document_ids": item.ranked_document_ids,
                }
                for item in self.details
            ],
        }


def load_dataset(path: Path | None = None) -> list[RetrievalCase]:
    """载入检索标注集。

    Args:
        path: 数据集路径；为空时用默认路径。

    Returns:
        用例列表。
    """
    target = path or DATASET_PATH
    # utf-8-sig：Windows 上被编辑器保存过的 JSON 常带 BOM
    raw = json.loads(target.read_text(encoding="utf-8-sig"))
    cases: list[RetrievalCase] = []
    for item in raw.get("cases", []):
        cases.append(
            RetrievalCase(
                id=str(item.get("id", "")),
                query=str(item.get("query", "")),
                space_ids=[int(v) for v in item.get("space_ids", [])],
                relevant_document_ids=[
                    int(v) for v in item.get("relevant_document_ids", [])
                ],
                note=str(item.get("note", "")),
            )
        )
    return cases


def evaluate_case(
    case: RetrievalCase,
    ranked_document_ids: list[int],
    ks: tuple[int, ...] = DEFAULT_KS,
) -> RetrievalCaseResult:
    """评测一条用例。

    **两个 Recall 的区别**：

    | 指标 | 算法 | 回答什么问题 |
    |---|---|---|
    | ``recall`` | 前 K 条里出现的相关文档数 ÷ 相关文档总数 | 「相关文档**都**捞上来了吗」 |
    | ``any_recall`` | 前 K 条里**至少有一条**相关文档 | 「有没有捞到能用的」 |

    **为什么两个都要**：一条查询常标 2 个相关文档（都算对），
    但问答场景里模型**只需要一条**就能作答。
    只看 ``recall``，「捞到 1/2」会被算成 0.5 分 ——
    数值上像是「一半对」，实际上模型已经够用了。
    ``any_recall`` 才是「能不能用」的度量。

    **为什么按「出现过的不同文档数」算**：同一个文档可能在 Top-K 里
    出现多个切片 —— 那是**好事**（说明该文档内容多、被切得细），
    但按位置算会重复计数。

    **为什么要夹到 1.0**：相关文档数比 K 少时，
    理论上可能算出大于 1 的比例。夹一下保证指标在 [0, 1] 区间。

    Args:
        case: 用例。
        ranked_document_ids: 检索返回的文档 id（按排名）。
        ks: 要算的 K 值。

    Returns:
        评测结果。
    """
    relevant = set(case.relevant_document_ids)
    result = RetrievalCaseResult(
        case_id=case.id,
        ranked_document_ids=list(ranked_document_ids),
    )

    if not relevant:
        # 没有标注就没有答案 —— 这条用例不该出现在评测集里。
        # 但**仍然要把各 K 值填成 0** —— 否则消费方遍历 ks 时会 KeyError。
        for k in ks:
            result.recall[k] = 0.0
            result.any_recall[k] = 0.0
        return result

    # 第一条相关结果的排名
    for position, document_id in enumerate(ranked_document_ids, start=1):
        if document_id in relevant:
            result.first_relevant_rank = position
            break

    result.hit = result.first_relevant_rank > 0

    for k in ks:
        window = ranked_document_ids[:k]
        found = len({doc for doc in window if doc in relevant})
        result.recall[k] = min(1.0, found / len(relevant))
        result.any_recall[k] = 1.0 if found > 0 else 0.0

    return result


def summarize(
    results: list[RetrievalCaseResult],
    ks: tuple[int, ...] = DEFAULT_KS,
) -> RetrievalSummary:
    """汇总检索质量。

    **MRR 的算法**：每条用例取「第一条相关结果的倒数排名」
    （没命中记 0），然后求平均。

    **为什么 MRR 重要**：召回 5 条但第 1 条就命中，和
    召回 5 条但第 5 条才命中，对模型来说**质量差很多** ——
    前者模型一眼就能用，后者模型可能挑错了。

    Args:
        results: 逐条结果。
        ks: K 值集合。

    Returns:
        汇总。
    """
    summary = RetrievalSummary(total=len(results))
    summary.details = list(results)

    reciprocal_sum = 0.0
    recall_sums = {k: 0.0 for k in ks}
    any_recall_sums = {k: 0.0 for k in ks}

    for item in results:
        if item.hit:
            summary.hit_count += 1
        reciprocal_sum += (
            1.0 / item.first_relevant_rank if item.first_relevant_rank > 0 else 0.0
        )
        for k in ks:
            recall_sums[k] += item.recall.get(k, 0.0)
            any_recall_sums[k] += item.any_recall.get(k, 0.0)

    if results:
        summary.mrr = reciprocal_sum / len(results)
        summary.recall = {
            k: total / len(results) for k, total in recall_sums.items()
        }
        summary.any_recall = {
            k: total / len(results) for k, total in any_recall_sums.items()
        }

    return summary


def evaluate_search(
    cases: list[RetrievalCase],
    search: Any,
    ks: tuple[int, ...] = DEFAULT_KS,
    top_k: int = 10,
) -> RetrievalSummary:
    """对一组用例跑检索并汇总。

    **为什么 ``search`` 是参数而不是在这里构造**：评测要能在
    「假检索器」（单元测试）与「真检索器」（手动跑）之间复用。

    Args:
        cases: 用例列表。
        search: 可调用对象，签名 ``search(query, space_ids=..., top_k=...)``
            返回带 ``chunks`` 的结果对象。
        ks: K 值集合。
        top_k: 每次检索取多少条。

    Returns:
        汇总。
    """
    results: list[RetrievalCaseResult] = []
    for case in cases:
        outcome = search(
            case.query,
            space_ids=case.space_ids or None,
            top_k=top_k,
        )
        chunks = getattr(outcome, "chunks", []) or []
        document_ids = [int(getattr(chunk, "document_id", 0)) for chunk in chunks]
        results.append(evaluate_case(case, document_ids, ks))
    return summarize(results, ks)


__all__ = [
    "DATASET_PATH",
    "DEFAULT_KS",
    "RetrievalCase",
    "RetrievalCaseResult",
    "RetrievalSummary",
    "evaluate_case",
    "evaluate_search",
    "load_dataset",
    "summarize",
]
