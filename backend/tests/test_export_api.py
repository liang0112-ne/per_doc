"""B12 导出接口测试。

用 ``TestClient`` 打真实 HTTP 请求，覆盖导出接口的契约与权限。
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


def create_document(api_client: TestClient, markdown: str = "# 用户登录\n\n正文内容") -> dict:
    """通过接口新建一篇文档。"""
    response = api_client.post(
        "/api/spaces/api-docs/documents",
        json={"document_name": "用户登录", "markdown": markdown},
        headers={"X-CSRF-Token": csrf_of(api_client)},
    )
    assert response.status_code == 201, response.text
    return response.json()


class TestFormats:
    """格式查询接口。"""

    def test_formats_returns_pdf(self, login: TestClient) -> None:
        response = login.get("/api/export/formats")
        assert response.status_code == 200
        body = response.json()
        assert "pdf" in body["formats"]
        assert body["enabled"] is True

    def test_formats_public(self, anonymous: TestClient) -> None:
        response = anonymous.get("/api/export/formats")
        assert response.status_code == 200


class TestDisabled:
    """导出开关关闭时的行为。"""

    def test_export_rejected_when_disabled(
        self, monkeypatch: pytest.MonkeyPatch, login: TestClient
    ) -> None:
        from app.core.config import get_settings

        monkeypatch.setenv("PER_DOC_ENABLE_EXPORT", "false")
        get_settings.cache_clear()
        try:
            create_space(login)
            response = login.get("/api/spaces/api-docs/export")
            assert response.status_code == 400
            assert response.json()["code"] == 4000
        finally:
            get_settings.cache_clear()

    def test_formats_reports_disabled(
        self, monkeypatch: pytest.MonkeyPatch, login: TestClient
    ) -> None:
        from app.core.config import get_settings

        monkeypatch.setenv("PER_DOC_ENABLE_EXPORT", "false")
        get_settings.cache_clear()
        try:
            response = login.get("/api/export/formats")
            assert response.status_code == 200
            assert response.json()["enabled"] is False
        finally:
            get_settings.cache_clear()


class TestExportSpace:
    """文档库导出。"""

    def test_export_returns_pdf(self, login: TestClient) -> None:
        create_space(login)
        create_document(login)
        response = login.get("/api/spaces/api-docs/export")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.content.startswith(b"%PDF-")

    def test_export_sets_filename(self, login: TestClient) -> None:
        create_space(login)
        response = login.get("/api/spaces/api-docs/export")
        disposition = response.headers.get("content-disposition", "")
        assert "filename" in disposition
        assert "attachment" in disposition

    def test_export_empty_space(self, login: TestClient) -> None:
        create_space(login)
        response = login.get("/api/spaces/api-docs/export")
        assert response.status_code == 200
        assert response.content.startswith(b"%PDF-")

    def test_export_unknown_space_returns_404(self, login: TestClient) -> None:
        response = login.get("/api/spaces/no-such/export")
        assert response.status_code == 404

    def test_guest_requires_login(self, login: TestClient, anonymous: TestClient) -> None:
        """默认要求登录：游客导出返回 401。"""
        create_space(login)
        create_document(login)
        response = anonymous.get("/api/spaces/api-docs/export")
        assert response.status_code == 401

    def test_guest_can_export_public_space(
        self, login: TestClient, anonymous: TestClient, allow_guest_read: None
    ) -> None:
        """关闭强制登录后，游客可导出公开库。"""
        create_space(login)
        create_document(login)
        response = anonymous.get("/api/spaces/api-docs/export")
        assert response.status_code == 200
        assert response.content.startswith(b"%PDF-")

    def test_guest_cannot_export_private_space(
        self, login: TestClient, anonymous: TestClient, allow_guest_read: None
    ) -> None:
        create_space(login, is_private=1, access_password="secret")
        response = anonymous.get("/api/spaces/api-docs/export")
        assert response.status_code == 403

    def test_guest_with_access_password_can_export(
        self, login: TestClient, anonymous: TestClient, allow_guest_read: None
    ) -> None:
        create_space(login, is_private=1, access_password="secret")
        denied = anonymous.get("/api/spaces/api-docs/export")
        assert denied.status_code == 403

        granted = anonymous.post("/api/spaces/api-docs/access", json={"password": "secret"})
        assert granted.status_code == 200

        response = anonymous.get("/api/spaces/api-docs/export")
        assert response.status_code == 200
        assert response.content.startswith(b"%PDF-")


class TestExportDocument:
    """单文档导出。"""

    def test_export_document_returns_pdf(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        response = login.get(f"/api/spaces/api-docs/documents/{document['document_id']}/export")
        assert response.status_code == 200
        assert response.content.startswith(b"%PDF-")

    def test_export_document_sets_filename(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        response = login.get(f"/api/spaces/api-docs/documents/{document['document_id']}/export")
        assert "filename" in response.headers.get("content-disposition", "")

    def test_export_document_missing_returns_404(self, login: TestClient) -> None:
        create_space(login)
        response = login.get("/api/spaces/api-docs/documents/999999/export")
        assert response.status_code == 404

    def test_export_document_unknown_space_returns_404(self, login: TestClient) -> None:
        response = login.get("/api/spaces/no-such/documents/1/export")
        assert response.status_code == 404

    def test_guest_cannot_export_private_document(
        self, login: TestClient, anonymous: TestClient, allow_guest_read: None
    ) -> None:
        create_space(login, is_private=1, access_password="secret")
        document = create_document(login)
        response = anonymous.get(f"/api/spaces/api-docs/documents/{document['document_id']}/export")
        assert response.status_code == 403
