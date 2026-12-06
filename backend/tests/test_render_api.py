"""渲染接口测试（B8 API 层）。

覆盖：
- ``POST /api/render/preview`` 预览渲染
- ``POST /api/spaces/{key}/documents/{id}/publish`` 重新渲染并发布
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


def csrf_of(api_client: TestClient) -> str:
    """取 CSRF Token。"""
    return api_client.get("/api/auth/csrf").json()["csrf_token"]


def create_space(api_client: TestClient) -> dict[str, object]:
    """通过接口创建一个文档库。"""
    response = api_client.post(
        "/api/spaces",
        json={"space_name": "接口文档", "identify": "api-docs"},
        headers={"X-CSRF-Token": csrf_of(api_client)},
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_document(
    api_client: TestClient,
    name: str = "用户登录",
    markdown: str = "",
) -> dict[str, object]:
    """通过接口新建一篇文档。"""
    response = api_client.post(
        "/api/spaces/api-docs/documents",
        json={"document_name": name, "markdown": markdown},
        headers={"X-CSRF-Token": csrf_of(api_client)},
    )
    assert response.status_code == 201, response.text
    return response.json()


class TestPreview:
    """Markdown 预览渲染。"""

    def test_preview(self, api_client: TestClient) -> None:
        response = api_client.post("/api/render/preview", json={"markdown": "# 标题"})
        assert response.status_code == 200
        data = response.json()
        assert data["html"] == '<h1 id="标题">标题</h1>\n'
        assert data["toc"] == []

    def test_preview_with_toc(self, api_client: TestClient) -> None:
        response = api_client.post(
            "/api/render/preview",
            json={"markdown": "# 一\n\n## 二", "toc": True},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["toc"][0] == {"level": 1, "text": "一", "id": "一"}
        assert data["html"].startswith('<nav class="doc-toc">')

    def test_preview_empty(self, api_client: TestClient) -> None:
        response = api_client.post("/api/render/preview", json={"markdown": ""})
        assert response.status_code == 200
        assert response.json()["html"] == ""

    def test_preview_escapes_html(self, api_client: TestClient) -> None:
        response = api_client.post(
            "/api/render/preview",
            json={"markdown": "<script>alert(1)</script>"},
        )
        assert response.status_code == 200
        assert "<script>" not in response.json()["html"]

    def test_preview_requires_no_login(self, api_client: TestClient) -> None:
        """预览是纯计算，游客也可调用。"""
        guest = TestClient(api_client.app)
        response = guest.post("/api/render/preview", json={"markdown": "# 标题"})
        assert response.status_code == 200


class TestPublish:
    """重新渲染并发布。"""

    def test_publish(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "用户登录", "# 用户登录")
        response = login.post(
            f"/api/spaces/api-docs/documents/{created['document_id']}/publish",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert '<h1 id="用户登录">用户登录</h1>' in data["content"]

    def test_publish_keeps_version(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "用户登录", "# 用户登录")
        response = login.post(
            f"/api/spaces/api-docs/documents/{created['document_id']}/publish",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        detail = login.get(f"/api/spaces/api-docs/documents/{created['document_id']}").json()
        assert detail["version"] == created["version"]

    def test_publish_requires_login(self, login: TestClient) -> None:
        """未登录时发布被拒（401：未认证）。"""
        create_space(login)
        created = create_document(login)
        guest = TestClient(login.app)
        response = guest.post(
            f"/api/spaces/api-docs/documents/{created['document_id']}/publish",
        )
        assert response.status_code == 401

    def test_publish_requires_csrf(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login)
        response = login.post(f"/api/spaces/api-docs/documents/{created['document_id']}/publish")
        assert response.status_code == 403

    def test_publish_not_found(self, login: TestClient) -> None:
        create_space(login)
        response = login.post(
            "/api/spaces/api-docs/documents/99999/publish",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 404


class TestDocumentContentIntegration:
    """文档读写与渲染的联动。"""

    def test_create_renders_content(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "用户登录", "# 用户登录")
        assert '<h1 id="用户登录">用户登录</h1>' in created["content"]

    def test_update_rerenders_content(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "用户登录", "# 旧标题")
        response = login.put(
            f"/api/spaces/api-docs/documents/{created['document_id']}",
            json={"markdown": "# 新标题", "version": created["version"]},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        assert '<h1 id="新标题">新标题</h1>' in response.json()["content"]

    def test_update_name_only_keeps_content(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "用户登录", "# 用户登录")
        response = login.put(
            f"/api/spaces/api-docs/documents/{created['document_id']}",
            json={"document_name": "改个名", "version": created["version"]},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        assert '<h1 id="用户登录">用户登录</h1>' in response.json()["content"]
