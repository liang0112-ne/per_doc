"""中文分词工具。

索引写入与检索查询共用同一套分词逻辑，这是全文检索正确的前提：
若写入时用一套切分、查询时用另一套切分，token 对不上，检索必然漏召回。

分词策略：

- **索引侧**：jieba 搜索引擎模式（``cut_for_search``）。在普通分词基础上额外产出
  更短的子词（如「管理系统」→ 管理系统 / 管理 / 系统），使「搜系统也能命中
  管理系统」这类查询生效。存量 Go 版实现用的是 ``gojieba.CutForSearch``，口径一致。
- **查询侧**：jieba 精确模式（``cut``）。只取完整词，不取子词 —— 查询用子词会让
  AND 组合要求文档同时含有所有子词，过于严格；精确模式则要求命中查询的完整词，
  且这些词必然出现在索引中（索引是精确模式的超集）。
- **降级**：jieba 不可用时退回规则切分（中文双字、英文数字整词），
  两侧口径仍保持一致，不引入额外依赖。

停用词在两侧同时过滤，避免索引里出现高频虚词拖慢检索。
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Iterator
from functools import lru_cache
from typing import Protocol

logger = logging.getLogger(__name__)

# 中文连续片段
_CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]+")
# 英文与数字片段
_WORD_PATTERN = re.compile(r"[a-zA-Z0-9_]+")
# 只保留可安全嵌入 FTS5 查询的字符
_TOKEN_PATTERN = re.compile(r"[^0-9a-zA-Z_\u4e00-\u9fff]+")

# 停用词：索引与查询同时过滤
STOP_WORDS = frozenset(
    {
        "的",
        "了",
        "和",
        "是",
        "在",
        "有",
        "与",
        "及",
        "或",
        "也",
        "就",
        "都",
        "而",
        "被",
        "把",
        "让",
        "对",
        "从",
        "到",
        "为",
        "着",
        "过",
        "a",
        "an",
        "the",
        "of",
        "and",
        "or",
        "to",
        "in",
        "is",
    }
)

# 单个字符的英文与数字不作为索引词，避免检索噪音
_MIN_WORD_LENGTH = 2

# 单个汉字**保留**：jieba 常把「旧内容」切成 ['旧', '内容']，
# 若丢弃单字「旧」，查询「旧内容」会退化成「内容」，从而误命中只含
# 「内容」的文档。保留单字后，AND 语义要求文档同时含「旧」与「内容」，
# 误召回随之消失。代价是单字查询召回偏宽，属中文检索的固有特性。
_MIN_CJK_LENGTH = 1


class _JiebaLike(Protocol):
    """jieba 分词器的最小协议（只为满足类型检查，不依赖 jieba 的具体类型）。"""

    def cut_for_search(self, text: str) -> Iterator[str]:
        """搜索引擎模式分词。"""
        ...

    def cut(self, text: str) -> Iterator[str]:
        """精确模式分词。"""
        ...


@lru_cache(maxsize=1)
def _get_jieba() -> _JiebaLike | None:
    """加载 jieba 分词器；不可用时返回 ``None``。

    加载失败不抛异常：分词是可降级能力，缺失时退回规则切分。
    """
    try:
        import jieba  # noqa: PLC0415 - 延迟导入，缺失时走降级分支
    except ImportError:
        logger.warning("未安装 jieba，中文分词降级为规则切分")
        return None

    jieba.setLogLevel(logging.WARNING)
    return jieba  # type: ignore[return-value]


def tokenize(text: str | None) -> list[str]:
    """把文本切成**索引用** token 列表（搜索引擎模式）。

    Args:
        text: 待切分文本，可为 ``None``。

    Returns:
        token 列表（已去重、已过滤停用词）；空文本返回空列表。
    """
    if not text:
        return []

    jieba = _get_jieba()
    raw = jieba.cut_for_search(text) if jieba is not None else _fallback_cut(text)

    return _clean(raw)


def tokenize_query(text: str | None) -> list[str]:
    """把文本切成**查询用** token 列表（精确模式）。

    与索引侧的区别：查询只用完整词，不取子词。索引 token 是查询 token 的超集，
    因此「文档包含查询词」必然「索引包含查询 token」，检索不会漏召回。

    Args:
        text: 待切分文本，可为 ``None``。

    Returns:
        token 列表（已去重、已过滤停用词）；空文本返回空列表。
    """
    if not text:
        return []

    jieba = _get_jieba()
    raw = jieba.cut(text) if jieba is not None else _fallback_cut(text)

    return _clean(raw)


def build_index_text(text: str | None) -> str:
    """把文本转成写入 FTS5 的分词串（空格分隔）。

    FTS5 的 ``unicode61`` 分词器按空格切分，因此把预分词结果用空格连接后
    写入，即可让中文词成为独立的检索单元。
    """
    return " ".join(tokenize(text))


def build_match_query(keyword: str | None) -> str | None:
    """生成 FTS5 的 MATCH 表达式（各 token 之间为 AND）。

    每个 token 用双引号包裹，避免 FTS5 把 token 当作运算符语法解析。

    Args:
        keyword: 原始关键词。

    Returns:
        MATCH 表达式；无有效 token 时返回 ``None``。
    """
    return _build_match_query(keyword, "AND")


def query_tokens(keyword: str | None) -> list[str]:
    """取查询用的 token 列表（精确模式）。

    **为什么单独暴露**：查询侧的「逐词计票」检索（quorum）需要
    token 列表本身 —— 它要对**每个词**单独发一次 MATCH，
    再按「命中了几个词」给结果打分。

    Args:
        keyword: 原始关键词。

    Returns:
        token 列表（已去重、已过滤停用词）。
    """
    return tokenize_query(keyword)


def _build_match_query(keyword: str | None, operator: str) -> str | None:
    """按给定的连接符生成 MATCH 表达式。

    Args:
        keyword: 原始关键词。
        operator: token 之间的连接符（``AND`` 或 ``OR``）。

    Returns:
        MATCH 表达式；无有效 token 时返回 ``None``。
    """
    tokens = tokenize_query(keyword)
    if not tokens:
        return None
    return f" {operator} ".join(f'"{token}"' for token in tokens)


def build_like_pattern(keyword: str | None) -> str | None:
    """生成 LIKE 兜底查询用的匹配模式。

    口径与存量实现（``mindoc-master`` 的 ``FindToPager``）一致：
    关键词中的空格替换为 ``%``，即「各段按顺序出现即可」。

    Args:
        keyword: 原始关键词。

    Returns:
        LIKE 模式；关键词为空时返回 ``None``。
    """
    if not keyword or not keyword.strip():
        return None
    parts = [part for part in keyword.strip().split() if part]
    if not parts:
        return None
    return "%" + "%".join(parts) + "%"


def _clean(raw: Iterable[str]) -> list[str]:
    """清洗切分结果：去标点、滤停用词、滤过短 token、去重。"""
    tokens: list[str] = []
    seen: set[str] = set()
    for word in raw:
        cleaned = _TOKEN_PATTERN.sub("", word.strip().lower())
        if not cleaned or cleaned in STOP_WORDS:
            continue
        if _CJK_PATTERN.search(cleaned):
            if len(cleaned) < _MIN_CJK_LENGTH:
                continue
        elif len(cleaned) < _MIN_WORD_LENGTH:
            continue
        if cleaned in seen:
            continue
        seen.add(cleaned)
        tokens.append(cleaned)
    return tokens


def _fallback_cut(text: str) -> list[str]:
    """规则切分（jieba 不可用时的降级实现）。

    中文按双字切分：单字切分召回过宽、双字切分在中文检索中效果接近
    搜索引擎模式；英文与数字按整词保留。
    """
    tokens: list[str] = []
    for cjk in _CJK_PATTERN.findall(text):
        if len(cjk) == 1:
            tokens.append(cjk)
            continue
        for index in range(len(cjk) - 1):
            tokens.append(cjk[index : index + 2])
    tokens.extend(_WORD_PATTERN.findall(text))
    return tokens
