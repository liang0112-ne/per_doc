"""切片级检索层测试（AG14 / M2）。

覆盖：

- ``md_agent_chunks_fts`` 原语的建表 / 写入 / 删除 / MATCH 查询
- ``agent_index_service`` 的替换写入、检索、新鲜度判定
- 内部通道接口的鉴权与契约

**为什么单独测这一层**：切片索引是**派生数据**，它的正确性无法靠
「文档保存后搜得到」间接验证 —— 那条链路掺了太多环节。
这里直接断言「写进去的切片能被搜出来、搜出来的顺序是对的」。

**分词口径必须与文档级一致**：写入侧用 ``build_index_text``（搜索引擎模式），
查询侧用 ``build_match_query``（精确模式）。口径一旦不一致，
FTS5 的 token 对不上，检索会**静默漏召回** —— 这是最难发现的 bug 形态。

**必须建真实的父记录**：``md_agent_chunks.document_id`` 有指向
``md_documents`` 的外键，切片落库前得先有文档。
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
from app.db import chunk_fts
from app.models.agent_chunk import AgentChunk, AgentEmbedding
from app.models.document import Document
from app.models.space import Space
from app.services import agent_index_service

# 测试用的共享密钥
TEST_TOKEN = "test-internal-token"  # noqa: S105 - 测试夹具的临时密钥，非生产凭据


def _vector_bytes(dim: int = 4) -> bytes:
    """构造一个 float32 小端字节串。"""
    return struct.pack(f"<{dim}f", *([0.25] * dim))


def _base64_vector(dim: int = 4) -> str:
    """构造一个 base64 编码的向量文本。"""
    return base64.b64encode(_vector_bytes(dim)).decode("ascii")


@pytest.fixture()
def space(session: Session) -> Space:
    """一个测试文档库。"""
    item = Space(
        space_name="测试库",
        identify="test-space",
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
    """一篇测试文档（切片的父记录）。"""
    item = Document(
        document_name="测试文档",
        identify="test-doc",
        space_id=space.space_id,
        parent_id=0,
        order_sort=0,
        markdown="原始 内容",
        content="",
        member_id=1,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


@pytest.fixture()
def api_client(session: Session, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    """把 ``get_db`` 覆盖到测试 Session 上，并配置内部通道密钥。"""
    from app.main import app

    monkeypatch.setenv("PER_DOC_AGENT_SERVICE_TOKEN", TEST_TOKEN)
    get_settings.cache_clear()

    app.dependency_overrides[get_db] = lambda: session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


class TestChunkFtsPrimitives:
    """FTS5 原语。"""

    def test_table_name_follows_prefix(self) -> None:
        """表名跟随表前缀配置，不硬编码 ``md_``。"""
        name = chunk_fts.chunk_fts_table_name()

        assert name.endswith("agent_chunks_fts")
        assert " " not in name

    def test_rejects_illegal_table_name(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """表名含非法字符时抛错（防表前缀被污染后造成注入）。

        配置是惰性代理，不能用 ``monkeypatch.setattr`` 改属性 ——
        改用环境变量 + 清缓存，让配置以正常路径重新解析。
        """
        monkeypatch.setenv("PER_DOC_DB_PREFIX", "bad prefix;")
        get_settings.cache_clear()

        with pytest.raises(ValueError, match="非法的切片索引表名"):
            chunk_fts.chunk_fts_table_name()

    def test_create_table_is_idempotent(self, session: Session) -> None:
        """重复建表不报错。"""
        connection = session.connection()

        chunk_fts.create_chunk_fts_table(connection)
        chunk_fts.create_chunk_fts_table(connection)

        assert chunk_fts.count_all(connection) == 0

    def test_count_all_on_missing_table(self, session: Session) -> None:
        """表不存在时计数返回 0 而不是抛错。"""
        connection = session.connection()

        assert chunk_fts.count_all(connection) == 0

    def test_upsert_and_match(self, session: Session) -> None:
        """写入后能被 MATCH 命中。"""
        connection = session.connection()
        chunk_fts.create_chunk_fts_table(connection)
        chunk_fts.upsert_chunk(connection, 1, 10, "用户 登录 流程")

        rows = chunk_fts.match_chunks(connection, '"登录"')

        assert len(rows) == 1
        assert rows[0][0] == 1

    def test_upsert_replaces_existing_row(self, session: Session) -> None:
        """同 rowid 重复写入是替换而非追加。"""
        connection = session.connection()
        chunk_fts.create_chunk_fts_table(connection)
        chunk_fts.upsert_chunk(connection, 1, 10, "旧 内容")
        chunk_fts.upsert_chunk(connection, 1, 10, "新 内容")

        assert chunk_fts.count_all(connection) == 1
        assert chunk_fts.match_chunks(connection, '"旧"') == []
        assert len(chunk_fts.match_chunks(connection, '"新"')) == 1

    def test_match_filters_by_space(self, session: Session) -> None:
        """space_id 过滤生效（可见性边界）。"""
        connection = session.connection()
        chunk_fts.create_chunk_fts_table(connection)
        chunk_fts.upsert_chunk(connection, 1, 10, "共享 内容")
        chunk_fts.upsert_chunk(connection, 2, 20, "共享 内容")

        rows = chunk_fts.match_chunks(connection, '"共享"', space_ids=[10])

        assert len(rows) == 1
        assert rows[0][0] == 1

    def test_match_with_empty_space_list_returns_nothing(self, session: Session) -> None:
        """space_ids 为空列表表示「什么也看不到」。"""
        connection = session.connection()
        chunk_fts.create_chunk_fts_table(connection)
        chunk_fts.upsert_chunk(connection, 1, 10, "内容")

        assert chunk_fts.match_chunks(connection, '"内容"', space_ids=[]) == []

    def test_delete_chunks(self, session: Session) -> None:
        """按 rowid 批量删除。"""
        connection = session.connection()
        chunk_fts.create_chunk_fts_table(connection)
        chunk_fts.upsert_chunk(connection, 1, 10, "内容 一")
        chunk_fts.upsert_chunk(connection, 2, 10, "内容 二")

        deleted = chunk_fts.delete_chunks(connection, [1, 2])

        assert deleted == 2
        assert chunk_fts.count_all(connection) == 0

    def test_delete_chunks_with_empty_list(self, session: Session) -> None:
        """空列表不发起删除。"""
        connection = session.connection()
        chunk_fts.create_chunk_fts_table(connection)

        assert chunk_fts.delete_chunks(connection, []) == 0

    def test_delete_space_chunks(self, session: Session) -> None:
        """按文档库批量删除。"""
        connection = session.connection()
        chunk_fts.create_chunk_fts_table(connection)
        chunk_fts.upsert_chunk(connection, 1, 10, "内容")
        chunk_fts.upsert_chunk(connection, 2, 20, "内容")

        deleted = chunk_fts.delete_space_chunks(connection, 10)

        assert deleted == 1
        assert chunk_fts.count_all(connection) == 1


class TestIndexServiceWrite:
    """切片写入。"""

    def test_replace_document_chunks_writes_rows(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """写入切片与向量。"""
        count = agent_index_service.replace_document_chunks(
            session,
            document_id=document.document_id,
            space_id=space.space_id,
            chunks=[
                {"ordinal": 0, "heading_path": "第一", "content": "内容 一", "token_count": 3},
                {"ordinal": 1, "heading_path": "第二", "content": "内容 二", "token_count": 3},
            ],
            embeddings=[
                {"ordinal": 0, "provider": "local", "model": "bge", "dim": 4, "vector": _base64_vector()},
                {"ordinal": 1, "provider": "local", "model": "bge", "dim": 4, "vector": _base64_vector()},
            ],
            source_hash="abc123",
        )
        session.commit()

        assert count == 2
        assert session.query(AgentChunk).count() == 2
        assert session.query(AgentEmbedding).count() == 2

    def test_replace_is_idempotent(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """重复替换同一文档不会残留旧切片。"""
        payload = {
            "document_id": document.document_id,
            "space_id": space.space_id,
            "chunks": [{"ordinal": 0, "content": "旧 内容", "token_count": 3}],
            "embeddings": [],
            "source_hash": "abc123",
        }
        agent_index_service.replace_document_chunks(session, **payload)
        session.commit()

        payload["chunks"] = [{"ordinal": 0, "content": "新 内容", "token_count": 3}]
        agent_index_service.replace_document_chunks(session, **payload)
        session.commit()

        chunks = session.query(AgentChunk).all()
        assert len(chunks) == 1
        assert chunks[0].content == "新 内容"

    def test_replace_removes_old_embeddings(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """切片被替换时旧向量一并清理（避免孤儿向量）。"""
        agent_index_service.replace_document_chunks(
            session,
            document_id=document.document_id,
            space_id=space.space_id,
            chunks=[{"ordinal": 0, "content": "内容"}],
            embeddings=[
                {"ordinal": 0, "provider": "local", "model": "bge", "dim": 4, "vector": _base64_vector()}
            ],
            source_hash="abc123",
        )
        session.commit()

        agent_index_service.replace_document_chunks(
            session,
            document_id=document.document_id,
            space_id=space.space_id,
            chunks=[{"ordinal": 0, "content": "内容"}],
            embeddings=[],
            source_hash="def456",
        )
        session.commit()

        assert session.query(AgentEmbedding).count() == 0

    def test_rejects_negative_ordinal(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """非法序号被拒。"""
        with pytest.raises(ValueError, match="切片序号非法"):
            agent_index_service.replace_document_chunks(
                session,
                document_id=document.document_id,
                space_id=space.space_id,
                chunks=[{"ordinal": -1, "content": "内容"}],
                embeddings=[],
                source_hash="abc123",
            )

    def test_rejects_embedding_ordinal_out_of_range(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """向量序号越界被拒。"""
        with pytest.raises(ValueError, match="向量的切片序号越界"):
            agent_index_service.replace_document_chunks(
                session,
                document_id=document.document_id,
                space_id=space.space_id,
                chunks=[{"ordinal": 0, "content": "内容"}],
                embeddings=[
                    {
                        "ordinal": 5,
                        "provider": "local",
                        "model": "bge",
                        "dim": 4,
                        "vector": _base64_vector(),
                    }
                ],
                source_hash="abc123",
            )

    def test_rejects_dimension_mismatch(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """声明维度与字节数不符被拒。"""
        with pytest.raises(ValueError, match="向量维度与字节数不匹配"):
            agent_index_service.replace_document_chunks(
                session,
                document_id=document.document_id,
                space_id=space.space_id,
                chunks=[{"ordinal": 0, "content": "内容"}],
                embeddings=[
                    {
                        "ordinal": 0,
                        "provider": "local",
                        "model": "bge",
                        "dim": 8,
                        "vector": _base64_vector(),
                    }
                ],
                source_hash="abc123",
            )

    def test_rejects_oversized_vector(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """超长向量被拒（防 payload 打爆内存）。"""
        oversized = base64.b64encode(
            b"x" * (agent_index_service.MAX_VECTOR_BYTES + 1)
        ).decode()

        with pytest.raises(ValueError, match="向量字节数超过上限"):
            agent_index_service.replace_document_chunks(
                session,
                document_id=document.document_id,
                space_id=space.space_id,
                chunks=[{"ordinal": 0, "content": "内容"}],
                embeddings=[
                    {
                        "ordinal": 0,
                        "provider": "local",
                        "model": "bge",
                        "dim": 16,
                        "vector": oversized,
                    }
                ],
                source_hash="abc123",
            )

    def test_rejects_non_bytes_vector(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """非字节串的向量被拒。"""
        with pytest.raises(ValueError, match="向量必须是字节串"):
            agent_index_service.replace_document_chunks(
                session,
                document_id=document.document_id,
                space_id=space.space_id,
                chunks=[{"ordinal": 0, "content": "内容"}],
                embeddings=[{"ordinal": 0, "dim": 4, "vector": 12345}],
                source_hash="abc123",
            )


class TestIndexServiceSearch:
    """切片检索。"""

    def _seed(self, session: Session, document: Document, space: Space) -> None:
        """写入两条切片。"""
        agent_index_service.replace_document_chunks(
            session,
            document_id=document.document_id,
            space_id=space.space_id,
            chunks=[
                {"ordinal": 0, "heading_path": "登录", "content": "用户 登录 需要 验证码", "token_count": 5},
                {"ordinal": 1, "heading_path": "部署", "content": "部署 环境变量 配置", "token_count": 5},
            ],
            embeddings=[],
            source_hash="abc123",
        )
        session.commit()

    def test_finds_by_keyword(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """按关键词命中。"""
        self._seed(session, document, space)

        hits = agent_index_service.search_chunks(session, "验证码")

        assert len(hits) == 1
        assert hits[0].content == "用户 登录 需要 验证码"
        assert hits[0].heading_path == "登录"

    def test_respects_space_filter(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """space_id 过滤生效。"""
        self._seed(session, document, space)

        assert agent_index_service.search_chunks(session, "验证码", space_ids=[99]) == []
        assert len(agent_index_service.search_chunks(session, "验证码", space_ids=[space.space_id])) == 1

    def test_empty_query_returns_nothing(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """空查询不报错也不返回结果。"""
        self._seed(session, document, space)

        assert agent_index_service.search_chunks(session, "") == []
        assert agent_index_service.search_chunks(session, "   ") == []

    def test_stopword_only_query_returns_nothing(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """纯停用词查询被过滤掉。"""
        self._seed(session, document, space)

        assert agent_index_service.search_chunks(session, "的") == []

    def test_respects_limit(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """limit 生效。"""
        self._seed(session, document, space)

        hits = agent_index_service.search_chunks(session, "配置 环境变量", limit=1)

        assert len(hits) == 1


class TestIndexFreshness:
    """索引新鲜度。"""

    def test_content_hash_is_stable(self) -> None:
        """同样的内容哈希相同。"""
        assert agent_index_service.content_hash("内容") == agent_index_service.content_hash("内容")

    def test_content_hash_differs_on_change(self) -> None:
        """内容变了哈希就变。"""
        assert agent_index_service.content_hash("内容") != agent_index_service.content_hash("另一个")

    def test_content_hash_of_empty_is_empty(self) -> None:
        """空正文没有可索引内容。"""
        assert agent_index_service.content_hash("") == ""
        assert agent_index_service.content_hash(None) == ""

    def test_stale_documents_detects_change(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """正文变了 → 索引过期。"""
        agent_index_service.replace_document_chunks(
            session,
            document_id=document.document_id,
            space_id=space.space_id,
            chunks=[{"ordinal": 0, "content": "原始 内容"}],
            embeddings=[],
            source_hash=agent_index_service.content_hash("原始 内容"),
        )
        session.commit()

        assert agent_index_service.stale_documents(session) == []

        document.markdown = "改动 后的 内容"
        session.commit()

        assert agent_index_service.stale_documents(session) == [document.document_id]

    def test_stale_documents_empty_when_not_indexed(self, session: Session) -> None:
        """没有索引时没有过期文档。"""
        assert agent_index_service.stale_documents(session) == []


class TestIndexCleanup:
    """清理。"""

    def test_remove_document_chunks(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """删除文档的切片与向量。"""
        agent_index_service.replace_document_chunks(
            session,
            document_id=document.document_id,
            space_id=space.space_id,
            chunks=[{"ordinal": 0, "content": "内容"}],
            embeddings=[
                {"ordinal": 0, "provider": "local", "model": "bge", "dim": 4, "vector": _base64_vector()}
            ],
            source_hash="abc123",
        )
        session.commit()

        count = agent_index_service.remove_document_chunks(session, [document.document_id])
        session.commit()

        assert count == 1
        assert session.query(AgentChunk).count() == 0
        assert session.query(AgentEmbedding).count() == 0

    def test_remove_document_chunks_with_empty_list(self, session: Session) -> None:
        """空列表是安全的空操作。"""
        assert agent_index_service.remove_document_chunks(session, []) == 0

    def test_clear_all_chunks(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """全量清空。"""
        agent_index_service.replace_document_chunks(
            session,
            document_id=document.document_id,
            space_id=space.space_id,
            chunks=[{"ordinal": 0, "content": "内容"}],
            embeddings=[],
            source_hash="abc123",
        )
        session.commit()

        count = agent_index_service.clear_all_chunks(session)
        session.commit()

        assert count == 1
        assert session.query(AgentChunk).count() == 0


class TestEmbeddingFetch:
    """向量拉取。"""

    def test_fetch_embeddings_paginates(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """按 chunk_id 递增分页。"""
        agent_index_service.replace_document_chunks(
            session,
            document_id=document.document_id,
            space_id=space.space_id,
            chunks=[
                {"ordinal": 0, "content": "一"},
                {"ordinal": 1, "content": "二"},
            ],
            embeddings=[
                {"ordinal": 0, "provider": "local", "model": "bge", "dim": 4, "vector": _base64_vector()},
                {"ordinal": 1, "provider": "local", "model": "bge", "dim": 4, "vector": _base64_vector()},
            ],
            source_hash="abc123",
        )
        session.commit()

        first = agent_index_service.fetch_embeddings(session, limit=1)
        assert len(first) == 1

        cursor = first[0]["chunk_id"]
        second = agent_index_service.fetch_embeddings(session, after_chunk_id=cursor, limit=10)
        assert len(second) == 1
        assert second[0]["chunk_id"] > cursor

    def test_decode_vector(self) -> None:
        """float32 字节串能正确解码。"""
        raw = struct.pack("<3f", 1.0, 2.0, 3.0)

        assert agent_index_service.decode_vector(raw) == [1.0, 2.0, 3.0]


class TestInternalRetrievalApi:
    """内部通道接口。"""

    def test_rejects_missing_token(self, api_client: TestClient) -> None:
        """缺密钥拒绝（fail-closed）。"""
        response = api_client.post(
            "/api/internal/agent/index/document",
            json={
                "document_id": 1,
                "space_id": 10,
                "source_hash": "abc123",
                "chunks": [],
                "embeddings": [],
            },
        )

        assert response.status_code == 401

    def test_rejects_wrong_token(self, api_client: TestClient) -> None:
        """错密钥拒绝。"""
        response = api_client.get(
            "/api/internal/agent/index/states",
            headers={"X-Agent-Token": "wrong"},
        )

        assert response.status_code == 401

    def test_write_document_index(
        self, api_client: TestClient, session: Session, document: Document, space: Space
    ) -> None:
        """写入切片。"""
        response = api_client.post(
            "/api/internal/agent/index/document",
            json={
                "document_id": document.document_id,
                "space_id": space.space_id,
                "source_hash": "abc123",
                "chunks": [{"ordinal": 0, "heading_path": "标题", "content": "内容", "token_count": 2}],
                "embeddings": [
                    {
                        "ordinal": 0,
                        "provider": "local",
                        "model": "bge",
                        "dim": 4,
                        "vector": _base64_vector(),
                    }
                ],
            },
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        assert response.json()["chunk_count"] == 1
        assert session.query(AgentChunk).count() == 1

    def test_write_rejects_bad_payload(self, api_client: TestClient) -> None:
        """缺必填字段被拒。"""
        response = api_client.post(
            "/api/internal/agent/index/document",
            json={"document_id": 1},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 422

    def test_delete_document_index(
        self, api_client: TestClient, session: Session, document: Document, space: Space
    ) -> None:
        """删除切片。"""
        api_client.post(
            "/api/internal/agent/index/document",
            json={
                "document_id": document.document_id,
                "space_id": space.space_id,
                "source_hash": "abc123",
                "chunks": [{"ordinal": 0, "content": "内容"}],
                "embeddings": [],
            },
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        response = api_client.post(
            "/api/internal/agent/index/delete",
            json={"document_ids": [document.document_id]},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        assert response.json()["chunk_count"] == 1
        assert session.query(AgentChunk).count() == 0

    def test_list_embeddings(
        self, api_client: TestClient, document: Document, space: Space
    ) -> None:
        """分页拉取向量。"""
        api_client.post(
            "/api/internal/agent/index/document",
            json={
                "document_id": document.document_id,
                "space_id": space.space_id,
                "source_hash": "abc123",
                "chunks": [{"ordinal": 0, "content": "内容"}],
                "embeddings": [
                    {
                        "ordinal": 0,
                        "provider": "local",
                        "model": "bge",
                        "dim": 4,
                        "vector": _base64_vector(),
                    }
                ],
            },
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        response = api_client.get(
            "/api/internal/agent/index/embeddings",
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        payload = response.json()
        assert len(payload["records"]) == 1
        assert payload["records"][0]["dim"] == 4
        assert payload["next_after_chunk_id"] > 0

    def test_list_index_states(
        self, api_client: TestClient, document: Document, space: Space
    ) -> None:
        """拉取索引状态。"""
        api_client.post(
            "/api/internal/agent/index/document",
            json={
                "document_id": document.document_id,
                "space_id": space.space_id,
                "source_hash": "abc123",
                "chunks": [{"ordinal": 0, "content": "内容"}],
                "embeddings": [],
            },
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        response = api_client.get(
            "/api/internal/agent/index/states",
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["states"] == {str(document.document_id): "abc123"}
        assert payload["total_chunks"] == 1


class TestChunkSearch:
    """切片级关键词检索。"""

    def _seed(self, api_client: TestClient, document: Document, space: Space) -> None:
        """写入两条切片。"""
        api_client.post(
            "/api/internal/agent/index/document",
            json={
                "document_id": document.document_id,
                "space_id": space.space_id,
                "source_hash": "abc123",
                "chunks": [
                    {"ordinal": 0, "heading_path": "登录", "content": "用户 登录 需要 验证码"},
                    {"ordinal": 1, "heading_path": "部署", "content": "部署 环境变量 配置"},
                ],
                "embeddings": [],
            },
            headers={"X-Agent-Token": TEST_TOKEN},
        )

    def test_rejects_missing_token(self, api_client: TestClient) -> None:
        """缺密钥拒绝。"""
        response = api_client.get("/api/internal/agent/index/chunks", params={"q": "登录"})

        assert response.status_code == 401

    def test_finds_by_keyword(
        self, api_client: TestClient, document: Document, space: Space
    ) -> None:
        """按关键词命中。"""
        self._seed(api_client, document, space)

        response = api_client.get(
            "/api/internal/agent/index/chunks",
            params={"q": "验证码"},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 1
        hit = payload["chunks"][0]
        assert "验证码" in hit["content"]
        assert hit["heading_path"] == "登录"
        assert hit["document_id"] == document.document_id

    def test_filters_by_space_ids(
        self, api_client: TestClient, document: Document, space: Space
    ) -> None:
        """space_ids 过滤生效。"""
        self._seed(api_client, document, space)

        response = api_client.get(
            "/api/internal/agent/index/chunks",
            params={"q": "验证码", "space_ids": "999"},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        assert response.json()["total"] == 0

    def test_rejects_empty_query(self, api_client: TestClient) -> None:
        """空查询被拒（min_length=1）。"""
        response = api_client.get(
            "/api/internal/agent/index/chunks",
            params={"q": ""},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 422


class TestDocumentContent:
    """文档正文读取。"""

    def test_rejects_missing_token(self, api_client: TestClient) -> None:
        """缺密钥拒绝。"""
        response = api_client.get("/api/internal/agent/index/document/1")

        assert response.status_code == 401

    def test_reads_markdown_and_hash(
        self, api_client: TestClient, document: Document, space: Space
    ) -> None:
        """读到正文与哈希。"""
        response = api_client.get(
            f"/api/internal/agent/index/document/{document.document_id}",
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["markdown"] == "原始 内容"
        assert payload["source_hash"] == agent_index_service.content_hash("原始 内容")
        assert payload["space_id"] == space.space_id

    def test_missing_document_returns_404(self, api_client: TestClient) -> None:
        """文档不存在时返回 404。"""
        response = api_client.get(
            "/api/internal/agent/index/document/99999",
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 404


class TestStaleDocuments:
    """过期文档判定。"""

    def test_rejects_missing_token(self, api_client: TestClient) -> None:
        """缺密钥拒绝。"""
        response = api_client.get("/api/internal/agent/index/stale")

        assert response.status_code == 401

    def test_empty_when_not_indexed(self, api_client: TestClient) -> None:
        """没有索引时没有过期文档。"""
        response = api_client.get(
            "/api/internal/agent/index/stale",
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        assert response.json() == {"document_ids": [], "total": 0}

    def test_detects_content_change(
        self, api_client: TestClient, session: Session, document: Document, space: Space
    ) -> None:
        """正文变了 → 索引过期。"""
        api_client.post(
            "/api/internal/agent/index/document",
            json={
                "document_id": document.document_id,
                "space_id": space.space_id,
                "source_hash": agent_index_service.content_hash("原始 内容"),
                "chunks": [{"ordinal": 0, "content": "内容"}],
                "embeddings": [],
            },
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        response = api_client.get(
            "/api/internal/agent/index/stale",
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.json()["document_ids"] == []

        document.markdown = "改动 后的 内容"
        session.commit()

        response = api_client.get(
            "/api/internal/agent/index/stale",
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.json()["document_ids"] == [document.document_id]

    def test_not_stale_when_hash_matches(
        self, api_client: TestClient, document: Document, space: Space
    ) -> None:
        """哈希一致 → 不算过期。"""
        api_client.post(
            "/api/internal/agent/index/document",
            json={
                "document_id": document.document_id,
                "space_id": space.space_id,
                "source_hash": agent_index_service.content_hash("原始 内容"),
                "chunks": [{"ordinal": 0, "content": "内容"}],
                "embeddings": [],
            },
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        response = api_client.get(
            "/api/internal/agent/index/stale",
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.json()["total"] == 0
