"""冷层检索打分：BM25 + 时间衰减 + 频次 + 置信度。

**为什么用 BM25 而不是向量**：冷层的候选量是「每位用户几百条」这个量级，
BM25 在这个规模上足够好，而且零依赖、可解释 ——
能说出「为什么召回这条」（命中了哪个词、多久没用了）。
真需要语义模糊匹配时再叠加向量召回。

**为什么不引入向量库**：向量库是**运维负担**（进程、端口、备份、监控）。
个人/小团队场景下 BM25 + 时间衰减的实际效果已经够用，
而引入它带来的成本远超收益。

**中文分词**：英文按词，中文按「单字 + 二元组」。
二元组是关键 —— 「超时」能匹配到「超时配置」，
只用单字会让所有中文查询都返回一堆弱相关结果。
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

_CJK_RANGE = "\u4e00-\u9fff"
_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[" + _CJK_RANGE + r"]+")

# 各因子的权重（总和为 1）
WEIGHT_TEXT = 0.6
WEIGHT_RECENCY = 0.2
WEIGHT_ACCESS = 0.1
WEIGHT_CONFIDENCE = 0.1

# 时间衰减的半衰期（天）
HALF_LIFE_DAYS = 30.0

# 访问频次的归一化上限
ACCESS_CAP = 10


def _is_cjk(char: str) -> bool:
    """判断是否为中文字符。

    Args:
        char: 字符。

    Returns:
        是否为中文字符。
    """
    return bool(char) and "\u4e00" <= char <= "\u9fff"


def tokenize(text: str) -> list[str]:
    """中英混合分词。

    Args:
        text: 文本。

    Returns:
        词元列表。
    """
    tokens: list[str] = []
    for match in _TOKEN_RE.finditer((text or "").lower()):
        piece = match.group(0)
        if not piece:
            continue
        if _is_cjk(piece[0]):
            if len(piece) == 1:
                tokens.append(piece)
                continue
            tokens.extend(piece)
            tokens.extend(piece[index : index + 2] for index in range(len(piece) - 1))
        else:
            tokens.append(piece)
    return tokens


def bm25(
    query_tokens: Sequence[str],
    docs: Sequence[Sequence[str]],
    k1: float = 1.5,
    b: float = 0.75,
) -> list[float]:
    """标准 BM25 评分。

    Args:
        query_tokens: 查询词元。
        docs: 文档词元序列。
        k1: 词频饱和参数。
        b: 长度归一化参数。

    Returns:
        每条文档的原始分。
    """
    n_docs = len(docs)
    if n_docs == 0:
        return []
    df: dict[str, int] = {}
    lengths: list[int] = []
    for tokens in docs:
        lengths.append(len(tokens))
        for term in set(tokens):
            df[term] = df.get(term, 0) + 1
    avgdl = (sum(lengths) / n_docs) or 1.0

    scores: list[float] = []
    for tokens, dl in zip(docs, lengths, strict=True):
        if not tokens:
            scores.append(0.0)
            continue
        tf: dict[str, int] = {}
        for term in tokens:
            tf[term] = tf.get(term, 0) + 1
        total = 0.0
        for term in set(query_tokens):
            freq = tf.get(term, 0)
            if not freq:
                continue
            idf = math.log(1 + (n_docs - df.get(term, 0) + 0.5) / (df.get(term, 0) + 0.5))
            denom = freq + k1 * (1 - b + b * (dl / avgdl))
            total += idf * (freq * (k1 + 1)) / denom
        scores.append(total)
    return scores


def normalize(values: Sequence[float]) -> list[float]:
    """把分数归一化到 0~1。

    Args:
        values: 原始分。

    Returns:
        归一化后的分数。
    """
    if not values:
        return []
    top = max(values)
    if top <= 0:
        return [0.0] * len(values)
    return [value / top for value in values]


def recency_score(age_days: float, half_life_days: float = HALF_LIFE_DAYS) -> float:
    """时间衰减分（指数衰减）。

    Args:
        age_days: 距今天数。
        half_life_days: 半衰期（天）。

    Returns:
        0~1 的分数。
    """
    if half_life_days <= 0:
        return 1.0
    return math.pow(0.5, max(0.0, age_days) / half_life_days)


def access_score(access_count: int, cap: int = ACCESS_CAP) -> float:
    """访问频次分。

    Args:
        access_count: 命中次数。
        cap: 归一化上限。

    Returns:
        0~1 的分数。
    """
    if access_count <= 0:
        return 0.0
    return min(1.0, access_count / float(cap))


def combined_score(
    text_score: float,
    age_days: float,
    access_count: int,
    confidence: float,
) -> float:
    """加权综合分。

    Args:
        text_score: 文本相关度（0~1）。
        age_days: 距今天数。
        access_count: 命中次数。
        confidence: 置信度。

    Returns:
        综合分（0~1）。
    """
    return (
        WEIGHT_TEXT * max(0.0, min(1.0, text_score))
        + WEIGHT_RECENCY * recency_score(age_days)
        + WEIGHT_ACCESS * access_score(access_count)
        + WEIGHT_CONFIDENCE * max(0.0, min(1.0, confidence))
    )


class Scorable(Protocol):
    """可打分条目的最小契约。

    **为什么要定协议而不是用 ``TypeVar``**：打分函数只用到这四个属性。
    用协议把它们写清楚，mypy 就能检查调用方确实提供了这些属性 ——
    而 ``TypeVar`` 只能约束「是某个类型」，不能约束「有哪些属性」。
    """

    hit_count: int
    confidence: float

    def searchable_text(self) -> str:
        """参与检索的文本。"""
        ...

    def age_days(self, now: datetime | None = None) -> float:
        """存在了多少天。"""
        ...


# 候选条目的类型变量 —— 带上协议约束，mypy 才能检查属性存在
# ⚠️ 已改用 PEP 695 的内联类型参数（``def rank[MemoryItemT: Scorable]``），
#    因此不再需要模块级的 TypeVar 声明。


def rank[MemoryItemT: Scorable](
    query: str,
    candidates: Sequence[MemoryItemT],
    now: datetime | None = None,
) -> list[tuple[MemoryItemT, float]]:
    """给候选记忆打分并按分数降序返回。

    **关键约束**：一个查询词都没命中的候选**直接排除** ——
    否则时间衰减、置信度这些「先验分」会把完全不相关的记忆托过阈值，
    检索就失去意义了（这正是 ERP-AGENT 里踩过的坑）。

    **为什么用 PEP 695 的类型参数语法**：Python 3.12 起支持
    ``def f[T: Bound](...)`` —— 不再需要模块级的 ``TypeVar`` 声明，
    且 ``: Scorable`` 约束（bound）写在内联位置更直观。

    Args:
        query: 查询串。
        candidates: 候选记忆。
        now: 判断时刻。

    Returns:
        ``(记忆, 分数)`` 列表。
    """
    if not candidates:
        return []
    query_tokens = tokenize(query)
    if not query_tokens:
        return []

    reference = now
    docs = [tokenize(item.searchable_text()) for item in candidates]
    raw = bm25(query_tokens, docs)
    normalized = normalize(raw)

    scored: list[tuple[MemoryItemT, float]] = []
    for item, text_score, raw_score in zip(candidates, normalized, raw, strict=True):
        if raw_score <= 0:
            continue
        age_days = item.age_days(reference)
        score = combined_score(
            text_score,
            age_days,
            item.hit_count,
            item.confidence,
        )
        scored.append((item, score))

    scored.sort(key=lambda pair: pair[1], reverse=True)
    return scored


__all__ = [
    "ACCESS_CAP",
    "HALF_LIFE_DAYS",
    "WEIGHT_ACCESS",
    "WEIGHT_CONFIDENCE",
    "WEIGHT_RECENCY",
    "WEIGHT_TEXT",
    "bm25",
    "combined_score",
    "normalize",
    "rank",
    "recency_score",
    "tokenize",
]
