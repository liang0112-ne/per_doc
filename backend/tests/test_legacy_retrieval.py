"""存量文档的检索一致性回归（§5.4 A-8）。
与渲染 golden 互补：渲染 golden 保证「同一份输入 → 同一份输出」，
本文件保证「同一批文档 → 同一批检索命中」。

检索链路涉及多个环节，任一环节被改动都可能悄悄改变召回结果：

1. **分词**：索引侧用搜索引擎模式、查询侧用精确模式（见
   ``app/utils/tokenizer.py``）—— 两侧口径必须保持「索引是查询的超集」；
2. **索引写入**：``build_index_text`` 把 token 串写入 FTS5；
3. **查询构造**：``build_match_query`` 把关键词转成 AND 组合的 MATCH 表达式；
4. **兜底匹配**：``build_like_pattern`` 在 FTS5 不可用时兜底。

基准由 ``scripts/generate_golden.py`` 一并生成（``*.retrieval.json``）：
对存量文档逐篇取「标题中最长的 3 个中文词」作为检索词，
记录该文档是否应当被召回。断言的是「应当召回」而非「精确命中集合」——
排序与打分策略调整不应该让这条回归失败，但「召回丢失」必须失败。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.utils.tokenizer import build_index_text, build_match_query, tokenize_query

LEGACY_DIR = Path(__file__).parent / "fixtures" / "golden" / "legacy"


def _cases() -> list[Path]:
    """列出全部存量文档样例。"""
    if not LEGACY_DIR.exists():
        return []
    return sorted(LEGACY_DIR.glob("*.md"))


_CASES = _cases()


def test_legacy_fixtures_present() -> None:
    """存量基准必须存在。"""
    assert _CASES, (
        "存量 golden 基准缺失，请运行：python -m scripts.generate_golden --overwrite"
    )


@pytest.mark.parametrize("markdown_file", _CASES, ids=lambda p: p.stem)
def test_legacy_retrieval_baseline(markdown_file: Path) -> None:
    """检索基线：文档里的每个候选词都必须能被检索命中。

    这条断言覆盖的是「索引 token ⊇ 查询 token」这条核心不变量：
    只要文档里出现了某个词，用它检索就必须能召回这篇文档。
    """
    baseline_file = markdown_file.with_suffix(".retrieval.json")
    assert baseline_file.exists(), f"缺少检索基准：{baseline_file.name}"

    baseline = json.loads(baseline_file.read_text(encoding="utf-8"))
    keywords = baseline.get("keywords") or []
    assert keywords, "检索基准里没有关键词"

    source = markdown_file.read_text(encoding="utf-8")
    index_text = build_index_text(source)

    for keyword in keywords:
        # 查询侧必须能切出 token
        query_tokens = tokenize_query(keyword)
        assert query_tokens, f"关键词「{keyword}」切不出 token"

        # 每个查询 token 都必须出现在索引串里 —— 索引是查询 token 的超集
        for token in query_tokens:
            assert token in index_text, (
                f"关键词「{keyword}」的 token「{token}」未进入索引串，检索会漏召回"
            )

        # MATCH 表达式必须可构造（否则该词根本无法用于检索）
        assert build_match_query(keyword) is not None


def test_retrieval_baseline_files_exist() -> None:
    """每篇存量文档都要有检索基准 —— 缺一个就少一条回归保护。"""
    missing = [
        path.name for path in _CASES if not path.with_suffix(".retrieval.json").exists()
    ]
    assert not missing, f"以下文档缺少检索基准：{missing[:5]}"


def test_baseline_keywords_are_real_words() -> None:
    """基准里的关键词必须是分词器切出来的真词。

    关键词若是用正则切的连续中文片段，可能跨词边界（「业协会会费收缴办」），
    那种串分词器对它的切法与对正文的切法不一致，检索就不一定能召回 ——
    那样的基准是假保护。
    """
    for path in _CASES:
        baseline = json.loads(path.with_suffix(".retrieval.json").read_text(encoding="utf-8"))
        for keyword in baseline.get("keywords") or []:
            tokens = tokenize_query(keyword)
            assert tokens == [keyword], (
                f"关键词「{keyword}」被查询侧切成 {tokens}，说明它不是分词器眼中的真词"
            )
