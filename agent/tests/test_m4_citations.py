"""M4：引用溯源测试（抽取器 + 追踪器 + 中间件 + 评审有效性）。

**为什么这些测试重要**：引用是用户核对答案的**唯一线索**。
一条幻觉引用（指向不存在的内容）比没有引用更有害 ——
用户点开会发现对不上，就不会再信任这个系统的任何输出。

因此这里覆盖三类失败：
1. 编号解析错误（把 ``[KB-7]`` 读成 7 以外的东西）
2. 绑定错误（编号指到了错的切片）
3. 漏检（幻觉引用没被拦住）
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.citations.extractor import (
    MAX_CITATION_INDEX,
    build_citations,
    extract_citation_indices,
)
from app.citations.tracker import CitationTracker
from app.graph.state import HarnessState
from app.middlewares.citation_trace import CitationMiddleware
from app.middlewares.review_gate import ReviewMiddleware


def _chunk(
    chunk_id: int,
    *,
    document_id: int = 10,
    space_id: int = 3,
    ordinal: int | None = None,
    content: str = "正文",
) -> dict[str, Any]:
    """构造一个切片候选（模拟检索结果）。

    **为什么 ``ordinal`` 默认按 chunk_id 推导**：``(document_id, ordinal)``
    是切片的唯一键（数据库上有唯一约束），同文档的两个切片不能同序号。
    测试数据必须遵守这个约束，否则去重逻辑会把它们误判成同一条。
    """
    if ordinal is None:
        ordinal = chunk_id - 100
    return {
        "chunk_id": chunk_id,
        "document_id": document_id,
        "space_id": space_id,
        "ordinal": ordinal,
        "heading_path": "章节 > 小节",
        "content": content,
        "token_count": 10,
        "document_name": "部署指南",
        "space_identify": "api-docs",
        "space_name": "接口文档",
        "score": 0.5,
    }


class TestExtractCitationIndices:
    """引用编号抽取。"""

    def test_extracts_kb_format(self) -> None:
        """能抽出 ``[KB-1]`` 形式的编号。"""
        assert extract_citation_indices("结论如 [KB-1] 所示。") == [1]

    def test_extracts_multiple_in_order(self) -> None:
        """多个编号按出现顺序返回。"""
        assert extract_citation_indices("[KB-2] 然后 [KB-1]") == [2, 1]

    def test_deduplicates(self) -> None:
        """同一编号只出现一次。"""
        assert extract_citation_indices("[KB-1] 又 [KB-1]") == [1]

    def test_extracts_plain_bracket(self) -> None:
        """``[1]`` 这种写法也能抽出来。"""
        assert extract_citation_indices("见 [1]") == [1]

    def test_extracts_fullwidth_bracket(self) -> None:
        """``【1】`` 这种写法也能抽出来。"""
        assert extract_citation_indices("见 【1】") == [1]

    def test_ignores_non_citation_brackets(self) -> None:
        """不是引用的方括号被忽略。"""
        assert extract_citation_indices("[注意] [TODO] 数组[0]") == []

    def test_rejects_zero(self) -> None:
        """编号 0 无效（从 1 开始）。"""
        assert extract_citation_indices("[KB-0]") == []

    def test_rejects_out_of_range(self) -> None:
        """超过上限的编号被忽略。"""
        answer = f"[KB-{MAX_CITATION_INDEX + 1}]"
        assert extract_citation_indices(answer) == []

    def test_empty_answer(self) -> None:
        """空回答没有引用。"""
        assert extract_citation_indices("") == []


class TestBuildCitations:
    """引用绑定。"""

    def test_binds_to_first_candidate(self) -> None:
        """``[KB-1]`` 绑定到第一条检索结果。"""
        candidates = [_chunk(101), _chunk(102)]

        result = build_citations("答案 [KB-1]", candidates)

        assert len(result.citations) == 1
        assert result.citations[0].chunk_id == 101
        assert result.citations[0].index == 1

    def test_binds_to_second_candidate(self) -> None:
        """``[KB-2]`` 绑定到第二条检索结果。"""
        candidates = [_chunk(101), _chunk(102)]

        result = build_citations("答案 [KB-2]", candidates)

        assert result.citations[0].chunk_id == 102

    def test_preserves_candidate_fields(self) -> None:
        """绑定后保留文档名、库标识等字段。"""
        candidates = [_chunk(101)]

        result = build_citations("答案 [KB-1]", candidates)
        citation = result.citations[0]

        assert citation.document_name == "部署指南"
        assert citation.space_identify == "api-docs"
        assert citation.space_name == "接口文档"
        assert citation.document_id == 10

    def test_snippet_is_excerpted_from_content(self) -> None:
        """摘要是原文摘录，不是模型写的。"""
        candidates = [_chunk(101, content="这是真实的原文内容")]

        result = build_citations("答案 [KB-1]", candidates)

        assert result.citations[0].snippet == "这是真实的原文内容"

    def test_snippet_is_truncated(self) -> None:
        """过长的摘要被截断。"""
        candidates = [_chunk(101, content="很长" * 500)]

        result = build_citations("答案 [KB-1]", candidates)

        assert len(result.citations[0].snippet) <= 301

    def test_out_of_range_index_is_invalid(self) -> None:
        """编号越界是幻觉引用，不进有效列表。"""
        candidates = [_chunk(101), _chunk(102)]

        result = build_citations("答案 [KB-7]", candidates)

        assert result.citations == []
        assert result.invalid_indices == [7]

    def test_no_candidates_means_all_invalid(self) -> None:
        """一条都没检索到却写了引用 —— 全是幻觉。"""
        result = build_citations("答案 [KB-1]", [])

        assert result.citations == []
        assert result.invalid_indices == [1]

    def test_mixed_valid_and_invalid(self) -> None:
        """有效与无效引用分开归类。"""
        candidates = [_chunk(101), _chunk(102)]

        result = build_citations("甲 [KB-1] 乙 [KB-9]", candidates)

        assert [item.index for item in result.citations] == [1]
        assert result.invalid_indices == [9]

    def test_no_citation_in_answer(self) -> None:
        """回答里没有引用时不产出引用。"""
        result = build_citations("没有引用的回答", [_chunk(101)])

        assert result.citations == []
        assert result.used_indices == []
        assert result.has_valid_citation is False

    def test_citations_sorted_by_index(self) -> None:
        """引用按编号升序排列（不受回答里的出现顺序影响）。"""
        candidates = [_chunk(101), _chunk(102), _chunk(103)]

        result = build_citations("[KB-3] [KB-1] [KB-2]", candidates)

        assert [item.index for item in result.citations] == [1, 2, 3]

    def test_source_shape_matches_frontend_contract(self) -> None:
        """输出字段与前端 ``AgentSource`` 契约一致。"""
        candidates = [_chunk(101)]

        source = build_citations("答案 [KB-1]", candidates).to_sources()[0]

        assert set(source) >= {
            "document_id",
            "title",
            "space",
            "space_name",
            "snippet",
        }
        assert source["title"] == "部署指南"
        assert source["space"] == "api-docs"


class TestCitationTracker:
    """检索结果追踪。"""

    def test_records_in_order(self) -> None:
        """按顺序记录。"""
        tracker = CitationTracker()
        tracker.record([_chunk(101), _chunk(102)])

        assert len(tracker) == 2
        assert tracker.items[0]["chunk_id"] == 101
        assert tracker.items[1]["chunk_id"] == 102

    def test_deduplicates_keep_first_position(self) -> None:
        """重复切片保留第一次的位置。

        **为什么重要**：模型第一次看到切片时写下 ``[KB-1]``，
        第二次检索到同一切片时不会改写编号。
        若把重复项挪到新位置，模型写的编号就与实际错位。
        """
        tracker = CitationTracker()
        tracker.record([_chunk(101), _chunk(102)])
        tracker.record([_chunk(101)])

        assert len(tracker) == 2
        assert tracker.items[0]["chunk_id"] == 101
        assert tracker.items[1]["chunk_id"] == 102

    def test_ignores_invalid_entries(self) -> None:
        """非法条目被忽略。"""
        tracker = CitationTracker()
        tracker.record([{"chunk_id": 0}, "not a dict", _chunk(101)])

        assert len(tracker) == 1

    def test_clear(self) -> None:
        """清空记录。"""
        tracker = CitationTracker()
        tracker.record([_chunk(101)])
        tracker.clear()

        assert len(tracker) == 0


class TestCitationMiddleware:
    """引用溯源中间件。"""

    def _state(self, answer: str) -> HarnessState:
        """构造一个只含 AI 回答的状态。"""
        return {"messages": [AIMessage(content=answer)]}  # type: ignore[typeddict-item]

    def _tool_result(self, chunks: list[dict[str, Any]]) -> ToolMessage:
        """构造一个工具结果。"""
        payload = {"success": True, "chunks": chunks, "total": len(chunks)}
        return ToolMessage(content=json.dumps(payload, ensure_ascii=False), tool_call_id="call_1")

    def _request(self, name: str) -> Any:
        """构造一个工具调用请求。"""
        return type("Request", (), {"tool_call": {"name": name, "args": {}, "id": "call_1"}})()

    def test_records_search_results(self) -> None:
        """检索结果被记录。"""
        middleware = CitationMiddleware()

        middleware.wrap_tool_call(
            self._request("search_chunks"),
            lambda request: self._tool_result([_chunk(101), _chunk(102)]),
        )

        assert len(middleware.tracker) == 2

    def test_ignores_non_retrieval_tools(self) -> None:
        """非检索类工具的结果不记录。"""
        middleware = CitationMiddleware()

        middleware.wrap_tool_call(
            self._request("get_document"),
            lambda request: self._tool_result([_chunk(101)]),
        )

        assert len(middleware.tracker) == 0

    def test_binds_and_returns_citations(self) -> None:
        """回答后绑定引用并写进 state。"""
        middleware = CitationMiddleware()
        middleware.wrap_tool_call(
            self._request("search_chunks"),
            lambda request: self._tool_result([_chunk(101), _chunk(102)]),
        )

        result = middleware.after_agent(self._state("答案 [KB-1]"), None)

        assert result is not None
        assert result is not None
        citations = result["citations"]
        assert isinstance(citations, list)
        assert len(citations) == 1
        assert citations[0]["chunk_id"] == 101

    def test_no_citation_no_state_update(self) -> None:
        """回答里没有引用时不更新 state。"""
        middleware = CitationMiddleware()
        middleware.wrap_tool_call(
            self._request("search_chunks"),
            lambda request: self._tool_result([_chunk(101)]),
        )

        assert middleware.after_agent(self._state("没有引用的回答"), None) is None

    def test_hallucinated_citation_not_exposed(self) -> None:
        """幻觉引用不进 state 的引用列表。"""
        middleware = CitationMiddleware()
        middleware.wrap_tool_call(
            self._request("search_chunks"),
            lambda request: self._tool_result([_chunk(101)]),
        )

        result = middleware.after_agent(self._state("答案 [KB-5]"), None)

        assert result is None

    def test_disabled_middleware_does_nothing(self) -> None:
        """关闭时不记录也不绑定。"""
        middleware = CitationMiddleware(enabled=False)
        middleware.wrap_tool_call(
            self._request("search_chunks"),
            lambda request: self._tool_result([_chunk(101)]),
        )

        assert len(middleware.tracker) == 0
        assert middleware.after_agent(self._state("答案 [KB-1]"), None) is None

    def test_handles_non_json_tool_result(self) -> None:
        """工具结果不是 JSON 时不崩。"""
        middleware = CitationMiddleware()

        middleware.wrap_tool_call(
            self._request("search_chunks"),
            lambda request: ToolMessage(content="不是 JSON", tool_call_id="call_1"),
        )

        assert len(middleware.tracker) == 0

    def test_handles_list_content_tool_result(self) -> None:
        """工具结果是内容列表时也能解析。"""
        middleware = CitationMiddleware()
        payload = json.dumps({"chunks": [_chunk(101)], "total": 1}, ensure_ascii=False)

        middleware.wrap_tool_call(
            self._request("search_chunks"),
            lambda request: ToolMessage(content=[{"text": payload}], tool_call_id="call_1"),
        )

        assert len(middleware.tracker) == 1


class TestReviewCitationValidity:
    """评审的引用有效性检查。"""

    def test_valid_citation_passes(self) -> None:
        """引用编号在范围内时通过。"""
        tracker = CitationTracker()
        tracker.record([_chunk(101), _chunk(102)])
        middleware = ReviewMiddleware("", min_length=1, tracker=tracker)

        outcome = middleware.evaluate("这是答案，依据是 [KB-1]。")

        assert outcome.passed is True

    def test_out_of_range_citation_fails(self) -> None:
        """引用编号越界时判定不通过。"""
        tracker = CitationTracker()
        tracker.record([_chunk(101)])
        middleware = ReviewMiddleware("", min_length=1, tracker=tracker)

        outcome = middleware.evaluate("这是答案，依据是 [KB-5]。")

        assert outcome.passed is False
        assert any("不存在的检索结果" in item for item in outcome.issues)

    def test_citation_without_any_search_fails(self) -> None:
        """没检索却写引用 —— 判定为幻觉。

        **为什么这条重要**：否则「不检索直接编一个引用」这条路畅通无阻，
        而它恰恰是最危险的幻觉形态。
        """
        middleware = ReviewMiddleware("", min_length=1, tracker=CitationTracker())

        outcome = middleware.evaluate("这是答案，依据是 [KB-1]。")

        assert outcome.passed is False

    def test_no_tracker_skips_validity_check(self) -> None:
        """没有追踪器时不做有效性检查（无法判定，不误伤）。"""
        middleware = ReviewMiddleware("", min_length=1)

        outcome = middleware.evaluate("这是答案，依据是 [KB-5]。")

        assert outcome.passed is True

    def test_issue_message_lists_invalid_indices(self) -> None:
        """问题说明里列出了具体的不合法编号。"""
        tracker = CitationTracker()
        tracker.record([_chunk(101)])
        middleware = ReviewMiddleware("", min_length=1, tracker=tracker)

        outcome = middleware.evaluate("答案 [KB-3] 还有 [KB-8]")

        assert "[KB-3]" in outcome.issues[0]
        assert "[KB-8]" in outcome.issues[0]

    def test_check_recorded_in_checks(self) -> None:
        """校验明细写进 checks。"""
        tracker = CitationTracker()
        tracker.record([_chunk(101)])
        middleware = ReviewMiddleware("", min_length=1, tracker=tracker)

        outcome = middleware.evaluate("答案 [KB-3]")

        names = [item["check"] for item in outcome.checks]
        assert "citation_validity" in names

    def test_missing_citation_marker_still_checked(self) -> None:
        """没有引用标记时仍判不通过（原有规则未被破坏）。"""
        tracker = CitationTracker()
        tracker.record([_chunk(101)])
        middleware = ReviewMiddleware(
            "", min_length=1, require_citation=True, tracker=tracker
        )

        outcome = middleware.evaluate("这是一个没有任何引用的长答案" * 5)

        assert outcome.passed is False
        assert any("没有引用标记" in item for item in outcome.issues)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("[KB-1]", [1]),
        ("[KB-1] [KB-2]", [1, 2]),
        ("无引用", []),
    ],
)
def test_extract_contract(answer: str, expected: list[int]) -> None:
    """抽取契约（参数化）。"""
    assert extract_citation_indices(answer) == expected
