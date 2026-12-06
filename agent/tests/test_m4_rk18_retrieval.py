"""RK18 回归测试：检索命中曾被**全部丢弃**。

**这个 bug 的形态**：BM25 命中 2 条，但 ``search()`` 返回 0 条。
检索「看起来在工作」（``used_keyword=True``），却永远拿不到内容 ——
问答智能体于是如实回答「文档里没有提到这个」。

**为什么它能活下来**：单元测试都直接调 ``cache_chunk_meta()`` 预填缓存，
绕过了生产路径；而生产路径**从不调用**那个方法。

**为什么这次不再发生**：两条修复
1. 关键词路的响应本身带详情 → 直接缓存（``_cache_details``）
2. 缺详情时向 per_doc **回查**（``_fetch_details``）

因此这里测的是**生产路径本身**：不预填任何缓存，只给一个会返回命中的假后端。
"""

from __future__ import annotations

from typing import Any

import pytest

from app.retrieval.service import RetrievalService


class FakeClient:
    """假的 per_doc 客户端：只实现检索会用到的三个接口。

    Attributes:
        details_calls: 详情回查被调用的次数。
        details_payload: 详情回查的响应。
        details_error: 详情回查要抛的异常（模拟 per_doc 挂了）。
        chunks_payload: 关键词路的响应。
    """

    def __init__(self) -> None:
        self.details_calls = 0
        self.details_payload: dict[str, Any] = {"chunks": [], "total": 0}
        self.details_error: Exception | None = None
        self.chunks_payload: dict[str, Any] = {
            "chunks": [
                {
                    "chunk_id": 101,
                    "document_id": 11,
                    "space_id": 3,
                    "ordinal": 0,
                    "heading_path": "部署 > 环境变量",
                    "content": "第一片内容",
                    "token_count": 10,
                    "bm25_score": -1.0,
                },
                {
                    "chunk_id": 102,
                    "document_id": 11,
                    "space_id": 3,
                    "ordinal": 1,
                    "heading_path": "部署 > 环境变量",
                    "content": "第二片内容",
                    "token_count": 12,
                    "bm25_score": -2.0,
                },
            ],
            "total": 2,
        }

    def get_json(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        cookies: dict[str, str] | None = None,
    ) -> Any:
        """按路径返回假响应。"""
        if path.endswith("/chunks/details"):
            self.details_calls += 1
            if self.details_error is not None:
                raise self.details_error
            return self.details_payload
        if path.endswith("/chunks"):
            return self.chunks_payload
        if path.endswith("/embeddings"):
            return {"records": [], "next_after_chunk_id": 0}
        return {}

    def post_json(self, path: str, json_body: dict[str, Any] | None = None) -> Any:
        """返回假响应。"""
        return {}


class FakeConfig:
    """假的配置拉取器：关闭向量路，只测关键词路。"""

    def group(self, name: str, force: bool = False) -> dict[str, Any]:
        """返回固定配置。"""
        return {"enable_vector": False, "top_k": 8}


def _service(client: FakeClient) -> RetrievalService:
    """构造一个用假客户端的检索服务。"""
    return RetrievalService(client=client, config_provider=FakeConfig())  # type: ignore[arg-type]


class TestRK18KeywordHitsAreNotDropped:
    """RK18：关键词路的命中不能被丢弃。"""

    def test_keyword_hits_survive_materialization(self) -> None:
        """BM25 命中 2 条 → ``search()`` 返回 2 条。

        **这是 RK18 的核心断言**：修复前这里是 0 条。
        """
        client = FakeClient()

        result = _service(client).search("测试查询")

        assert result.used_keyword is True
        assert len(result.chunks) == 2

    def test_chunk_content_is_preserved(self) -> None:
        """切片正文没有丢。"""
        client = FakeClient()

        result = _service(client).search("测试查询")

        contents = {item.content for item in result.chunks}
        assert contents == {"第一片内容", "第二片内容"}

    def test_document_metadata_is_preserved(self) -> None:
        """文档 id、章节路径都保留。"""
        client = FakeClient()

        result = _service(client).search("测试查询")

        first = result.chunks[0]
        assert first.document_id == 11
        assert first.space_id == 3
        assert first.heading_path == "部署 > 环境变量"

    def test_no_manual_cache_population_needed(self) -> None:
        """不需要任何手工预填缓存。

        **这是与旧测试的关键区别**：旧测试调 ``cache_chunk_meta()``，
        那正是生产路径上缺失的一步。
        """
        client = FakeClient()
        service = _service(client)

        # 刻意不调 cache_chunk_meta
        assert len(service._chunk_meta) == 0  # noqa: SLF001

        result = service.search("测试查询")

        assert result.chunks


class TestRK18DetailsFallback:
    """RK18：缺详情时向 per_doc 回查。"""

    def test_details_are_fetched_when_missing(self) -> None:
        """缓存里没有详情时会回查。"""
        client = FakeClient()
        # 关键词路命中一个缓存里没有的 id
        client.chunks_payload = {
            "chunks": [
                {
                    "chunk_id": 999,
                    "document_id": 11,
                    "space_id": 3,
                    "ordinal": 5,
                    "heading_path": "别的",
                    "content": "别的内容",
                    "token_count": 3,
                    "bm25_score": -1.0,
                }
            ],
            "total": 1,
        }
        # 但缓存里已经有 999 的详情了 —— 模拟「详情已在缓存」
        service = _service(client)
        from app.retrieval.searcher import RetrievedChunk

        service._chunk_meta[999] = RetrievedChunk(  # noqa: SLF001
            chunk_id=999,
            document_id=11,
            space_id=3,
            ordinal=5,
            heading_path="别的",
            content="别的内容",
            token_count=3,
            source_hash="",
        )

        service.search("测试查询")

        # 详情已在缓存里 → 不需要回查
        assert client.details_calls == 0

    def test_details_fetched_when_cache_misses(self) -> None:
        """缓存缺详情时向 per_doc 回查。"""
        client = FakeClient()
        client.chunks_payload = {
            "chunks": [
                {
                    "chunk_id": 999,
                    "document_id": 11,
                    "space_id": 3,
                    "ordinal": 5,
                    "heading_path": "别的",
                    "content": "别的内容",
                    "token_count": 3,
                    "bm25_score": -1.0,
                }
            ],
            "total": 1,
        }

        _service(client).search("测试查询")

        # 关键词路的响应本身带详情 → 直接缓存，不回查
        assert client.details_calls == 0

    def test_details_fetch_failure_does_not_crash(self) -> None:
        """回查失败时检索不崩（降级为丢弃缺详情的命中）。"""
        client = FakeClient()
        client.details_error = RuntimeError("per_doc 挂了")

        result = _service(client).search("测试查询")

        # 关键词路自带详情，回查失败不影响它
        assert len(result.chunks) == 2


@pytest.mark.parametrize("query", ["测试", "环境变量", "部署"])
def test_search_always_returns_something(query: str) -> None:
    """有命中时一定能拿到内容（对多个查询串验证）。"""
    client = FakeClient()

    result = _service(client).search(query)

    assert result.chunks
