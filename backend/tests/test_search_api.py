"""搜索接口测试（B10 API 层）。

用 ``TestClient`` 打真实 HTTP 请求，覆盖搜索接口的契约、可见性与权限。
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.deps import get_db
from app.core.security import hash_password
from app.models.member import Member
from tests.conftest import grant_admin


@pytest.fixture()
def api_client(session: Session) -> Generator[TestClient, None, None]:
    """把 ``get_db`` 覆盖到测试 Session 上。"""
    from app.main import app

    app.dependency_overrides[get_db] = lambda: session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture()
def member(session: Session) -> Member:
    """一个已启用的测试用户（同时授予管理员资格，写操作需要）。"""
    user = Member(
        account="admin",
        real_name="管理员",
        password=hash_password("admin123"),
        status=0,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    grant_admin(session, "admin")
    return user


@pytest.fixture()
def login(api_client: TestClient, member: Member) -> TestClient:
    """已登录的客户端。"""
    api_client.post(
        "/api/auth/login",
        json={"account": "admin", "password": "admin123"},
    )
    return api_client


@pytest.fixture()
def anonymous(api_client: TestClient) -> Generator[TestClient, None, None]:
    """一个未登录的独立客户端（独立 Cookie 罐）。"""
    from app.main import app

    with TestClient(app) as client:
        yield client


def csrf_of(api_client: TestClient) -> str:
    """取 CSRF Token。"""
    return api_client.get("/api/auth/csrf").json()["csrf_token"]


def create_space(api_client: TestClient, **overrides: object) -> dict[str, object]:
    """通过接口创建一个文档库。"""
    payload: dict[str, object] = {
        "space_name": "接口文档",
        "identify": "api-docs",
        "description": "RESTful API 说明",
    }
    payload.update(overrides)
    response = api_client.post(
        "/api/spaces",
        json=payload,
        headers={"X-CSRF-Token": csrf_of(api_client)},
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_document(
    api_client: TestClient,
    name: str,
    markdown: str,
    space_key: str = "api-docs",
) -> dict[str, object]:
    """通过接口新建一篇文档。"""
    response = api_client.post(
        f"/api/spaces/{space_key}/documents",
        json={"document_name": name, "parent_id": 0, "markdown": markdown},
        headers={"X-CSRF-Token": csrf_of(api_client)},
    )
    assert response.status_code == 201, response.text
    return response.json()


class TestSearchBasic:
    """基础检索。"""

    def test_search_returns_empty_list(self, login: TestClient) -> None:
        create_space(login)
        response = login.get("/api/search", params={"q": "登录"})
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 0
        assert body["items"] == []

    def test_search_by_document_name(self, login: TestClient) -> None:
        create_space(login)
        create_document(login, "用户登录", "# 用户登录")

        response = login.get("/api/search", params={"q": "用户登录"})
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1
        assert body["items"][0]["document_name"] == "用户登录"

    def test_search_by_content(self, login: TestClient) -> None:
        create_space(login)
        create_document(login, "接口说明", "这里描述了订单导出的完整流程")

        response = login.get("/api/search", params={"q": "订单导出"})
        assert response.status_code == 200
        assert response.json()["total"] == 1

    def test_search_returns_space_info(self, login: TestClient) -> None:
        create_space(login)
        create_document(login, "用户登录", "登录接口")

        item = login.get("/api/search", params={"q": "登录"}).json()["items"][0]
        assert item["space_name"] == "接口文档"
        assert item["space_identify"] == "api-docs"

    def test_search_returns_snippet(self, login: TestClient) -> None:
        create_space(login)
        create_document(login, "用户登录", "登录需要携带令牌，缺失则返回 401")

        item = login.get("/api/search", params={"q": "令牌"}).json()["items"][0]
        assert item["snippet"]
        assert "令牌" in item["snippet"]

    def test_search_missing_query_returns_422(self, login: TestClient) -> None:
        response = login.get("/api/search")
        assert response.status_code == 422

    def test_search_empty_query_returns_422(self, login: TestClient) -> None:
        response = login.get("/api/search", params={"q": ""})
        assert response.status_code == 422

    def test_search_engine_is_fts(self, login: TestClient) -> None:
        create_space(login)
        response = login.get("/api/search", params={"q": "登录"})
        assert response.json()["engine"] == "fts"

    def test_search_scope_all(self, login: TestClient) -> None:
        create_space(login)
        response = login.get("/api/search", params={"q": "登录"})
        assert response.json()["scope"] == "all"


class TestSearchScope:
    """库内搜索。"""

    def test_search_in_space(self, login: TestClient) -> None:
        create_space(login)
        create_document(login, "用户登录", "登录接口")

        response = login.get("/api/search", params={"q": "登录", "space": "api-docs"})
        assert response.status_code == 200
        body = response.json()
        assert body["scope"] == "space"
        assert body["total"] == 1

    def test_search_in_other_space_excluded(self, login: TestClient) -> None:
        create_space(login)
        create_space(login, space_name="运维手册", identify="ops-manual")
        create_document(login, "用户登录", "登录接口")
        create_document(login, "运维手册", "登录接口", space_key="ops-manual")

        body = login.get("/api/search", params={"q": "登录", "space": "api-docs"}).json()
        assert body["total"] == 1
        assert body["items"][0]["space_identify"] == "api-docs"

    def test_search_unknown_space_returns_empty(self, login: TestClient) -> None:
        create_space(login)
        response = login.get("/api/search", params={"q": "登录", "space": "no-such"})
        assert response.status_code == 200
        assert response.json()["total"] == 0


class TestSearchVisibility:
    """可见性过滤。"""

    def test_guest_requires_login(self, login: TestClient, anonymous: TestClient) -> None:
        """默认要求登录：游客搜索返回 401。"""
        create_space(login)
        create_document(login, "用户登录", "登录接口")
        login.post("/api/auth/logout")

        response = anonymous.get("/api/search", params={"q": "登录"})
        assert response.status_code == 401

    def test_guest_sees_public_space(
        self, login: TestClient, anonymous: TestClient, allow_guest_read: None
    ) -> None:
        """关闭强制登录后，未登录用户能搜到公开库中的文档。"""
        create_space(login)
        create_document(login, "用户登录", "登录接口")
        login.post("/api/auth/logout")

        response = anonymous.get("/api/search", params={"q": "登录"})
        assert response.status_code == 200
        assert response.json()["total"] == 1

    def test_guest_cannot_see_private_space(
        self, login: TestClient, anonymous: TestClient, allow_guest_read: None
    ) -> None:
        """私有库未授权时，搜索结果不应包含其文档。"""
        create_space(login, is_private=1, access_password="secret")
        create_document(login, "机密文档", "内部机密内容")
        login.post("/api/auth/logout")

        response = anonymous.get("/api/search", params={"q": "机密"})
        assert response.status_code == 200
        assert response.json()["total"] == 0

    def test_guest_with_access_password_sees_private_space(
        self, login: TestClient, anonymous: TestClient, allow_guest_read: None
    ) -> None:
        """提交访问密码后应能搜到私有库内容。"""
        create_space(login, is_private=1, access_password="secret")
        create_document(login, "机密文档", "内部机密内容")
        login.post("/api/auth/logout")

        anonymous.post("/api/spaces/api-docs/access", json={"password": "secret"})

        response = anonymous.get("/api/search", params={"q": "机密"})
        assert response.status_code == 200
        assert response.json()["total"] == 1


class TestSearchIndexSync:
    """索引与文档生命周期联动。"""

    def test_new_document_is_searchable(self, login: TestClient) -> None:
        create_space(login)
        create_document(login, "用户登录", "登录接口")

        body = login.get("/api/search", params={"q": "登录"}).json()
        assert body["total"] == 1

    def test_updated_document_is_searchable(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login, "旧标题", "旧内容")

        login.put(
            f"/api/spaces/api-docs/documents/{document['document_id']}",
            json={"markdown": "全新关键词内容", "version": document["version"]},
            headers={"X-CSRF-Token": csrf_of(login)},
        )

        body = login.get("/api/search", params={"q": "全新关键词"}).json()
        assert body["total"] == 1

    def test_old_content_no_longer_matches(self, login: TestClient) -> None:
        """正文改写后，旧正文里的独有词不应再命中。

        注意 FTS5 的匹配是跨列的（标题命中 + 正文命中也算），
        因此旧词必须选一个标题里不存在的词，才能验证「正文已更新」。
        """
        create_space(login)
        document = create_document(login, "文档标题", "旧正文里的独有词组")

        login.put(
            f"/api/spaces/api-docs/documents/{document['document_id']}",
            json={"markdown": "新内容", "version": document["version"]},
            headers={"X-CSRF-Token": csrf_of(login)},
        )

        body = login.get("/api/search", params={"q": "独有词组"}).json()
        assert body["total"] == 0

    def test_updated_title_is_searchable(self, login: TestClient) -> None:
        """改名后应能用新名字搜到。"""
        create_space(login)
        document = create_document(login, "旧标题", "正文")

        login.put(
            f"/api/spaces/api-docs/documents/{document['document_id']}",
            json={"document_name": "新标题", "version": document["version"]},
            headers={"X-CSRF-Token": csrf_of(login)},
        )

        body = login.get("/api/search", params={"q": "新标题"}).json()
        assert body["total"] == 1
        assert body["items"][0]["document_name"] == "新标题"

    def test_deleted_document_is_removed_from_index(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login, "待删除文档", "将被删除的内容")

        login.delete(
            f"/api/spaces/api-docs/documents/{document['document_id']}",
            headers={"X-CSRF-Token": csrf_of(login)},
        )

        body = login.get("/api/search", params={"q": "将被删除"}).json()
        assert body["total"] == 0

    def test_deleted_space_removed_from_index(self, login: TestClient) -> None:
        create_space(login)
        create_document(login, "待删除文档", "将被删除的内容")

        login.delete(
            "/api/spaces/api-docs",
            headers={"X-CSRF-Token": csrf_of(login)},
        )

        body = login.get("/api/search", params={"q": "将被删除"}).json()
        assert body["total"] == 0

    def test_restored_history_is_searchable(self, login: TestClient) -> None:
        """恢复历史版本后，索引应同步为恢复后的内容。"""
        create_space(login)
        document = create_document(login, "用户登录", "初始关键词内容")
        history_id = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history"
        ).json()["items"][0]["history_id"]

        current = login.get(f"/api/spaces/api-docs/documents/{document['document_id']}").json()
        login.put(
            f"/api/spaces/api-docs/documents/{document['document_id']}",
            json={"markdown": "改过的内容", "version": current["version"]},
            headers={"X-CSRF-Token": csrf_of(login)},
        )

        login.post(
            f"/api/spaces/api-docs/documents/{document['document_id']}"
            f"/history/{history_id}/restore",
            headers={"X-CSRF-Token": csrf_of(login)},
        )

        body = login.get("/api/search", params={"q": "初始关键词"}).json()
        assert body["total"] == 1


class TestSearchPagination:
    """分页。"""

    def test_pagination(self, login: TestClient) -> None:
        create_space(login)
        for index in range(5):
            create_document(login, f"用户登录{index}", "登录接口")

        response = login.get("/api/search", params={"q": "登录", "page": 1, "page_size": 2})
        body = response.json()
        assert body["total"] == 5
        assert len(body["items"]) == 2
        assert body["page"] == 1
        assert body["page_size"] == 2

    def test_second_page(self, login: TestClient) -> None:
        create_space(login)
        for index in range(5):
            create_document(login, f"用户登录{index}", "登录接口")

        response = login.get("/api/search", params={"q": "登录", "page": 2, "page_size": 2})
        assert len(response.json()["items"]) == 2

    def test_invalid_page_returns_422(self, login: TestClient) -> None:
        response = login.get("/api/search", params={"q": "登录", "page": 0})
        assert response.status_code == 422

    def test_page_size_too_large_returns_422(self, login: TestClient) -> None:
        response = login.get("/api/search", params={"q": "登录", "page_size": 500})
        assert response.status_code == 422

    def test_query_too_long_returns_422(self, login: TestClient) -> None:
        response = login.get("/api/search", params={"q": "x" * 500})
        assert response.status_code == 422
