"""索引同步后台任务测试（自愈）。

**自愈是 M2 的核心价值主张**：索引是派生数据，丢了必须能自己恢复。
因此这里重点测「三种触发方式各自能发现并修复过期索引」。

**用假客户端而不是 mock 框架**：这里的交互是「几次 HTTP 调用 + 状态断言」，
手写一个假客户端比 mock 框架更直观，也少一层间接。
"""

from __future__ import annotations

from typing import Any

import pytest

from app.retrieval.searcher import RetrievedChunk
from app.retrieval.service import RetrievalService
from app.retrieval.sync import MAX_REBUILD_PER_ROUND, IndexSyncWorker


class FakeClient:
    """假 per_doc 客户端。

    Attributes:
        stale: 待返回的过期文档 id 列表。
        documents: 文档 id 到正文的映射。
        written: 写入切片的调用记录。
        deleted: 删除切片的调用记录。
        fail: 是否让所有调用抛错。
    """

    def __init__(self) -> None:
        """初始化假客户端。"""
        self.stale: list[int] = []
        self.documents: dict[int, str] = {}
        self.written: list[dict[str, Any]] = []
        self.deleted: list[list[int]] = []
        self.fail = False

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """模拟 GET。

        Args:
            path: 路径。
            params: 查询参数。

        Returns:
            模拟响应。

        Raises:
            RuntimeError: 设置了 ``fail`` 时。
        """
        if self.fail:
            raise RuntimeError("模拟故障")
        if path.endswith("/stale"):
            return {"document_ids": list(self.stale), "total": len(self.stale)}
        if "/document/" in path:
            document_id = int(path.rsplit("/", 1)[-1])
            markdown = self.documents.get(document_id, "")
            return {
                "document_id": document_id,
                "space_id": 1,
                "markdown": markdown,
                "source_hash": _hash(markdown),
            }
        if path.endswith("/embeddings"):
            return {"records": [], "next_after_chunk_id": 0}
        return {}

    def post_json(self, path: str, json_body: dict[str, Any] | None = None) -> Any:
        """模拟 POST。

        Args:
            path: 路径。
            json_body: 请求体。

        Returns:
            模拟响应。

        Raises:
            RuntimeError: 设置了 ``fail`` 时。
        """
        if self.fail:
            raise RuntimeError("模拟故障")
        body = json_body or {}
        if path.endswith("/index/document"):
            self.written.append(body)
            return {"chunk_count": len(body.get("chunks", []))}
        if path.endswith("/index/delete"):
            self.deleted.append(list(body.get("document_ids", [])))
            return {"chunk_count": len(body.get("document_ids", []))}
        return {}

    def with_timeout(self, timeout: int) -> FakeClient:
        """兼容真实客户端的接口。

        Args:
            timeout: 超时秒数。

        Returns:
            自身。
        """
        return self


def _hash(markdown: str) -> str:
    """计算正文哈希。

    Args:
        markdown: 正文。

    Returns:
        哈希。
    """
    from app.retrieval.service import content_hash

    return content_hash(markdown)


def _make_service(client: FakeClient) -> RetrievalService:
    """构造使用假客户端的检索服务。

    Args:
        client: 假客户端。

    Returns:
        检索服务实例。
    """
    service = RetrievalService(client=client)  # type: ignore[arg-type]
    service.retrieval_config = lambda force=False: {  # type: ignore[method-assign]
        "enable_vector": False,
        "chunk_strategy": "fixed",
        "chunk_size": 200,
    }
    service.embedder = lambda force=False: None  # type: ignore[method-assign]
    return service


class TestSyncOnce:
    """单轮同步。"""

    def test_no_stale_documents(self) -> None:
        """没有过期文档时不做事。"""
        client = FakeClient()
        service = _make_service(client)
        worker = IndexSyncWorker(service)

        assert worker.sync_once() == 0
        assert client.written == []

    def test_rebuilds_stale_document(self) -> None:
        """过期文档被重建。"""
        client = FakeClient()
        client.stale = [10]
        client.documents[10] = "# 标题\n\n正文内容"
        service = _make_service(client)
        worker = IndexSyncWorker(service)

        assert worker.sync_once() == 1
        assert len(client.written) == 1
        assert client.written[0]["document_id"] == 10
        assert client.written[0]["chunks"]

    def test_rebuild_writes_correct_hash(self) -> None:
        """重建时写入的哈希与正文一致。"""
        client = FakeClient()
        client.stale = [10]
        client.documents[10] = "正文内容"
        service = _make_service(client)
        worker = IndexSyncWorker(service)

        worker.sync_once()

        assert client.written[0]["source_hash"] == _hash("正文内容")

    def test_failure_does_not_stop_others(self) -> None:
        """一篇失败不影响其余文档。"""
        client = FakeClient()
        client.stale = [10, 20]
        client.documents[10] = "正文一"
        client.documents[20] = "正文二"
        service = _make_service(client)

        # 让第一篇的读取抛错
        original = client.get_json

        def flaky(path: str, params: dict[str, Any] | None = None) -> Any:
            if "/document/" in path and path.endswith("/10"):
                raise RuntimeError("模拟故障")
            return original(path, params)

        client.get_json = flaky  # type: ignore[method-assign]
        worker = IndexSyncWorker(service)

        assert worker.sync_once() == 1
        assert client.written[0]["document_id"] == 20

    def test_caps_rebuilds_per_round(self) -> None:
        """单轮重建数量有上限。

        防止一次性重建上千篇文档把服务拖垮 —— 剩下的留给下一轮。
        """
        client = FakeClient()
        client.stale = list(range(1, MAX_REBUILD_PER_ROUND + 50))
        for document_id in client.stale:
            client.documents[document_id] = "正文"
        service = _make_service(client)
        worker = IndexSyncWorker(service)

        assert worker.sync_once() == MAX_REBUILD_PER_ROUND
        assert len(client.written) == MAX_REBUILD_PER_ROUND


class TestStartupCheck:
    """启动校验。"""

    def test_reports_stats(self) -> None:
        """返回统计结构。"""
        client = FakeClient()
        service = _make_service(client)
        worker = IndexSyncWorker(service)

        result = worker.startup_check()

        assert result["ok"] is True
        assert result["stale"] == 0
        assert result["chunks"] == 0

    def test_reports_stale_count(self) -> None:
        """报出过期文档数。"""
        client = FakeClient()
        client.stale = [1, 2, 3]
        service = _make_service(client)
        worker = IndexSyncWorker(service)

        result = worker.startup_check()

        assert result["stale"] == 3

    def test_survives_backend_failure(self) -> None:
        """后端故障时校验不抛错。

        **启动校验失败不该阻止服务启动** —— per_doc 挂了，
        agent 仍要起来（哪怕检索能力退化）。
        """
        client = FakeClient()
        client.fail = True
        service = _make_service(client)
        worker = IndexSyncWorker(service)

        result = worker.startup_check()

        assert result["ok"] is False


class TestWorkerLifecycle:
    """后台任务的生命周期。"""

    def test_start_is_idempotent(self) -> None:
        """重复启动不会起两个线程。"""
        client = FakeClient()
        service = _make_service(client)
        worker = IndexSyncWorker(service, interval=3600)

        worker.start()
        worker.start()
        worker.stop()

    def test_stop_joins_thread(self) -> None:
        """停止后线程结束。"""
        client = FakeClient()
        service = _make_service(client)
        worker = IndexSyncWorker(service, interval=3600)

        worker.start()
        worker.stop()

        assert worker._thread is None  # noqa: SLF001 - 内部状态断言


class TestChunkMetaCache:
    """切片元信息缓存。"""

    def test_cache_and_lookup(self) -> None:
        """缓存后能查到空间归属。"""
        client = FakeClient()
        service = _make_service(client)
        service.cache_chunk_meta(
            [
                RetrievedChunk(
                    chunk_id=1,
                    document_id=10,
                    space_id=99,
                    ordinal=0,
                    heading_path="标题",
                    content="内容",
                    token_count=2,
                    source_hash="hash",
                )
            ]
        )

        assert service._space_of(1) == 99  # noqa: SLF001 - 内部状态断言

    def test_unknown_chunk_returns_minus_one(self) -> None:
        """未知切片返回 -1。"""
        client = FakeClient()
        service = _make_service(client)

        assert service._space_of(999) == -1  # noqa: SLF001 - 内部状态断言


class TestIndexDocument:
    """索引写入。"""

    def test_empty_markdown_clears_old_chunks(self) -> None:
        """正文为空时清掉旧切片。

        否则「文档被清空」这个动作不会体现在索引里，
        用户搜到的还是旧内容。
        """
        client = FakeClient()
        service = _make_service(client)

        count = service.index_document(document_id=10, space_id=1, markdown="")

        assert count == 0
        assert client.deleted == [[10]]

    def test_writes_chunks(self) -> None:
        """写入切片。"""
        client = FakeClient()
        service = _make_service(client)

        count = service.index_document(
            document_id=10, space_id=1, markdown="# 标题\n\n正文内容"
        )

        assert count == 1
        assert client.written[0]["document_id"] == 10
        assert client.written[0]["space_id"] == 1

    def test_backend_failure_returns_zero(self) -> None:
        """后端故障时返回 0（不抛错）。"""
        client = FakeClient()
        client.fail = True
        service = _make_service(client)

        assert service.index_document(document_id=10, space_id=1, markdown="正文") == 0


@pytest.mark.parametrize("markdown", ["", "   ", "\n\n\n"])
def test_build_chunks_of_blank(markdown: str) -> None:
    """空白正文切不出切片。

    Args:
        markdown: 正文。
    """
    client = FakeClient()
    service = _make_service(client)

    assert service.build_chunks(markdown, document_id=1, space_id=1) == []
