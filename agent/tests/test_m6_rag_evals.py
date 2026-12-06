"""M6：RAG 检索质量评测的测试。

**为什么要有这个模块**：M4 的评测集是**协议级**的 ——
它测「引用编号是否越界」「有没有编造文档名」，
但对「检索本身准不准」**完全无感**。

比如：模型引用了 ``[KB-1]``，而 ``[KB-1]`` 确实存在 ——
**协议上完全合法**，但如果第 1 条检索结果与问题毫无关系，
答案仍然是错的。协议级评测对这种情况一点也发现不了。

**这组测试守住两件事**：

1. **指标算得对** —— Recall / MRR 的定义不能算错
   （指标算错 = 评测在说谎，比没有评测更糟）
2. **评测集本身是有效的** —— 标注集与语料要对得上，
   且**不能有「平凡」的用例**（候选集只剩一篇文档时，
   排序是平凡的，指标恒为满分）
"""

from __future__ import annotations

import json

from evals.rag.metrics import (
    DEFAULT_KS,
    RetrievalCase,
    evaluate_case,
    evaluate_search,
    load_dataset,
    summarize,
)


class TestRecall:
    """Recall 的计算。"""

    def _case(self, relevant: list[int]) -> RetrievalCase:
        """造一个用例。

        Args:
            relevant: 相关文档 id。

        Returns:
            用例。
        """
        return RetrievalCase(id="c1", query="q", relevant_document_ids=relevant)

    def test_full_recall_when_all_found(self) -> None:
        """相关文档全部捞上来时 Recall=1。"""
        result = evaluate_case(self._case([1, 2]), [1, 2, 3])

        assert result.recall[5] == 1.0
        assert result.any_recall[5] == 1.0
        assert result.hit is True

    def test_partial_recall(self) -> None:
        """只捞到一半时，recall=0.5 但 any_recall=1。"""
        result = evaluate_case(self._case([1, 2]), [1, 3])

        assert result.recall[5] == 0.5
        # 「命中任一」是 1 —— 模型已经够用了
        assert result.any_recall[5] == 1.0

    def test_miss_gives_zero(self) -> None:
        """一条都没捞到时全零。"""
        result = evaluate_case(self._case([1]), [2, 3])

        assert result.recall[5] == 0.0
        assert result.any_recall[5] == 0.0
        assert result.hit is False

    def test_recall_is_windowed_by_k(self) -> None:
        """K 越小越严格 —— 相关文档在第 3 位时 Recall@1=0、Recall@5=1。"""
        result = evaluate_case(self._case([9]), [1, 2, 9])

        assert result.recall[1] == 0.0
        assert result.recall[5] == 1.0

    def test_duplicate_documents_count_once(self) -> None:
        """同一文档在窗口里出现多次只算一次。

        **为什么**：同一个文档切出多个切片都命中，是**好事**
        （说明该文档内容多），但按位置算会重复计数。
        """
        result = evaluate_case(self._case([1, 2]), [1, 1, 1, 2])

        assert result.recall[5] == 1.0

    def test_no_relevant_documents_is_noop(self) -> None:
        """没有标注时不算分（这类用例不该出现在评测集里）。"""
        result = evaluate_case(self._case([]), [1, 2])

        assert result.recall[5] == 0.0
        assert result.hit is False


class TestMrr:
    """MRR 的计算。"""

    def _case(self, relevant: list[int]) -> RetrievalCase:
        """造一个用例。

        Args:
            relevant: 相关文档 id。

        Returns:
            用例。
        """
        return RetrievalCase(id="c1", query="q", relevant_document_ids=relevant)

    def test_first_rank_recorded(self) -> None:
        """第一条相关结果的排名。"""
        result = evaluate_case(self._case([3]), [1, 2, 3])

        assert result.first_relevant_rank == 3

    def test_mrr_is_reciprocal(self) -> None:
        """MRR 取倒数排名。"""
        results = [
            evaluate_case(self._case([1]), [1]),
            evaluate_case(self._case([2]), [1, 2]),
        ]
        summary = summarize(results)

        # (1/1 + 1/2) / 2 = 0.75
        assert abs(summary.mrr - 0.75) < 1e-9

    def test_miss_contributes_zero(self) -> None:
        """没命中的用例对 MRR 贡献 0（而不是被跳过）。

        **为什么要贡献 0 而不是跳过**：跳过会让 MRR 虚高 ——
        「捞不到」是最严重的失败，不能从分母里抹掉。
        """
        results = [
            evaluate_case(self._case([1]), [1]),
            evaluate_case(self._case([9]), [1, 2]),
        ]
        summary = summarize(results)

        assert abs(summary.mrr - 0.5) < 1e-9

    def test_empty_results_gives_zero(self) -> None:
        """空结果集 MRR 为 0（不是除零）。"""
        summary = summarize([])

        assert summary.mrr == 0.0
        assert summary.hit_rate == 0.0


class TestSummary:
    """汇总。"""

    def test_hit_rate(self) -> None:
        """命中率。"""
        cases = [
            RetrievalCase(id="a", query="q", relevant_document_ids=[1]),
            RetrievalCase(id="b", query="q", relevant_document_ids=[2]),
        ]
        results = [
            evaluate_case(cases[0], [1]),
            evaluate_case(cases[1], [3]),
        ]
        summary = summarize(results)

        assert summary.hit_rate == 0.5
        assert summary.hit_count == 1

    def test_to_dict_has_both_recalls(self) -> None:
        """序列化里两种 Recall 都在。"""
        case = RetrievalCase(id="a", query="q", relevant_document_ids=[1, 2])
        summary = summarize([evaluate_case(case, [1])])

        payload = summary.to_dict()

        assert "recall@5" in payload["recall"]
        assert "any_recall@5" in payload["any_recall"]
        assert "mrr" in payload


class TestDataset:
    """标注集本身的有效性。"""

    def test_dataset_loads(self) -> None:
        """标注集能加载且非空。"""
        cases = load_dataset()

        assert cases
        assert all(case.query for case in cases)

    def test_all_cases_have_relevant_documents(self) -> None:
        """每条用例都标了相关文档。

        **为什么重要**：没标注的用例算不出任何指标 ——
        它在评测集里是「噪音」，会让「用例数」虚高而指标不变。
        """
        for case in load_dataset():
            assert case.relevant_document_ids, f"{case.id} 没标相关文档"

    def test_case_ids_are_unique(self) -> None:
        """用例 id 不重复。"""
        ids = [case.id for case in load_dataset()]

        assert len(ids) == len(set(ids))

    def test_relevant_ids_exist_in_corpus(self) -> None:
        """标注的文档 id 在语料里真实存在。

        **为什么重要**：标了不存在的文档 id，指标会永远偏低 ——
        而原因（标注错了）跟「检索不准」完全无关。
        """
        from evals.rag.runner import CORPUS

        corpus_ids = {int(document["id"]) for document in CORPUS}
        for case in load_dataset():
            for document_id in case.relevant_document_ids:
                assert document_id in corpus_ids, (
                    f"{case.id} 标注的文档 id={document_id} 不在语料里"
                )

    def test_no_trivial_single_document_cases(self) -> None:
        """没有「候选集只剩一篇文档」的平凡用例。

        **为什么重要**：若每条用例都限定了单个库，候选集只有 1 篇 ——
        排序是**平凡的**（唯一候选必然排第一），
        Recall@1 恒为 1、MRR 恒为 1，指标**完全失去意义**。

        这个坑是实际踩过的：v1.0 的标注集每条都带 `space_ids`，
        跑出来「Recall@1=95%、MRR=1.0」看起来很美，
        实际上是因为根本没有竞争。
        """
        for case in load_dataset():
            assert not case.space_ids, (
                f"{case.id} 限定了文档库 —— 候选集只剩 1 篇时排序是平凡的，"
                "指标会虚高。要限定库请在语料里放进同库的多篇文档。"
            )


class TestEndToEnd:
    """跑一遍真实语料。"""

    def test_run_produces_sane_metrics(self) -> None:
        """整体指标在合理区间。

        **为什么要断言「区间」而不是「等于某个值」**：
        语料一改，指标就会变。钉死具体数值会让每次改语料
        都要改测试 —— 而那正是「测试在测数据而不是测行为」。

        这里断言的是**行为**：命中率够高、MRR 不为 0、
        两种 Recall 都在 [0, 1] 区间内。
        """
        from evals.rag.runner import run

        summary = run()

        assert summary.total > 0
        assert summary.hit_rate >= 0.8, f"命中率偏低：{summary.hit_rate:.2%}"
        assert summary.mrr >= 0.7, f"MRR 偏低：{summary.mrr:.4f}"
        for value in summary.recall.values():
            assert 0.0 <= value <= 1.0
        for value in summary.any_recall.values():
            assert 0.0 <= value <= 1.0

    def test_any_recall_is_at_least_full_recall(self) -> None:
        """「命中任一」的 Recall 不低于「全部相关」的 Recall。

        **为什么这是恒等式**：命中任一 ≥ 命中全部 ——
        捞到 1/2 时前者是 1、后者是 0.5。
        如果哪天出现反了，说明指标算错了。
        """
        from evals.rag.runner import run

        summary = run()

        for k in DEFAULT_KS:
            assert summary.any_recall[k] >= summary.recall[k] - 1e-9

    def test_evaluate_search_with_fake_searcher(self) -> None:
        """用假检索器跑评测 —— 证明评测链路与真实检索解耦。"""
        def _fake_search(query: str, *, space_ids: list[int] | None = None, top_k: int = 10):
            """固定返回文档 1。

            Args:
                query: 查询串。
                space_ids: 限定的库。
                top_k: 返回条数。

            Returns:
                假结果。
            """
            class _Chunk:
                document_id = 1

            class _Result:
                chunks = [_Chunk()]

            return _Result()

        case = RetrievalCase(id="x", query="q", relevant_document_ids=[1])
        summary = evaluate_search([case], _fake_search)

        assert summary.hit_rate == 1.0
        assert summary.mrr == 1.0

    def test_dataset_file_is_valid_json(self) -> None:
        """标注集文件是合法 JSON（带 BOM 也能读）。"""
        from evals.rag.metrics import DATASET_PATH

        raw = json.loads(DATASET_PATH.read_text(encoding="utf-8-sig"))

        assert "cases" in raw
        assert len(raw["cases"]) > 0
