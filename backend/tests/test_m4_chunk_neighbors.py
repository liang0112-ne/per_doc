"""M4：切片邻读与批量详情接口的测试。

**这两个接口为什么存在**：M2 的检索只提供了「按关键词搜切片」，
但引用溯源与上下文补全都需要另外两种能力：

1. **邻读** —— 某一句话的关键信息常被切在边界上，
   检索命中的是半句话时，需要把前后邻居接上；
2. **批量详情** —— 向量路只返回 ``chunk_id``，
   要组装成「带正文的切片」必须回查（RK18 的修复依赖它）。

**为什么邻读按 ``ordinal`` 而不是 ``chunk_id``**：``chunk_id`` 是自增主键，
整篇重建索引后会变；``ordinal`` 是文档内的逻辑位置，重建后不变 ——
用它做邻接关系才稳定。
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import get_db
from app.models.agent_chunk import AgentChunk
from app.models.document import Document
from app.models.space import Space

TEST_TOKEN = "test-internal-token"  # noqa: S105 - 测试夹具的临时密钥，非生产凭据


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
    """一篇测试文档。"""
    item = Document(
        document_name="部署指南",
        identify="test-doc",
        space_id=space.space_id,
        parent_id=0,
        order_sort=0,
        markdown="# 标题\n\n正文",
        content="",
        member_id=1,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


@pytest.fixture()
def api_client(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient, None, None]:
    """把 ``get_db`` 覆盖到测试 Session 上，并配置内部通道密钥。"""
    from app.main import app

    monkeypatch.setenv("PER_DOC_AGENT_SERVICE_TOKEN", TEST_TOKEN)
    get_settings.cache_clear()

    app.dependency_overrides[get_db] = lambda: session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def _write_chunks(
    api_client: TestClient,
    document: Document,
    space: Space,
    contents: list[str],
) -> None:
    """写入若干切片。"""
    response = api_client.post(
        "/api/internal/agent/index/document",
        json={
            "document_id": document.document_id,
            "space_id": space.space_id,
            "source_hash": "abc123",
            "chunks": [
                {"ordinal": index, "heading_path": f"章节 {index}", "content": text}
                for index, text in enumerate(contents)
            ],
            "embeddings": [],
        },
        headers={"X-Agent-Token": TEST_TOKEN},
    )
    assert response.status_code == 200


def _seed_chunks(
    session: Session,
    document: Document,
    space: Space,
    count: int,
) -> None:
    """直接往库里塞切片（绕过 FTS）。"""
    for index in range(count):
        session.add(
            AgentChunk(
                document_id=document.document_id,
                space_id=space.space_id,
                ordinal=index,
                heading_path="章节",
                content=f"内容 {index}",
                token_count=3,
                source_hash="abc",
            )
        )
    session.commit()


class TestChunkNeighborsService:
    """邻读服务方法。"""

    def test_returns_window_around_anchor(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """返回锚点前后各一片。"""
        from app.services import agent_index_service

        _seed_chunks(session, document, space, 5)

        result = agent_index_service.fetch_chunk_neighbors(
            session, document.document_id, 2, before=1, after=1
        )

        assert [item.ordinal for item in result] == [1, 2, 3]

    def test_clamps_at_document_start(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """首片没有前驱（自动截断，不报错）。"""
        from app.services import agent_index_service

        _seed_chunks(session, document, space, 3)

        result = agent_index_service.fetch_chunk_neighbors(
            session, document.document_id, 0, before=2, after=1
        )

        assert [item.ordinal for item in result] == [0, 1]

    def test_clamps_at_document_end(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """末片没有后继（自动截断）。"""
        from app.services import agent_index_service

        _seed_chunks(session, document, space, 3)

        result = agent_index_service.fetch_chunk_neighbors(
            session, document.document_id, 2, before=1, after=2
        )

        assert [item.ordinal for item in result] == [1, 2]

    def test_other_document_isolation(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """邻读不跨文档。"""
        from app.services import agent_index_service

        other = Document(
            document_name="别的文档",
            identify="other-doc",
            space_id=space.space_id,
            parent_id=0,
            order_sort=0,
            markdown="别的",
            content="",
            member_id=1,
        )
        session.add(other)
        session.flush()

        session.add(
            AgentChunk(
                document_id=document.document_id,
                space_id=space.space_id,
                ordinal=0,
                heading_path="章节",
                content="本文内容",
                token_count=3,
                source_hash="abc",
            )
        )
        session.add(
            AgentChunk(
                document_id=other.document_id,
                space_id=space.space_id,
                ordinal=0,
                heading_path="章节",
                content="别文内容",
                token_count=3,
                source_hash="abc",
            )
        )
        session.commit()

        result = agent_index_service.fetch_chunk_neighbors(session, document.document_id, 0)

        assert len(result) == 1
        assert result[0].content == "本文内容"

    def test_invalid_document_id_returns_empty(self, session: Session) -> None:
        """非法文档 id 返回空列表。"""
        from app.services import agent_index_service

        assert agent_index_service.fetch_chunk_neighbors(session, 0, 0) == []

    def test_zero_window_returns_empty(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """窗口为 0 时不返回任何内容。"""
        from app.services import agent_index_service

        _seed_chunks(session, document, space, 1)

        result = agent_index_service.fetch_chunk_neighbors(
            session, document.document_id, 0, before=0, after=0
        )

        assert result == []

    def test_window_is_capped(
        self, session: Session, document: Document, space: Space
    ) -> None:
        """窗口大小被限制在 5 以内。"""
        from app.services import agent_index_service

        _seed_chunks(session, document, space, 20)

        result = agent_index_service.fetch_chunk_neighbors(
            session, document.document_id, 10, before=99, after=99
        )

        assert len(result) == 11  # 锚点 + 前后各 5


class TestChunkNeighborsApi:
    """邻读接口。"""

    def test_rejects_missing_token(self, api_client: TestClient) -> None:
        """缺密钥拒绝。"""
        response = api_client.get(
            "/api/internal/agent/index/chunks/neighbors?document_id=1&ordinal=0"
        )

        assert response.status_code == 401

    def test_returns_neighbors(
        self, api_client: TestClient, document: Document, space: Space
    ) -> None:
        """返回相邻切片。"""
        _write_chunks(api_client, document, space, ["第0片", "第1片", "第2片"])

        response = api_client.get(
            "/api/internal/agent/index/chunks/neighbors",
            params={"document_id": document.document_id, "ordinal": 1},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert [item["ordinal"] for item in payload["chunks"]] == [0, 1, 2]
        assert payload["anchor_ordinal"] == 1

    def test_includes_document_name(
        self, api_client: TestClient, document: Document, space: Space
    ) -> None:
        """响应里带文档名与库标识（引用溯源要用）。"""
        _write_chunks(api_client, document, space, ["第0片"])

        response = api_client.get(
            "/api/internal/agent/index/chunks/neighbors",
            params={"document_id": document.document_id, "ordinal": 0},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        chunk = response.json()["chunks"][0]
        assert chunk["document_name"] == "部署指南"
        assert chunk["space_identify"] == "test-space"

    def test_rejects_invalid_params(self, api_client: TestClient) -> None:
        """非法参数被拒（422）。"""
        response = api_client.get(
            "/api/internal/agent/index/chunks/neighbors",
            params={"document_id": 0, "ordinal": 0},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 422

    def test_rejects_oversized_window(self, api_client: TestClient) -> None:
        """窗口超过 5 被拒。"""
        response = api_client.get(
            "/api/internal/agent/index/chunks/neighbors",
            params={"document_id": 1, "ordinal": 0, "before": 99},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 422


class TestChunkDetailsApi:
    """批量详情接口（RK18 的依赖）。"""

    def test_rejects_missing_token(self, api_client: TestClient) -> None:
        """缺密钥拒绝。"""
        response = api_client.get("/api/internal/agent/index/chunks/details?chunk_ids=1")

        assert response.status_code == 401

    def test_returns_details_by_ids(
        self, api_client: TestClient, document: Document, space: Space
    ) -> None:
        """按 id 批量取详情。"""
        _write_chunks(api_client, document, space, ["第0片", "第1片"])

        neighbors = api_client.get(
            "/api/internal/agent/index/chunks/neighbors",
            params={"document_id": document.document_id, "ordinal": 0, "after": 5},
            headers={"X-Agent-Token": TEST_TOKEN},
        ).json()["chunks"]
        chunk_ids = ",".join(str(item["chunk_id"]) for item in neighbors)

        response = api_client.get(
            "/api/internal/agent/index/chunks/details",
            params={"chunk_ids": chunk_ids},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 2
        assert payload["chunks"][0]["content"] == "第0片"
        assert payload["chunks"][0]["document_name"] == "部署指南"

    def test_unknown_ids_are_skipped(self, api_client: TestClient) -> None:
        """不存在的 id 被跳过。"""
        response = api_client.get(
            "/api/internal/agent/index/chunks/details",
            params={"chunk_ids": "999999"},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        assert response.json()["total"] == 0

    def test_malformed_ids_are_ignored(self, api_client: TestClient) -> None:
        """非法 id 被忽略（不 500）。"""
        response = api_client.get(
            "/api/internal/agent/index/chunks/details",
            params={"chunk_ids": "abc,123,,def"},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        assert response.json()["total"] == 0

    def test_empty_ids_rejected(self, api_client: TestClient) -> None:
        """空 id 列表被拒（422）。"""
        response = api_client.get(
            "/api/internal/agent/index/chunks/details",
            params={"chunk_ids": ""},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 422


class TestChunkSearchIncludesNames:
    """关键词检索的响应带文档名（引用溯源要用）。"""

    def test_search_returns_document_name(
        self, api_client: TestClient, document: Document, space: Space
    ) -> None:
        """检索命中带文档名与库标识。"""
        _write_chunks(api_client, document, space, ["超时配置说明"])

        response = api_client.get(
            "/api/internal/agent/index/chunks",
            params={"q": "超时配置"},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        chunks = response.json()["chunks"]
        assert chunks
        assert chunks[0]["document_name"] == "部署指南"
        assert chunks[0]["space_identify"] == "test-space"
