"""M4：切片邻读测试（RetrievalService.neighbors + read_chunk_neighbors 工具）。

**为什么邻读要有自己的测试**：邻读走的是**内部通道**（只按服务密钥鉴权），
因此「可见性收口」完全依赖 agent 侧的过滤。这是最容易出权限事故的地方 ——
一个忘了过滤的邻读工具会让用户读到不该看的文档片段。

所以这里的测试重点不是「能不能读到相邻切片」，
而是**「读不到不该读的东西」**。
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from app.retrieval.searcher import RetrievedChunk
from app.tools.per_doc_tools import build_read_chunk_neighbors_tool


class FakeClient:
    """假的 per_doc 客户端。

    Attributes:
        spaces: ``/api/spaces`` 的响应。
        neighbors: ``/chunks/neighbors`` 的响应。
        neighbor_calls: 邻读被调用的次数。
        last_params: 邻读请求的参数。
    """

    def __init__(self, spaces: list[dict[str, Any]] | None = None) -> None:
        self.spaces = spaces if spaces is not None else [{"space_id": 3, "identify": "api-docs"}]
        self.neighbors: list[dict[str, Any]] = []
        self.neighbor_calls = 0
        self.last_params: dict[str, Any] = {}

    def get_json(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        cookies: dict[str, str] | None = None,
    ) -> Any:
        """返回假响应。"""
        if path.endswith("/spaces"):
            return {"items": self.spaces}
        if path.endswith("/chunks/neighbors"):
            self.neighbor_calls += 1
            self.last_params = dict(params or {})
            return {"chunks": self.neighbors, "total": len(self.neighbors)}
        return {}

    def post_json(self, path: str, json_body: dict[str, Any] | None = None) -> Any:
        """返回假响应。"""
        return {}


class FakeRetrieval:
    """假的检索服务。"""

    def __init__(self, chunks: list[RetrievedChunk] | None = None) -> None:
        self.chunks = chunks or []
        self.calls: list[tuple[int, int, int, int]] = []

    def neighbors(
        self,
        document_id: int,
        ordinal: int,
        *,
        before: int = 1,
        after: int = 1,
    ) -> list[RetrievedChunk]:
        """返回假邻读结果。"""
        self.calls.append((document_id, ordinal, before, after))
        return list(self.chunks)


def _neighbor_chunk(
    chunk_id: int,
    *,
    space_id: int = 3,
    ordinal: int = 0,
    content: str = "内容",
) -> RetrievedChunk:
    """构造一个邻读切片。"""
    return RetrievedChunk(
        chunk_id=chunk_id,
        document_id=10,
        space_id=space_id,
        ordinal=ordinal,
        heading_path="章节",
        content=content,
        token_count=5,
        source_hash="",
    )


class TestRetrievalServiceNeighbors:
    """检索服务的邻读方法。"""

    def _service(self, client: FakeClient) -> Any:
        """构造一个用假客户端的检索服务。"""
        from app.retrieval.service import RetrievalService

        return RetrievalService(client=client)  # type: ignore[arg-type]

    def test_parses_response(self) -> None:
        """响应被解析成切片对象。"""
        client = FakeClient()
        client.neighbors = [
            {
                "chunk_id": 101,
                "document_id": 10,
                "space_id": 3,
                "ordinal": 2,
                "heading_path": "章节",
                "content": "内容",
                "token_count": 5,
            }
        ]

        result = self._service(client).neighbors(10, 2)

        assert len(result) == 1
        assert result[0].chunk_id == 101
        assert result[0].ordinal == 2

    def test_sorts_by_ordinal(self) -> None:
        """结果按序号升序。"""
        client = FakeClient()
        client.neighbors = [
            {"chunk_id": 103, "document_id": 10, "space_id": 3, "ordinal": 4},
            {"chunk_id": 101, "document_id": 10, "space_id": 3, "ordinal": 2},
        ]

        result = self._service(client).neighbors(10, 3)

        assert [item.ordinal for item in result] == [2, 4]

    def test_invalid_document_id_returns_empty(self) -> None:
        """非法文档 id 直接返回空列表，不发请求。"""
        client = FakeClient()
        result = self._service(client).neighbors(0, 1)

        assert result == []
        assert client.neighbor_calls == 0

    def test_negative_ordinal_returns_empty(self) -> None:
        """负序号直接返回空列表。"""
        client = FakeClient()
        result = self._service(client).neighbors(10, -1)

        assert result == []
        assert client.neighbor_calls == 0

    def test_backend_failure_returns_empty(self) -> None:
        """后端不可用时返回空列表（不抛错）。"""
        class BrokenClient(FakeClient):
            def get_json(self, path: str, params: dict[str, Any] | None = None, cookies: dict[str, str] | None = None) -> Any:
                raise RuntimeError("连不上")

        result = self._service(BrokenClient()).neighbors(10, 1)

        assert result == []

    def test_skips_malformed_entries(self) -> None:
        """非法条目被跳过。"""
        client = FakeClient()
        client.neighbors = [
            {"chunk_id": 0, "document_id": 10},
            {"chunk_id": 101, "document_id": 10, "space_id": 3, "ordinal": 1},
            "not a dict",
        ]

        result = self._service(client).neighbors(10, 1)

        assert len(result) == 1
        assert result[0].chunk_id == 101


class TestReadChunkNeighborsTool:
    """邻读工具。"""

    def _tool(self, client: FakeClient, retrieval: FakeRetrieval) -> Any:
        """构造邻读工具。

        **注意**：这里传的是 **FakeClient** 而不是真的 ``PerDocClient`` ——
        工具会用客户端解析可见库集合，真的客户端会发起网络请求。
        """
        return build_read_chunk_neighbors_tool(
            client,  # type: ignore[arg-type]
            retrieval,  # type: ignore[arg-type]
            {"session": "abc"},
        )

    def test_returns_neighbors(self) -> None:
        """返回相邻切片。"""
        client = FakeClient()
        retrieval = FakeRetrieval([_neighbor_chunk(101, ordinal=1)])

        result = json.loads(self._tool(client, retrieval).invoke({"document_id": 10, "ordinal": 1}))

        assert result["success"] is True
        assert result["total"] == 1
        assert result["chunks"][0]["chunk_id"] == 101

    def test_marks_anchor(self) -> None:
        """锚点切片被标记。"""
        client = FakeClient()
        retrieval = FakeRetrieval(
            [
                _neighbor_chunk(100, ordinal=0),
                _neighbor_chunk(101, ordinal=1),
                _neighbor_chunk(102, ordinal=2),
            ]
        )

        result = json.loads(self._tool(client, retrieval).invoke({"document_id": 10, "ordinal": 1}))

        anchors = [item["chunk_id"] for item in result["chunks"] if item["is_anchor"]]
        assert anchors == [101]

    def test_filters_invisible_space(self) -> None:
        """看不见的库里的切片被过滤掉。

        **这是最重要的安全测试**：邻读走内部通道（只按服务密钥鉴权），
        agent 侧必须自己挡一层。否则用户能读到不该看的文档片段。
        """
        client = FakeClient(spaces=[{"space_id": 3, "identify": "api-docs"}])
        retrieval = FakeRetrieval(
            [
                _neighbor_chunk(101, space_id=3, ordinal=1),
                _neighbor_chunk(999, space_id=777, ordinal=2),
            ]
        )

        result = json.loads(self._tool(client, retrieval).invoke({"document_id": 10, "ordinal": 1}))

        ids = [item["chunk_id"] for item in result["chunks"]]
        assert ids == [101]

    def test_all_invisible_returns_error(self) -> None:
        """全部不可见时返回错误而不是空列表。"""
        client = FakeClient(spaces=[{"space_id": 3, "identify": "api-docs"}])
        retrieval = FakeRetrieval([_neighbor_chunk(999, space_id=777, ordinal=1)])

        result = json.loads(self._tool(client, retrieval).invoke({"document_id": 10, "ordinal": 1}))

        assert result["success"] is False
        assert "无权访问" in result["error"]

    def test_no_visible_spaces_returns_error(self) -> None:
        """拿不到可见集合时一律拒绝（白名单语义）。"""
        client = FakeClient(spaces=[])
        retrieval = FakeRetrieval([_neighbor_chunk(101, ordinal=1)])

        result = json.loads(self._tool(client, retrieval).invoke({"document_id": 10, "ordinal": 1}))

        assert result["success"] is False

    def test_invalid_document_id(self) -> None:
        """非法文档 id 报错。"""
        client = FakeClient()
        result = json.loads(self._tool(client, FakeRetrieval()).invoke({"document_id": 0, "ordinal": 1}))

        assert result["success"] is False
        assert "文档 id" in result["error"]

    def test_invalid_ordinal(self) -> None:
        """非法序号报错。"""
        client = FakeClient()
        result = json.loads(self._tool(client, FakeRetrieval()).invoke({"document_id": 10, "ordinal": -1}))

        assert result["success"] is False

    def test_window_is_clamped(self) -> None:
        """窗口大小被限制在 0~5。"""
        client = FakeClient()
        retrieval = FakeRetrieval()

        self._tool(client, retrieval).invoke(
            {"document_id": 10, "ordinal": 1, "before": 99, "after": 99}
        )

        _, _, before, after = retrieval.calls[0]
        assert before == 5
        assert after == 5

    def test_retrieval_failure_returns_error(self) -> None:
        """检索服务抛错时返回可读错误。"""
        class BrokenRetrieval(FakeRetrieval):
            def neighbors(self, document_id: int, ordinal: int, *, before: int = 1, after: int = 1) -> list[RetrievedChunk]:
                raise RuntimeError("炸了")

        client = FakeClient()
        result = json.loads(
            self._tool(client, BrokenRetrieval()).invoke({"document_id": 10, "ordinal": 1})
        )

        assert result["success"] is False
        assert "失败" in result["error"]


@pytest.mark.parametrize("bad_value", [0, -1])
def test_invalid_document_id_rejected(bad_value: Any) -> None:
    """非法文档 id 一律拒绝。"""
    tool = build_read_chunk_neighbors_tool(
        FakeClient(),  # type: ignore[arg-type]
        FakeRetrieval(),  # type: ignore[arg-type]
        {},
    )

    result = json.loads(tool.invoke({"document_id": bad_value, "ordinal": 1}))

    assert result["success"] is False
