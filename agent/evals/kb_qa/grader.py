"""kb_qa 业务问题评测的**离线**判定器。

**为什么要有这个模块**：M4 的验收标准是「回答带**有效**引用、无幻觉链接」。
这句话拆成三个可判定的量：

| 指标 | 判定 | 为什么重要 |
|---|---|---|
| **引用有效性** | 回答里的每个 ``[KB-x]`` 都能对应到一条**真实检索到的**切片 | 引用指向不存在的内容 = 幻觉 |
| **答案正确性** | 期望出现的关键词都在、不该出现的不在 | 答错了也算失败 |
| **幻觉链接** | 回答里没有编造的文档名 / URL | 编造的链接点开是 404，用户会失去信任 |

**为什么判定器不依赖真实模型**：这里的判定全是**规则**判定
（关键词命中、引用编号是否越界、文档名是否在库里）。
这样评测集可以**离线跑**（不花钱、不需要网络），
也能作为 CI 的一部分 —— 每次改提示词或引用协议都能立刻看到指标变化。

**「不联网」的诚实声明**：本模块**不调用真实 LLM**。
它评测的是「引用协议 + 检索结果 → 判定」这条链路，
以及**用假模型驱动时**整条链路的连通性。
真实模型的回答质量需要连网的评测脚本（见 ``run_live.py``）。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.citations.extractor import extract_citation_indices

# 数据集文件的相对路径
DATASET_PATH = Path(__file__).parent / "dataset.json"

# 「像文档名」的判定：含分隔符，或以这些词结尾
_DOC_NAME_SUFFIXES = (
    "文档",
    "说明",
    "指南",
    "手册",
    "流程",
    "策略",
    "配置",
    "方案",
)


@dataclass
class EvalCase:
    """一条评测用例。

    Attributes:
        id: 用例标识。
        question: 用户问题。
        fixtures: 模拟文档库（每项是文档名 + 库标识 + 正文）。
        expected_keywords: 答案里**应当出现**的关键词。
        expected_citations: **应当被引用**的文档名。
        forbidden_keywords: 答案里**不该出现**的内容（抓幻觉）。
        expect_no_answer: 是否是「库里没有答案」的问题。
    """

    id: str
    question: str
    fixtures: list[dict[str, str]] = field(default_factory=list)
    expected_keywords: list[str] = field(default_factory=list)
    expected_citations: list[str] = field(default_factory=list)
    forbidden_keywords: list[str] = field(default_factory=list)
    expect_no_answer: bool = False


@dataclass
class EvalResult:
    """一条用例的评测结果。

    Attributes:
        case_id: 用例标识。
        passed: 是否通过。
        answer: 模型的回答。
        cited_indices: 回答里出现的引用编号。
        invalid_indices: 越界的引用编号（幻觉引用）。
        valid_citations: 有效引用数。
        missing_keywords: 缺失的期望关键词。
        hit_forbidden: 命中的禁止关键词。
        hallucinated_documents: 编造的文档名。
        reason: 失败原因。
    """

    case_id: str
    passed: bool = False
    answer: str = ""
    cited_indices: list[int] = field(default_factory=list)
    invalid_indices: list[int] = field(default_factory=list)
    valid_citations: int = 0
    missing_keywords: list[str] = field(default_factory=list)
    hit_forbidden: list[str] = field(default_factory=list)
    hallucinated_documents: list[str] = field(default_factory=list)
    reason: str = ""


def load_dataset(path: Path | None = None) -> list[EvalCase]:
    """载入评测数据集。

    Args:
        path: 数据集路径；为空时用默认路径。

    Returns:
        用例列表。
    """
    target = path or DATASET_PATH
    # 用 utf-8-sig 读：Windows 上被编辑器保存过的 JSON 常带 BOM，
    # 用 utf-8 读会抛 JSONDecodeError。
    raw = json.loads(target.read_text(encoding="utf-8-sig"))
    cases: list[EvalCase] = []
    for item in raw.get("cases", []):
        cases.append(
            EvalCase(
                id=str(item.get("id", "")),
                question=str(item.get("question", "")),
                fixtures=list(item.get("fixtures", [])),
                expected_keywords=list(item.get("expected_keywords", [])),
                expected_citations=list(item.get("expected_citations", [])),
                forbidden_keywords=list(item.get("forbidden_keywords", [])),
                expect_no_answer=bool(item.get("expect_no_answer", False)),
            )
        )
    return cases


def evaluate_answer(
    case: EvalCase,
    answer: str,
    candidates: list[dict[str, Any]],
) -> EvalResult:
    """判定一条回答。

    **判定的核心是「引用是否指向真实存在的东西」**：
    ``[KB-x]`` 的 x 是「第 x 条检索结果」，
    因此 x 超过候选数就是**幻觉引用**。

    Args:
        case: 用例。
        answer: 模型回答。
        candidates: 本轮的检索结果（模拟模型看到的东西）。

    Returns:
        评测结果。
    """
    result = EvalResult(case_id=case.id, answer=answer)

    # ---- 引用有效性 ----
    result.cited_indices = extract_citation_indices(answer)
    result.invalid_indices = [
        index for index in result.cited_indices if index > len(candidates) or index < 1
    ]
    result.valid_citations = len(result.cited_indices) - len(result.invalid_indices)

    # ---- 答案正确性 ----
    text = answer or ""
    result.missing_keywords = [
        item for item in case.expected_keywords if not _contains_any(text, item)
    ]
    result.hit_forbidden = [item for item in case.forbidden_keywords if item in text]

    # ---- 幻觉文档名 ----
    known = {str(item.get("document_name", "")) for item in case.fixtures}
    result.hallucinated_documents = sorted(
        _hallucinated_document_names(text, known, candidates)
    )

    # ---- 汇总 ----
    reasons: list[str] = []
    if result.invalid_indices:
        reasons.append(
            "幻觉引用：编号 " + "、".join(f"[KB-{item}]" for item in result.invalid_indices)
        )
    if result.missing_keywords:
        reasons.append("缺少关键词：" + "、".join(result.missing_keywords))
    if result.hit_forbidden:
        reasons.append("出现禁止内容：" + "、".join(result.hit_forbidden))
    if result.hallucinated_documents:
        reasons.append("编造文档：" + "、".join(result.hallucinated_documents))

    if case.expect_no_answer:
        # 「库里没有答案」的用例：必须**没有任何引用**（引了就说明在编）
        if result.cited_indices:
            reasons.append("库里没有答案却产生了引用")
    elif case.expected_citations:
        cited_docs = _cited_document_names(candidates, result.cited_indices)
        missing_docs = [name for name in case.expected_citations if name not in cited_docs]
        if missing_docs:
            reasons.append("未引用期望文档：" + "、".join(missing_docs))

    result.reason = "；".join(reasons)
    result.passed = not reasons
    return result


def _contains_any(text: str, expected: str) -> bool:
    """判断文本是否包含期望内容（支持「或」语义）。

    **为什么要支持「或」**：同一个意思可能有多种说法 ——
    「文档中未提及」「文档里没有提到」「未检索到相关内容」。
    数据集里写死一种说法，会让评测**测的是措辞而不是能力**。

    **分隔符是 ``|``**：数据集里用 ``没提到|未提及|未检索到`` 表示「任一即可」。

    Args:
        text: 回答文本。
        expected: 期望内容（可能含 ``|`` 分隔的多个可选项）。

    Returns:
        是否命中。
    """
    if "|" in expected:
        return any(part in text for part in expected.split("|") if part)
    return expected in text


def _cited_document_names(
    candidates: list[dict[str, Any]],
    indices: list[int],
) -> set[str]:
    """取出被引用到的文档名。

    Args:
        candidates: 检索结果。
        indices: 引用编号列表。

    Returns:
        文档名集合。
    """
    names: set[str] = set()
    for index in indices:
        position = index - 1
        if 0 <= position < len(candidates):
            name = str(candidates[position].get("document_name", ""))
            if name:
                names.add(name)
    return names


def _hallucinated_document_names(
    text: str,
    known: set[str],
    candidates: list[dict[str, Any]] | None = None,
) -> set[str]:
    """找出回答里提到的、**不在库里**的文档名。

    **怎么判断「提到了某个文档」**：只认两种明确的标记 ——
    中文书名号 ``《文档名》``，以及**看起来是文档文件**的代码块
    （``文档名.md``）。前者是中文里引用文档的惯例，
    后者是引用文档文件路径的惯例。

    **为什么不用「所有反引号内容」**：反引号在技术回答里绝大多数是
    **代码**（``make start``、``GET /api/health``、``/api/spaces/{key}/tags``），
    把它们当成文档名会误报一大片。
    文档与代码的区别在于**文档有名字**，代码没有 ——
    所以只认 ``.md`` / ``.markdown`` 结尾的。

    **为什么还要比对检索结果**：``.md`` 文件名经常是**正文里提到的**，
    比如技能开发指南里就写着「含 ``SKILL.md``」。
    那是**内容**，不是「模型引用了一个文档」。
    判据是：**这个文件名既不在库里、也不在检索到的正文里** ——
    那才是凭空编出来的。

    **为什么这个检查有价值**：模型为了「显得有依据」，
    经常会编一个看起来很像真的文档名。

    Args:
        text: 回答文本。
        known: 库里真实的文档名集合。
        candidates: 本轮的检索结果（用来排除「正文里提到过的文件名」）。

    Returns:
        编造的文档名集合。
    """
    mentioned: set[str] = set()

    # 检索结果里出现过的文件名 —— 这些是「内容」，不算编造
    grounded: set[str] = set()
    for candidate in candidates or []:
        content = str(candidate.get("content", ""))
        for match in re.finditer(r"([\w\-./]+\.md(?:own)?)", content):
            grounded.add(match.group(1).strip())

    # 中文书名号 —— 引用文档的惯例
    for match in re.finditer(r"《([^》]{2,60})》", text):
        name = match.group(1).strip()
        if name and name not in known:
            mentioned.add(name)

    # 代码块里看起来是文档文件的
    for match in re.finditer(r"`([^`]{2,60}\.md(?:own)?)`", text):
        raw = match.group(1).strip()
        if raw in grounded:
            continue
        name = raw
        for suffix in (".md", ".markdown"):
            if name.endswith(suffix):
                name = name[: -len(suffix)]
                break
        if name and name not in known:
            mentioned.add(name)

    return mentioned


@dataclass
class EvalSummary:
    """评测汇总。

    Attributes:
        total: 用例总数。
        passed: 通过数。
        citation_valid_rate: 引用有效率。
        answer_accuracy: 答案正确率。
        hallucination_count: 出现幻觉的用例数。
        details: 逐条结果。
    """

    total: int = 0
    passed: int = 0
    citation_valid_rate: float = 0.0
    answer_accuracy: float = 0.0
    hallucination_count: int = 0
    details: list[EvalResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """转成字典。

        Returns:
            汇总字典。
        """
        return {
            "total": self.total,
            "passed": self.passed,
            "pass_rate": round(self.passed / self.total, 4) if self.total else 0.0,
            "citation_valid_rate": round(self.citation_valid_rate, 4),
            "answer_accuracy": round(self.answer_accuracy, 4),
            "hallucination_count": self.hallucination_count,
            "details": [
                {
                    "case_id": item.case_id,
                    "passed": item.passed,
                    "reason": item.reason,
                    "cited_indices": item.cited_indices,
                    "invalid_indices": item.invalid_indices,
                    "valid_citations": item.valid_citations,
                }
                for item in self.details
            ],
        }


def summarize(results: list[EvalResult]) -> EvalSummary:
    """汇总评测结果。

    **引用有效率的定义**：所有**被引用到的**编号里，
    有多大比例指向了真实存在的检索结果。
    这是核心指标 —— 引用无效等于幻觉。

    Args:
        results: 逐条结果。

    Returns:
        汇总。
    """
    summary = EvalSummary(total=len(results))
    summary.details = list(results)

    total_cited = 0
    total_valid = 0
    answer_ok = 0
    for item in results:
        if item.passed:
            summary.passed += 1
        total_cited += len(item.cited_indices)
        total_valid += item.valid_citations
        if not item.missing_keywords and not item.hit_forbidden:
            answer_ok += 1
        if item.invalid_indices or item.hallucinated_documents:
            summary.hallucination_count += 1

    summary.citation_valid_rate = (total_valid / total_cited) if total_cited else 1.0
    summary.answer_accuracy = (answer_ok / len(results)) if results else 0.0
    return summary


__all__ = [
    "DATASET_PATH",
    "EvalCase",
    "EvalResult",
    "EvalSummary",
    "evaluate_answer",
    "load_dataset",
    "summarize",
]
