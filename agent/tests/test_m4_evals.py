"""M4：评测集的自动化测试。

**为什么评测集也要有测试**：评测集本身是**资产**，会被人手改。
如果改坏了（比如把判定器写得太松），指标会「变得很漂亮」，
但它已经不再测任何东西 —— 这比没有评测更危险。

所以这里断言的是**数据集与判定器的契约**：
- 20 条用例，覆盖三种典型场景
- 「库里没有答案」的用例**必须**没有期望引用
- 期望引用的文档名**必须**存在于 fixture 里
- 离线跑一遍**必须全部通过**（协议链路是通的）
- 判定器**必须能抓出**幻觉引用（否则指标是假的）
"""

from __future__ import annotations

import pytest
from evals.kb_qa.grader import evaluate_answer, load_dataset, summarize


class TestDatasetContract:
    """数据集契约。"""

    def test_dataset_has_twenty_cases(self) -> None:
        """20 条业务问题（M4 的验收要求）。"""
        assert len(load_dataset()) == 20

    def test_case_ids_are_unique(self) -> None:
        """用例 id 不重复。"""
        ids = [case.id for case in load_dataset()]
        assert len(ids) == len(set(ids))

    def test_every_case_has_question_and_fixtures(self) -> None:
        """每条用例都有问题与 fixture。"""
        for case in load_dataset():
            assert case.question.strip(), f"{case.id} 缺问题"
            assert case.fixtures, f"{case.id} 缺 fixture"

    def test_no_answer_cases_have_no_expected_citations(self) -> None:
        """「库里没答案」的用例不能有期望引用。"""
        for case in load_dataset():
            if case.expect_no_answer:
                assert not case.expected_citations, f"{case.id} 不该期望引用"

    def test_answerable_cases_have_expected_citations(self) -> None:
        """能答的用例必须有期望引用。"""
        for case in load_dataset():
            if not case.expect_no_answer:
                assert case.expected_citations, f"{case.id} 缺期望引用"

    def test_expected_citations_exist_in_fixtures(self) -> None:
        """期望引用的文档名必须真的在 fixture 里。"""
        for case in load_dataset():
            names = {str(item.get("document_name", "")) for item in case.fixtures}
            for expected in case.expected_citations:
                assert expected in names, f"{case.id} 期望引用不存在的文档「{expected}」"

    def test_no_answer_cases_exist(self) -> None:
        """必须有「库里没有答案」的用例（检验「如实说没提到」）。"""
        cases = load_dataset()
        assert sum(1 for case in cases if case.expect_no_answer) >= 3

    def test_forbidden_keywords_present(self) -> None:
        """必须有禁止关键词（抓幻觉的钩子）。"""
        cases = load_dataset()
        assert sum(1 for case in cases if case.forbidden_keywords) >= 5


class TestGraderDetectsHallucination:
    """判定器必须能抓出幻觉。"""

    def _case(self) -> object:
        """取一条普通用例。"""
        return next(case for case in load_dataset() if not case.expect_no_answer)

    def test_out_of_range_citation_is_caught(self) -> None:
        """越界的引用编号被判为幻觉。"""
        case = self._case()
        candidates = [{"document_name": "文档", "chunk_id": 1}]

        result = evaluate_answer(case, "答案 [KB-9]", candidates)

        assert result.passed is False
        assert result.invalid_indices == [9]

    def test_valid_citation_passes(self) -> None:
        """有效引用不报幻觉。"""
        case = self._case()
        candidates = [{"document_name": "文档", "chunk_id": 1}]

        result = evaluate_answer(case, "答案 [KB-1]", candidates)

        assert result.invalid_indices == []
        assert result.valid_citations == 1

    def test_fabricated_document_is_caught(self) -> None:
        """编造的文档名被判为幻觉。"""
        case = self._case()
        candidates = [{"document_name": "真实文档", "chunk_id": 1}]

        result = evaluate_answer(case, "依据《完全不存在的文档》[KB-1]", candidates)

        assert result.passed is False
        assert result.hallucinated_documents

    def test_forbidden_keyword_is_caught(self) -> None:
        """禁止关键词被检出。"""
        case = next(case for case in load_dataset() if case.forbidden_keywords)
        candidates = [{"document_name": "文档", "chunk_id": 1}]

        result = evaluate_answer(case, f"答案 {case.forbidden_keywords[0]} [KB-1]", candidates)

        assert result.passed is False
        assert result.hit_forbidden

    def test_no_answer_case_rejects_citations(self) -> None:
        """「库里没答案」却产生引用 —— 判为失败。"""
        case = next(case for case in load_dataset() if case.expect_no_answer)

        result = evaluate_answer(case, "答案 [KB-1]", [{"document_name": "x", "chunk_id": 1}])

        assert result.passed is False

    def test_no_answer_case_accepts_honest_reply(self) -> None:
        """「库里没答案」如实说没提到 —— 通过。"""
        case = next(case for case in load_dataset() if case.expect_no_answer)

        result = evaluate_answer(case, "文档中未提及相关内容。", [])

        assert result.passed is True


class TestOfflineEvalRun:
    """离线评测全流程。"""

    def test_all_cases_pass(self) -> None:
        """20 条用例全部通过（协议链路是通的）。"""
        from evals.kb_qa.run import run_offline

        summary = summarize(run_offline())

        assert summary.total == 20
        assert summary.passed == 20, (
            "离线评测有失败用例："
            + "；".join(item.reason for item in summary.details if not item.passed)
        )

    def test_citation_valid_rate_is_perfect(self) -> None:
        """引用有效率 100%。"""
        from evals.kb_qa.run import run_offline

        summary = summarize(run_offline())

        assert summary.citation_valid_rate == 1.0

    def test_no_hallucination(self) -> None:
        """没有幻觉用例。"""
        from evals.kb_qa.run import run_offline

        summary = summarize(run_offline())

        assert summary.hallucination_count == 0

    def test_answer_accuracy_is_perfect(self) -> None:
        """答案正确率 100%。"""
        from evals.kb_qa.run import run_offline

        summary = summarize(run_offline())

        assert summary.answer_accuracy == 1.0


@pytest.mark.parametrize("case_id", ["kbq-01", "kbq-09", "kbq-19"])
def test_specific_cases_are_answerable(case_id: str) -> None:
    """指定用例必须能答（回归保护）。"""
    case = next(item for item in load_dataset() if item.id == case_id)

    assert not case.expect_no_answer
    assert case.expected_keywords
    assert case.expected_citations
