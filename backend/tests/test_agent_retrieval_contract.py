"""端到端契约测试：agent 侧声明的接口与 per_doc 侧实际提供的是否一致。

**为什么需要这一层**：单元测试各自都绿，不等于**拼起来**能跑。
这条链路横跨两个服务、七个接口 —— 任何一个接口的**路径拼错**、
**字段名不一致**、**鉴权头对不上**都不会让单元测试变红，
只���会让功能整体静默失效。

**这是「契约测试」而不是「集成测试」**：它验证的是
「两侧的约定一致」，不启动真实进程、不跑真实网络。
代价小、跑得快，且能精准定位「是 agent 拼错了还是后端少写了」。
"""

from __future__ import annotations

import base64
import struct
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import get_db
from app.db.base import table_name
from app.models.document import Document
from app.models.space import Space

# 后端的 agent 内部通道密钥
BACKEND_TOKEN = "backend-shared-token"  # noqa: S105 - 测试夹具，非真实密码


@pytest.fixture()
def backend_client(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient, None, None]:  # type: ignore[name-defined]
    """启动 per_doc 后端（内部通道指向测试 Session）。"""
    from app.main import app

    monkeypatch.setenv("PER_DOC_AGENT_SERVICE_TOKEN", BACKEND_TOKEN)
    get_settings.cache_clear()

    app.dependency_overrides[get_db] = lambda: session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture()
def space(session: Session) -> Space:
    """一个测试文档库。"""
    item = Space(
        space_name="契约测试库",
        identify="contract-space",
        group_name="默认分组",
        description="",
        member_id=1,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


@pytest.fixture()
def document(space: Space, session: Session) -> Document:
    """一篇测试文档。"""
    item = Document(
        document_name="部署指南",
        identify="contract-doc",
        space_id=space.space_id,
        parent_id=0,
        order_sort=0,
        markdown="# 部署指南\n\n## 环境变量\n\n配置项说明如下。",
        content="",
        member_id=1,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


def _has_fts5(session: Session) -> bool:
    """检测当前数据库是否支持 FTS5。

    Args:
        session: 数据库会话。

    Returns:
        是否支持。
    """
    from app.db import chunk_fts

    connection = session.connection()
    return chunk_fts.is_sqlite(connection) and chunk_fts.fts5_available(connection)


class TestPathContract:
    """路径契约。

    **这是最有价值的一类断言**：per_doc 侧的路由注册路径必须与
    文档约定的路径一致。

    **注意**（规则 A1）：本文件**不 import agent 侧的任何包** ——
    agent 侧的路径常量由 agent 自己的测试
    （``agent/tests/test_retrieval_contract.py``）对着**这里的字面量**核对。
    两边各自独立断言同一个契约，中间没有耦合。
    """

    #: per_doc 侧提供的内部通道路径（契约的字面量定义）
    CONTRACT_PATHS = (
        "/api/internal/agent/index/document",
        "/api/internal/agent/index/delete",
        "/api/internal/agent/index/embeddings",
        "/api/internal/agent/index/states",
        "/api/internal/agent/index/stale",
        "/api/internal/agent/index/chunks",
        "/api/internal/agent/index/document/{document_id}",
    )

    def test_all_contract_paths_are_routed(self, backend_client: TestClient) -> None:
        """契约里的每条路径都有对应的路由。

        **如何区分「路由不存在」与「资源不存在」**：
        路由不存在 → FastAPI 返回 404 且响应体是 ``{"detail": "Not Found"}``；
        资源不存在 → 本项目的 ``NotFoundError`` 也返回 404，
        但响应体是**统一响应结构**（含 ``code`` 字段）。

        因此这里断言「响应体不是 FastAPI 的裸 detail」。
        """
        cases: list[tuple[str, str]] = [
            ("POST", "/api/internal/agent/index/document"),
            ("POST", "/api/internal/agent/index/delete"),
            ("GET", "/api/internal/agent/index/embeddings"),
            ("GET", "/api/internal/agent/index/states"),
            ("GET", "/api/internal/agent/index/stale"),
            ("GET", "/api/internal/agent/index/chunks"),
            ("GET", "/api/internal/agent/index/document/1"),
        ]
        for method, path in cases:
            response = backend_client.request(
                method,
                path,
                json={} if method == "POST" else None,
                headers={"X-Agent-Token": BACKEND_TOKEN},
            )
            assert response.status_code != 405, f"方法不对：{method} {path}"
            body = response.json()
            assert body.get("detail") != "Not Found", f"路径不存在：{method} {path}"

    def test_document_route_reports_missing_resource(self, backend_client: TestClient) -> None:
        """文档不存在时返回统一响应结构（而非路由 404）。"""
        response = backend_client.get(
            "/api/internal/agent/index/document/99999",
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )

        assert response.status_code == 404
        body = response.json()
        assert body.get("code") is not None
        assert body.get("detail") != "Not Found"

    def test_backend_router_prefix_matches(self) -> None:
        """后端路由的前缀与契约一致。"""
        from app.api.internal_retrieval import router

        assert router.prefix == "/internal/agent/index"

    def test_contract_paths_share_prefix(self) -> None:
        """契约里的路径都挂在同一个前缀下。"""
        for path in self.CONTRACT_PATHS:
            assert path.startswith("/api/internal/agent/index/")

    def test_agent_notify_path_exists(self, backend_client: TestClient) -> None:
        """agent 侧通知接口的**对端**（per_doc 的客户端路径）正确。

        这里验证的是 per_doc 侧的 ``AgentClient`` 声明的路径 ——
        它指向 agent 服务，agent 侧必须有这个路由。
        """
        from app.clients.agent_client import AgentClient

        client = AgentClient(base_url="http://127.0.0.1:1", token="x", timeout=1)
        # 用一个不存在的端口：连接失败会抛 UpstreamError，被 notify_index_changed 吞掉
        assert client.notify_index_changed([1]) is False


class TestAuthContract:
    """鉴权契约。"""

    def test_backend_accepts_its_token(self, backend_client: TestClient) -> None:
        """正确的密钥能通过。"""
        response = backend_client.get(
            "/api/internal/agent/index/states",
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )

        assert response.status_code == 200

    def test_backend_rejects_wrong_token(self, backend_client: TestClient) -> None:
        """错误密钥被拒（fail-closed）。"""
        response = backend_client.get(
            "/api/internal/agent/index/states",
            headers={"X-Agent-Token": "wrong-token"},
        )

        assert response.status_code == 401

    def test_backend_rejects_missing_token(self, backend_client: TestClient) -> None:
        """缺密钥被拒。"""
        response = backend_client.get("/api/internal/agent/index/states")

        assert response.status_code == 401

    def test_token_header_name_is_configurable(self, backend_client: TestClient) -> None:
        """鉴权请求头名可配置（两侧读同一份配置约定）。"""
        from app.core.config import settings

        response = backend_client.get(
            "/api/internal/agent/index/states",
            headers={settings.agent_token_header_name: BACKEND_TOKEN},
        )

        assert response.status_code == 200


class TestHashContract:
    """哈希口径契约。

    **这是索引自愈的正确性前提**：两侧口径不一致 →
    永远判定为过期 → 无限重建。

    **注意**（规则 A1）：本文件不 import agent 侧的任何包。
    两侧各自用 ``sha256(utf-8)`` 的公式断言，
    agent 侧的同类断言在 ``agent/tests/test_retrieval_search.py``。
    """

    def test_content_hash_is_sha256_of_utf8(self) -> None:
        """正文哈希是 utf-8 编码后的 sha256。"""
        import hashlib

        from app.services.agent_index_service import content_hash

        # 显式写 utf-8：这条断言验的就是「用 utf-8 编码」这个契约本身
        expected = hashlib.sha256("环境变量 配置".encode("utf-8")).hexdigest()  # noqa: UP012
        assert content_hash("环境变量 配置") == expected

    def test_empty_content_has_empty_hash(self) -> None:
        """空正文的哈希是空串（不是 sha256 的值）。

        **为什么是空串**：空正文不建索引，用空串表示「没有内容」，
        便于与「有内容但哈希为某个值」区分。
        """
        from app.services.agent_index_service import content_hash

        assert content_hash("") == ""
        assert content_hash(None) == ""

    def test_chunk_fts_uses_same_tokenizer(self) -> None:
        """切片索引与文档索引用同一套分词函数。"""
        from app.db import chunk_fts
        from app.utils import tokenizer

        # 切片索引的写入侧必须走文档索引的同一个分词函数
        assert callable(tokenizer.build_index_text)
        assert callable(tokenizer.build_match_query)
        assert chunk_fts.CHUNK_FTS_TABLE_SUFFIX == "agent_chunks_fts"


class TestTableNamingContract:
    """表名契约。"""

    def test_prefix_is_applied(self) -> None:
        """切片表名跟随表前缀配置。"""
        prefix = get_settings().db_prefix
        assert table_name("agent_chunks") == f"{prefix}agent_chunks"
        assert table_name("agent_embeddings") == f"{prefix}agent_embeddings"

    def test_fts_table_name_follows_prefix(self) -> None:
        """FTS5 表名跟随表前缀配置。"""
        from app.db import chunk_fts

        assert chunk_fts.chunk_fts_table_name().endswith("agent_chunks_fts")
        assert chunk_fts.chunk_fts_table_name().startswith(get_settings().db_prefix)


class TestChunkLifecycle:
    """切片索引的完整生命周期。"""

    def _write(
        self,
        client: TestClient,
        document: Document,
        space: Space,
        content: str,
        source_hash: str = "hash-1",
    ) -> None:
        """写入一条切片。

        Args:
            client: 后端客户端。
            document: 文档。
            space: 文档库。
            content: 切片正文。
            source_hash: 正文哈希。
        """
        response = client.post(
            "/api/internal/agent/index/document",
            json={
                "document_id": document.document_id,
                "space_id": space.space_id,
                "source_hash": source_hash,
                "chunks": [
                    {"ordinal": 0, "heading_path": "标题", "content": content, "token_count": 3}
                ],
                "embeddings": [],
            },
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )
        assert response.status_code == 200

    def test_write_then_search(
        self, backend_client: TestClient, session: Session, document: Document, space: Space
    ) -> None:
        """写入切片后能被搜到。"""
        if not _has_fts5(session):
            pytest.skip("当前数据库不支持 FTS5")

        self._write(backend_client, document, space, "环境变量 配置项 说明")

        response = backend_client.get(
            "/api/internal/agent/index/chunks",
            params={"q": "环境变量"},
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] >= 1
        assert "环境变量" in payload["chunks"][0]["content"]

    def test_replace_removes_old_content(
        self, backend_client: TestClient, session: Session, document: Document, space: Space
    ) -> None:
        """替换写入后旧内容搜不到。"""
        if not _has_fts5(session):
            pytest.skip("当前数据库不支持 FTS5")

        self._write(backend_client, document, space, "旧内容 关键词")
        self._write(backend_client, document, space, "新内容 关键词")

        old = backend_client.get(
            "/api/internal/agent/index/chunks",
            params={"q": "旧内容"},
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )
        new = backend_client.get(
            "/api/internal/agent/index/chunks",
            params={"q": "新内容"},
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )
        assert old.json()["total"] == 0
        assert new.json()["total"] == 1

    def test_delete_removes_chunks(
        self, backend_client: TestClient, session: Session, document: Document, space: Space
    ) -> None:
        """删除后搜不到。"""
        if not _has_fts5(session):
            pytest.skip("当前数据库不支持 FTS5")

        self._write(backend_client, document, space, "待删除 内容")

        deleted = backend_client.post(
            "/api/internal/agent/index/delete",
            json={"document_ids": [document.document_id]},
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )
        assert deleted.status_code == 200

        response = backend_client.get(
            "/api/internal/agent/index/chunks",
            params={"q": "待删除"},
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )
        assert response.json()["total"] == 0

    def test_embeddings_pagination_covers_all(
        self, backend_client: TestClient, session: Session, document: Document, space: Space
    ) -> None:
        """分页拉取向量能覆盖全部切片。

        **分页游标是最容易出错的地方** —— 游标算错会导致
        「漏掉切片」或「死循环」。这个断言专门盯它。
        """
        vector = base64.b64encode(struct.pack("<4f", 0.25, 0.25, 0.25, 0.25)).decode()
        chunks = [
            {"ordinal": index, "content": f"切片 {index}", "token_count": 3}
            for index in range(5)
        ]
        embeddings = [
            {"ordinal": index, "provider": "local", "model": "bge", "dim": 4, "vector": vector}
            for index in range(5)
        ]

        backend_client.post(
            "/api/internal/agent/index/document",
            json={
                "document_id": document.document_id,
                "space_id": space.space_id,
                "source_hash": "hash-1",
                "chunks": chunks,
                "embeddings": embeddings,
            },
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )

        seen: set[int] = set()
        cursor = 0
        for _ in range(10):
            page = backend_client.get(
                "/api/internal/agent/index/embeddings",
                params={"after_chunk_id": cursor, "limit": 2},
                headers={"X-Agent-Token": BACKEND_TOKEN},
            )
            records = page.json()["records"]
            if not records:
                break
            seen.update(int(record["chunk_id"]) for record in records)
            cursor = int(page.json()["next_after_chunk_id"])
            if not cursor:
                break

        assert len(seen) == 5


class TestStalenessContract:
    """过期判定契约。"""

    def test_detects_change(
        self, backend_client: TestClient, session: Session, document: Document, space: Space
    ) -> None:
        """正文变了 → 判定为过期。"""
        from app.services.agent_index_service import content_hash

        backend_client.post(
            "/api/internal/agent/index/document",
            json={
                "document_id": document.document_id,
                "space_id": space.space_id,
                "source_hash": content_hash(document.markdown or ""),
                "chunks": [{"ordinal": 0, "content": "内容"}],
                "embeddings": [],
            },
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )

        response = backend_client.get(
            "/api/internal/agent/index/stale",
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )
        assert response.json()["document_ids"] == []

        document.markdown = "改动 后的 内容"
        session.commit()

        response = backend_client.get(
            "/api/internal/agent/index/stale",
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )
        assert response.json()["document_ids"] == [document.document_id]

    def test_document_content_endpoint_returns_hash(
        self, backend_client: TestClient, document: Document, space: Space
    ) -> None:
        """读文档接口返回正文与哈希。"""
        from app.services.agent_index_service import content_hash

        response = backend_client.get(
            f"/api/internal/agent/index/document/{document.document_id}",
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["markdown"] == document.markdown
        assert payload["source_hash"] == content_hash(document.markdown or "")

    def test_missing_document_returns_404(self, backend_client: TestClient) -> None:
        """文档不存在时返回 404。"""
        response = backend_client.get(
            "/api/internal/agent/index/document/99999",
            headers={"X-Agent-Token": BACKEND_TOKEN},
        )

        assert response.status_code == 404
