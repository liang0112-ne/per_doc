"""B11 附件接口测试。

用 ``TestClient`` 打真实 HTTP 请求，覆盖上传、下载、删除、列表的契约与权限。
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.deps import get_db
from app.core.security import hash_password
from app.models.attachment import Attachment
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


def upload(
    api_client: TestClient,
    filename: str = "说明.md",
    content: bytes = b"hello",
    space: str = "api-docs",
    document_id: int | None = None,
) -> dict[str, object]:
    """通过接口上传附件。"""
    data: dict[str, object] = {"space": space}
    if document_id is not None:
        data["document_id"] = str(document_id)
    response = api_client.post(
        "/api/attachments",
        files={"file": (filename, content, "application/octet-stream")},
        data=data,
        headers={"X-CSRF-Token": csrf_of(api_client)},
    )
    assert response.status_code == 201, response.text
    return response.json()


class TestUpload:
    """上传接口。"""

    def test_upload_returns_attachment(self, login: TestClient) -> None:
        create_space(login)
        body = upload(login)
        assert body["file_name"] == "说明.md"
        assert body["file_size"] == 5.0
        assert body["file_ext"] == ".md"
        assert body["document_id"] is None

    def test_upload_requires_login(self, anonymous: TestClient) -> None:
        response = anonymous.post(
            "/api/attachments",
            files={"file": ("a.md", b"x", "application/octet-stream")},
            data={"space": "api-docs"},
        )
        assert response.status_code in (401, 403)

    def test_upload_requires_csrf(self, login: TestClient) -> None:
        create_space(login)
        response = login.post(
            "/api/attachments",
            files={"file": ("a.md", b"x", "application/octet-stream")},
            data={"space": "api-docs"},
        )
        assert response.status_code == 403

    def test_upload_rejects_bad_extension(self, login: TestClient) -> None:
        create_space(login)
        response = login.post(
            "/api/attachments",
            files={"file": ("evil.exe", b"x", "application/octet-stream")},
            data={"space": "api-docs"},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 400
        assert response.json()["code"] == 4000

    def test_upload_rejects_empty_file(self, login: TestClient) -> None:
        create_space(login)
        response = login.post(
            "/api/attachments",
            files={"file": ("a.md", b"", "application/octet-stream")},
            data={"space": "api-docs"},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 400

    def test_upload_unknown_space_returns_404(self, login: TestClient) -> None:
        response = login.post(
            "/api/attachments",
            files={"file": ("a.md", b"x", "application/octet-stream")},
            data={"space": "no-such"},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 404

    def test_upload_without_file_returns_422(self, login: TestClient) -> None:
        create_space(login)
        response = login.post(
            "/api/attachments",
            data={"space": "api-docs"},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 422


class TestDownload:
    """下载与元信息。"""

    def test_download_returns_content(self, login: TestClient) -> None:
        create_space(login)
        attachment = upload(login, content=b"attachment-body")
        response = login.get(f"/api/attachments/{attachment['attachment_id']}/download")
        assert response.status_code == 200
        assert response.content == b"attachment-body"

    def test_download_sets_filename(self, login: TestClient) -> None:
        create_space(login)
        attachment = upload(login, filename="说明.md")
        response = login.get(f"/api/attachments/{attachment['attachment_id']}/download")
        assert "filename" in response.headers.get("content-disposition", "")

    def test_get_attachment_returns_meta(self, login: TestClient) -> None:
        create_space(login)
        attachment = upload(login)
        response = login.get(f"/api/attachments/{attachment['attachment_id']}")
        assert response.status_code == 200
        assert response.json()["file_name"] == "说明.md"

    def test_download_missing_returns_404(self, login: TestClient) -> None:
        response = login.get("/api/attachments/999999/download")
        assert response.status_code == 404

    def test_guest_requires_login(
        self, login: TestClient, anonymous: TestClient
    ) -> None:
        """默认要求登录：游客下载附件返回 401。"""
        create_space(login)
        attachment = upload(login, content=b"public-body")
        response = anonymous.get(f"/api/attachments/{attachment['attachment_id']}/download")
        assert response.status_code == 401

    def test_guest_can_download_public_space(
        self, login: TestClient, anonymous: TestClient, allow_guest_read: None
    ) -> None:
        """关闭强制登录后，游客可下载公开库的附件。"""
        create_space(login)
        attachment = upload(login, content=b"public-body")
        response = anonymous.get(f"/api/attachments/{attachment['attachment_id']}/download")
        assert response.status_code == 200
        assert response.content == b"public-body"


class TestVisibility:
    """私有库附件的可见性。"""

    def test_guest_cannot_download_private_space(
        self, login: TestClient, anonymous: TestClient, allow_guest_read: None
    ) -> None:
        create_space(login, is_private=1, access_password="secret")
        attachment = upload(login, space="api-docs")
        response = anonymous.get(f"/api/attachments/{attachment['attachment_id']}/download")
        assert response.status_code == 403

    def test_guest_with_access_password_can_download(
        self, login: TestClient, anonymous: TestClient, allow_guest_read: None
    ) -> None:
        create_space(login, is_private=1, access_password="secret")
        attachment = upload(login, space="api-docs")

        denied = anonymous.get(f"/api/attachments/{attachment['attachment_id']}/download")
        assert denied.status_code == 403

        granted = anonymous.post("/api/spaces/api-docs/access", json={"password": "secret"})
        assert granted.status_code == 200

        response = anonymous.get(f"/api/attachments/{attachment['attachment_id']}/download")
        assert response.status_code == 200


class TestList:
    """附件列表。"""

    def test_list_empty(self, login: TestClient) -> None:
        create_space(login)
        response = login.get("/api/spaces/api-docs/attachments")
        assert response.status_code == 200
        assert response.json()["total"] == 0

    def test_list_contains_uploaded(self, login: TestClient) -> None:
        create_space(login)
        upload(login, filename="a.md")
        upload(login, filename="b.md")
        body = login.get("/api/spaces/api-docs/attachments").json()
        assert body["total"] == 2
        assert {item["file_name"] for item in body["items"]} == {"a.md", "b.md"}

    def test_list_filters_by_document(self, login: TestClient) -> None:
        create_space(login)
        document = login.post(
            "/api/spaces/api-docs/documents",
            json={"document_name": "文档"},
            headers={"X-CSRF-Token": csrf_of(login)},
        ).json()
        upload(login, filename="a.md", document_id=document["document_id"])
        upload(login, filename="b.md")

        body = login.get(
            "/api/spaces/api-docs/attachments",
            params={"document_id": document["document_id"]},
        ).json()
        assert body["total"] == 1
        assert body["items"][0]["file_name"] == "a.md"

    def test_guest_cannot_list_private_space(
        self, login: TestClient, anonymous: TestClient, allow_guest_read: None
    ) -> None:
        create_space(login, is_private=1, access_password="secret")
        response = anonymous.get("/api/spaces/api-docs/attachments")
        assert response.status_code == 403


class TestDelete:
    """删除附件。"""

    def test_delete_removes_attachment(self, login: TestClient) -> None:
        create_space(login)
        attachment = upload(login)
        response = login.delete(
            f"/api/attachments/{attachment['attachment_id']}",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        assert response.json()["success"] is True
        assert login.get(f"/api/attachments/{attachment['attachment_id']}").status_code == 404

    def test_delete_requires_csrf(self, login: TestClient) -> None:
        create_space(login)
        attachment = upload(login)
        response = login.delete(f"/api/attachments/{attachment['attachment_id']}")
        assert response.status_code == 403

    def test_delete_requires_login(self, anonymous: TestClient) -> None:
        """未登录时删附件被拒（401：未认证）。"""
        response = anonymous.delete("/api/attachments/1")
        assert response.status_code == 401

    def test_delete_missing_returns_404(self, login: TestClient) -> None:
        response = login.delete(
            "/api/attachments/999999",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 404

    def test_delete_denied_for_normal_user(self, session: Session, login: TestClient) -> None:
        """普通用户不能删除附件 —— 附件删除属于内容写操作，仅管理员可用。"""
        from app.core.security import hash_password as hash_pwd

        create_space(login)
        attachment = upload(login)

        other = Member(
            account="other",
            real_name="其他人",
            password=hash_pwd("other123"),
            status=0,
        )
        session.add(other)
        session.commit()

        response = login.post(
            "/api/auth/login",
            json={"account": "other", "password": "other123"},
        )
        assert response.status_code == 200

        response = login.delete(
            f"/api/attachments/{attachment['attachment_id']}",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 403


class TestCascadeCleanup:
    """文档 / 文档库删除时的附件清理。"""

    def test_document_delete_removes_attachment(self, session: Session, login: TestClient) -> None:
        from app.core.config import settings

        create_space(login)
        document = login.post(
            "/api/spaces/api-docs/documents",
            json={"document_name": "文档"},
            headers={"X-CSRF-Token": csrf_of(login)},
        ).json()
        attachment = upload(login, document_id=document["document_id"])
        stored = settings.upload_path / _file_path_of(session, attachment)
        assert stored.is_file()

        response = login.delete(
            f"/api/spaces/api-docs/documents/{document['document_id']}",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        assert not stored.exists()

    def test_space_delete_removes_attachment(self, session: Session, login: TestClient) -> None:
        from app.core.config import settings

        create_space(login)
        attachment = upload(login)
        stored = settings.upload_path / _file_path_of(session, attachment)
        assert stored.is_file()

        response = login.delete(
            "/api/spaces/api-docs",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        assert not stored.exists()


def _file_path_of(session: Session, attachment: dict[str, object]) -> str:
    """取附件记录中的相对存储路径（该字段不对外暴露，只在测试中直查数据库）。"""
    record = session.get(Attachment, int(attachment["attachment_id"]))
    assert record is not None
    return record.file_path
