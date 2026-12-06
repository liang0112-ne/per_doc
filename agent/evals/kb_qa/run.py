"""kb_qa 评测的离线运行器（不联网、不调真实模型）。

**它做什么**：把评测集里的每个用例走一遍**完整链路**：

```text
模拟文档库 → 假检索（按关键词命中）→ 假模型回答（含 [KB-x]）
           → 引用绑定 → 引用有效性判定 → 答案正确性判定
```

**为什么要有这个**：它能在 CI 里跑，能验证「协议改了会不会坏」，
而且**不花钱**。真实模型的质量评测在 ``run_live.py``（需要网络与模型）。

**关键设计：假模型按「检索结果的真实内容」作答**。
这让评测能区分两件事：

- **协议坏了**（引用编号错位、越界）→ 离线评测就会失败
- **模型能力不足**（答非所问、编造内容）→ 联网评测才会暴露

如果不把这两件事分开，出了问题根本不知道该改提示词还是该改代码。
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# 让脚本能直接 ``python -m evals.kb_qa.run`` 运行
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evals.kb_qa.grader import (  # noqa: E402
    EvalCase,
    EvalResult,
    _contains_any,
    evaluate_answer,
    load_dataset,
    summarize,
)

# 引用协议：模型写的编号形式
CITATION_TEMPLATE = "[KB-{index}]"


def _query_tokens(query: str) -> list[str]:
    """把查询串切成「检索词」。

    **为什么要切出二元组**：中文没有空格分词，
    「登录接口的超时时间是多少秒」整串去匹配是匹配不上的。
    但「超时」「登录」这样的**二字组合**在正文里是连续出现的 ——
    用二元组（bigram）做字面匹配，能有效命中，且不需要引入分词依赖。

    **为什么要去掉停用词**：问句里的「怎么」「什么」「的」不会出现在正文里，
    留着只会稀释匹配分数。

    Args:
        query: 查询串。

    Returns:
        检索词列表。
    """
    cleaned = query
    for stopword in ("怎么", "如何", "什么", "哪些", "多少", "是否", "可以", "需要", "的", "了", "吗", "呢", "？", "?"):
        cleaned = cleaned.replace(stopword, "")
    tokens: list[str] = []
    parts = [item for item in re.split(r"[\s,，。、；;：:！!]+", cleaned) if item]
    for part in parts:
        if len(part) == 1:
            tokens.append(part)
            continue
        for size in (2, 3):
            for index in range(len(part) - size + 1):
                tokens.append(part[index : index + size])
    return tokens


@dataclass
class FakeRetrieval:
    """假检索：按关键词命中 fixture 里的文档。

    **为什么要按关键词而不是「全部返回」**：真实检索是有选择性的，
    而引用编号的意义是「第几条命中」。若总是返回全部，
    就测不出「编号与顺序对应」这件事。

    Attributes:
        documents: 候选文档列表（已切片）。
    """

    documents: list[dict[str, Any]]

    def search(self, query: str) -> list[dict[str, Any]]:
        """按关键词命中，返回排序后的候选。

        Args:
            query: 查询串。

        Returns:
            候选列表；无命中时返回空列表。
        """
        tokens = _query_tokens(query)
        scored: list[tuple[int, int, dict[str, Any]]] = []
        for index, document in enumerate(self.documents):
            content = str(document.get("content", ""))
            score = sum(1 for token in tokens if token in content)
            if score > 0:
                scored.append((score, -index, document))
        # 分数降序；同分按原文顺序（与真实检索的稳定排序一致）
        scored.sort(key=lambda item: (-item[0], -item[1]))
        return [document for _, _, document in scored]


def _build_documents(case: EvalCase) -> list[dict[str, Any]]:
    """把 fixture 切成候选切片。

    **怎么切**：按标题（``#``）分段 —— 真实切片器也是结构感知的。
    每个段落是**一条候选**，因此一条文档可能产生多条候选，
    引用编号也就有了「指到具体某段」的含义。

    Args:
        case: 用例。

    Returns:
        候选列表。
    """
    documents: list[dict[str, Any]] = []
    counter = 0
    for fixture in case.fixtures:
        content = str(fixture.get("content", ""))
        sections = [item.strip() for item in content.split("\n\n") if item.strip()]
        for section in sections:
            counter += 1
            documents.append(
                {
                    "chunk_id": counter,
                    "document_id": counter,
                    "space_id": 1,
                    "ordinal": len(documents),
                    "heading_path": section.split("\n")[0].lstrip("# ").strip(),
                    "content": section,
                    "token_count": len(section),
                    "document_name": str(fixture.get("document_name", "")),
                    "space_identify": str(fixture.get("space_identify", "")),
                    "space_name": str(fixture.get("space_name", "")),
                }
            )
    return documents


def _fake_answer(case: EvalCase, candidates: list[dict[str, Any]]) -> str:
    """生成一条「理想模型」的回答。

    **它模拟的是一个守规矩的模型**：只引用真实存在的候选，
    关键词从候选内容里取，且**优先引用期望文档对应的候选**。

    **为什么要「优先引用期望文档」**：引用编号是「第几条命中」，
    而「第几条」由检索排序决定。理想模型**会挑最相关的那条**来引用 ——
    若它乱引用（比如引用第 1 条但答案在第 3 条），
    离线评测就会误判「未引用期望文档」，
    那测的是**排序**，不是**协议**。

    **为什么这样构造**：离线评测要验证的是**协议与判定**，
    不是模型水平。若假模型故意犯幻觉错误，
    离线评测就永远失败，也就失去了「当护栏用」的价值。
    幻觉检测能力由**单独的单元测试**覆盖（见 ``tests/test_m4_citations.py``）。

    Args:
        case: 用例。
        candidates: 候选列表。

    Returns:
        回答文本。
    """
    if not candidates or case.expect_no_answer:
        return "文档中未提及相关内容。"

    # 选出要引用的候选：期望文档的候选优先
    selected: list[tuple[int, dict[str, Any]]] = []
    for index, candidate in enumerate(candidates):
        name = str(candidate.get("document_name", ""))
        if name in case.expected_citations:
            selected.append((index, candidate))
    if not selected:
        selected = [(index, candidate) for index, candidate in enumerate(candidates[:2])]
    else:
        selected = selected[:2]

    parts: list[str] = []
    for index, candidate in selected:
        snippet = str(candidate.get("content", "")).replace("\n", " ").strip()
        parts.append(f"{snippet} {CITATION_TEMPLATE.format(index=index + 1)}")
    body = " ".join(parts)

    # 把期望关键词补齐（模拟模型确实说到了点子上）
    missing = [item for item in case.expected_keywords if not _contains_any(body, item)]
    if missing:
        body += " " + "、".join(item.split("|")[0] for item in missing)

    return body


def run_offline() -> list[EvalResult]:
    """跑一遍离线评测。

    Returns:
        逐条结果。
    """
    results: list[EvalResult] = []
    for case in load_dataset():
        documents = _build_documents(case)
        retrieval = FakeRetrieval(documents)
        candidates = retrieval.search(case.question)
        answer = _fake_answer(case, candidates)
        results.append(evaluate_answer(case, answer, candidates))
    return results


def main() -> int:
    """命令行入口。

    Returns:
        进程退出码（0 = 全部通过）。
    """
    results = run_offline()
    summary = summarize(results)

    print(f"用例总数：{summary.total}")
    print(f"通过：{summary.passed}")
    print(f"引用有效率：{summary.citation_valid_rate:.2%}")
    print(f"答案正确率：{summary.answer_accuracy:.2%}")
    print(f"幻觉用例：{summary.hallucination_count}")
    print()

    failed = [item for item in results if not item.passed]
    if failed:
        print("失败用例：")
        for item in failed:
            print(f"  {item.case_id}：{item.reason}")
        return 1

    print("全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
