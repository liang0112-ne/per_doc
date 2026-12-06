"""混合检索测试（RRF 融合、向量索引、检索服务编排）。

**为什么测 RRF 而不是测「最终排序」**：融合算法最容易出错的不是排序，
是**两路的贡献权重**。直接断言「A 在 B 前面」无法区分
「RRF 权重算错了」与「恰好排序对了」。因此这里直接断言**分数**。
"""

from __future__ import annotations

import base64
import struct

import pytest

from app.retrieval.searcher import (
    DEFAULT_RRF_K,
    RetrievedChunk,
    SearchResult,
    VectorIndex,
    cosine_similarity,
    rrf_fuse,
)


class TestRRFFusion:
    """RRF 融合。"""

    def test_empty_inputs(self) -> None:
        """两路都空时结果为空。"""
        assert rrf_fuse([], []) == []

    def test_single_keyword_result(self) -> None:
        """只有关键词路时结果保留。"""
        result = rrf_fuse([(1, -1.0)], [])

        assert len(result) == 1
        assert result[0][0] == 1

    def test_both_agree_on_top(self) -> None:
        """两路都把 A 排第一时，A 得分最高。"""
        result = rrf_fuse([(1, -1.0), (2, -2.0)], [(1, 0.9), (2, 0.8)])

        assert result[0][0] == 1

    def test_agreement_beats_single_vote(self) -> None:
        """两路都认可的排在只有一路认可的前面。

        这是 RRF 的核心价值：单路的偶然高分不该压过两路的共识。
        """
        # 关键词路：1 排第一、2 排第二
        # 向量路：2 排第一、3 排第二（1 完全不出现）
        result = rrf_fuse([(1, -1.0), (2, -2.0)], [(2, 0.9), (3, 0.8)])

        scores = dict(result)
        assert scores[2] > scores[1]
        assert scores[2] > scores[3]

    def test_score_formula(self) -> None:
        """分数等于两路排名贡献之和。"""
        k = DEFAULT_RRF_K
        result = rrf_fuse([(1, -1.0)], [(1, 0.9)])

        expected = 1.0 / (k + 1) + 1.0 / (k + 1)
        assert result[0][1] == pytest.approx(expected)

    def test_score_is_sorted_descending(self) -> None:
        """结果按分数降序。"""
        result = rrf_fuse([(1, -1.0), (2, -2.0), (3, -3.0)], [(2, 0.9)])

        scores = [score for _, score in result]
        assert scores == sorted(scores, reverse=True)

    def test_larger_k_flattens_difference(self) -> None:
        """k 越大，头尾的**相对差距**越小。

        贡献是 ``1 / (k + rank)``：k 大时所有排名的贡献都趋近于 0，
        头尾的比值趋近 1 —— 融合结果对「排第几」更不敏感。
        """
        small = dict(rrf_fuse([(1, -1.0), (2, -2.0)], [], k=1))
        large = dict(rrf_fuse([(1, -1.0), (2, -2.0)], [], k=1000))

        small_ratio = small[1] / small[2]
        large_ratio = large[1] / large[2]

        assert large_ratio < small_ratio
        assert large_ratio == pytest.approx(1.0, abs=0.01)

    def test_scores_are_scale_independent(self) -> None:
        """分值尺度不影响结果。

        BM25 是负数、余弦是 0~1 —— RRF 只看排名，
        换成任何分值都一样。
        """
        a = rrf_fuse([(1, -100.0), (2, -0.001)], [(2, 0.0), (1, 1.0)])
        b = rrf_fuse([(1, -1.0), (2, -9999.0)], [(2, 0.5), (1, 0.99)])

        assert [item[0] for item in a] == [item[0] for item in b]


class TestCosineSimilarity:
    """余弦相似度。"""

    def test_identical_vectors(self) -> None:
        """相同向量相似度为 1。"""
        assert cosine_similarity([1.0, 2.0], [1.0, 2.0]) == pytest.approx(1.0)

    def test_orthogonal_vectors(self) -> None:
        """正交向量相似度为 0。"""
        assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)

    def test_opposite_vectors(self) -> None:
        """相反向量相似度为 -1。"""
        assert cosine_similarity([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)

    def test_dimension_mismatch(self) -> None:
        """维度不匹配返回 0。"""
        assert cosine_similarity([1.0], [1.0, 2.0]) == 0.0

    def test_zero_vector(self) -> None:
        """零向量返回 0。"""
        assert cosine_similarity([0.0, 0.0], [1.0, 1.0]) == 0.0

    def test_empty_vector(self) -> None:
        """空向量返回 0。"""
        assert cosine_similarity([], [1.0]) == 0.0


class TestVectorIndex:
    """内存向量索引。"""

    def test_empty_index(self) -> None:
        """空索引的大小与维度。"""
        index = VectorIndex()

        assert index.size == 0
        assert index.dim == 0

    def test_add_vectors(self) -> None:
        """加入向量后计数正确。"""
        index = VectorIndex()
        index.add(1, [1.0, 0.0])
        index.add(2, [0.0, 1.0])

        assert index.size == 2
        assert index.dim == 2

    def test_reject_dimension_mismatch(self) -> None:
        """维度不一致的向量被拒。"""
        index = VectorIndex()
        index.add(1, [1.0, 0.0])

        assert index.add(2, [1.0, 0.0, 0.0]) is False
        assert index.size == 1

    def test_reject_empty_vector(self) -> None:
        """空向量被拒。"""
        index = VectorIndex()

        assert index.add(1, []) is False

    def test_clear(self) -> None:
        """清空索引。"""
        index = VectorIndex()
        index.add(1, [1.0, 0.0])
        index.clear()

        assert index.size == 0

    def test_search_returns_sorted_results(self) -> None:
        """检索结果按相似度降序。"""
        index = VectorIndex()
        index.add(1, [1.0, 0.0])
        index.add(2, [0.9, 0.1])
        index.add(3, [0.0, 1.0])

        results = index.search([1.0, 0.0], top_k=3)

        assert len(results) == 3
        assert results[0][0] == 1
        scores = [score for _, score in results]
        assert scores == sorted(scores, reverse=True)

    def test_search_respects_top_k(self) -> None:
        """top_k 生效。"""
        index = VectorIndex()
        for item in range(10):
            index.add(item, [1.0, float(item)])

        assert len(index.search([1.0, 0.0], top_k=3)) == 3

    def test_search_on_empty_index(self) -> None:
        """空索引检索返回空列表。"""
        assert VectorIndex().search([1.0, 0.0]) == []

    def test_search_with_mismatched_query_dim(self) -> None:
        """查询向量维度不符时返回空列表。"""
        index = VectorIndex()
        index.add(1, [1.0, 0.0])

        assert index.search([1.0, 0.0, 0.0]) == []


class TestSearchResult:
    """检索结果结构。"""

    def test_defaults(self) -> None:
        """默认值合理。"""
        result = SearchResult()

        assert result.chunks == []
        assert result.used_vector is False
        assert result.used_keyword is False
        assert result.degraded is False

    def test_chunk_defaults(self) -> None:
        """切片默认值合理。"""
        chunk = RetrievedChunk(
            chunk_id=1,
            document_id=2,
            space_id=3,
            ordinal=0,
            heading_path="标题",
            content="内容",
            token_count=5,
            source_hash="hash",
        )

        assert chunk.bm25_score == 0.0
        assert chunk.vector_score == 0.0
        assert chunk.fused_score == 0.0
        assert chunk.stale is False


class TestVectorEncoding:
    """向量编解码。"""

    def test_round_trip(self) -> None:
        """编码后能原样解码。"""
        original = [0.5, -0.25, 1.0]
        raw = struct.pack("<3f", *original)
        decoded = list(struct.unpack("<3f", raw))

        assert decoded == pytest.approx(original)

    def test_base64_round_trip(self) -> None:
        """base64 往返。"""
        original = [0.5, -0.25, 1.0]
        raw = base64.b64encode(struct.pack("<3f", *original)).decode()
        decoded = list(struct.unpack("<3f", base64.b64decode(raw)))

        assert decoded == pytest.approx(original)

    def test_invalid_base64_returns_empty(self) -> None:
        """非法 base64 返回空列表。"""
        from app.retrieval.service import vector_from_base64

        assert vector_from_base64("不是 base64!") == []


class TestRetrievalServiceHelpers:
    """检索服务的纯函数部分。"""

    def test_content_hash_is_stable(self) -> None:
        """同样的正文哈希相同。"""
        from app.retrieval.service import content_hash

        assert content_hash("内容") == content_hash("内容")

    def test_content_hash_differs(self) -> None:
        """内容不同哈希不同。"""
        from app.retrieval.service import content_hash

        assert content_hash("内容") != content_hash("别的")

    def test_content_hash_of_empty(self) -> None:
        """空正文哈希为空串。"""
        from app.retrieval.service import content_hash

        assert content_hash("") == ""
        assert content_hash(None) == ""

    def test_content_hash_matches_backend(self) -> None:
        """与 per_doc 侧的口径一致（sha256 of utf-8）。"""
        import hashlib

        from app.retrieval.service import content_hash

        expected = hashlib.sha256("测试内容".encode()).hexdigest()
        assert content_hash("测试内容") == expected


class TestVectorSerialization:
    """向量序列化辅助。"""

    def test_vector_to_base64(self) -> None:
        """编码成 base64 文本。"""
        from app.retrieval.service import vector_to_base64

        encoded = vector_to_base64([1.0, 2.0])
        decoded = base64.b64decode(encoded)

        assert list(struct.unpack("<2f", decoded)) == pytest.approx([1.0, 2.0])

    def test_empty_vector(self) -> None:
        """空向量编码为空字节串。"""
        from app.retrieval.service import vector_to_base64

        assert base64.b64decode(vector_to_base64([])) == b""


class TestEmbeddingProviderFallbacks:
    """嵌入提供方的降级行为。"""

    def test_unknown_embedding_provider_falls_back(self) -> None:
        """未知的嵌入提供方退回本地。"""
        from app.retrieval.embedding import build_provider

        provider = build_provider({"embedding_provider": "no-such-provider"})
        assert provider is not None
        assert provider.name == "local"

    def test_incomplete_openai_config_falls_back(self) -> None:
        """配置不全时退回本地提供方。"""
        from app.retrieval.embedding import build_provider

        provider = build_provider({"embedding_provider": "openai_compat", "embedding_base_url": ""})
        assert provider is not None
        assert provider.name == "local"

    def test_openai_compat_provider_built(self) -> None:
        """配置齐全时构造 API 提供方。"""
        from app.retrieval.embedding import build_provider

        provider = build_provider(
            {
                "embedding_provider": "openai_compat",
                "embedding_base_url": "https://example.com/v1",
                "embedding_api_key": "key",
                "embedding_model": "bge",
            }
        )
        assert provider is not None
        assert provider.name == "openai_compat"

    def test_local_provider_name(self) -> None:
        """本地提供方的模型名可读。"""
        from app.retrieval.embedding import LocalEmbeddingProvider

        assert LocalEmbeddingProvider().model_name

    def test_embedding_of_empty_list(self) -> None:
        """空列表不请求模型。"""
        from app.retrieval.embedding import LocalEmbeddingProvider

        assert LocalEmbeddingProvider().embed([]) == []


class TestServiceDegradation:
    """检索服务在依赖缺失时的行为。

    **这些是「降级而非崩溃」的场景**：per_doc 服务没起来、
    向量模型没装 —— 检索都要能退化成「返回空结果」而不是抛异常，
    否则一个后台故障会变成用户可见的 500。
    """

    def test_search_with_blank_query(self) -> None:
        """空查询返回空结果。"""
        from app.retrieval.service import RetrievalService

        service = RetrievalService()
        service.retrieval_config = lambda force=False: {}  # type: ignore[method-assign]

        result = service.search("   ")
        assert result.chunks == []

    def test_search_degrades_without_backend(self) -> None:
        """后端不可用时降级（不抛错）。"""
        from app.retrieval.service import RetrievalService

        service = RetrievalService()
        service.retrieval_config = lambda force=False: {"enable_vector": True}  # type: ignore[method-assign]

        result = service.search("查询")
        assert result.chunks == []
        assert result.degraded is True

    def test_stale_documents_propagates_backend_failure(self) -> None:
        """后端不可用时抛错（而不是静默返回空列表）。

        **为什么要抛错**：调用方（同步任务）必须能区分
        「没有过期文档」与「不知道有没有过期」。静默返回空列表会让
        同步任务认为一切正常，把本该重建的文档永远跳过。
        """
        from app.core.exceptions import UpstreamError
        from app.retrieval.service import RetrievalService

        with pytest.raises(UpstreamError):
            RetrievalService().stale_documents()

    def test_reindex_document_propagates_backend_failure(self) -> None:
        """后端不可用时重建抛错。

        同上：静默返回 0 会让同步任务把失败当成成功。
        """
        from app.core.exceptions import UpstreamError
        from app.retrieval.service import RetrievalService

        with pytest.raises(UpstreamError):
            RetrievalService().reindex_document(1)
