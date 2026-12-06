"""文档接口测试（B7 API 层）。

用 ``TestClient`` 打真实 HTTP 请求，覆盖文档模块 7 个接口的契约与权限。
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
    name: str = "用户登录",
    parent_id: int = 0,
    **overrides: object,
) -> dict[str, object]:
    """通过接口新建一篇文档。"""
    payload: dict[str, object] = {"document_name": name, "parent_id": parent_id}
    payload.update(overrides)
    response = api_client.post(
        "/api/spaces/api-docs/documents",
        json=payload,
        headers={"X-CSRF-Token": csrf_of(api_client)},
    )
    assert response.status_code == 201, response.text
    return response.json()


class TestCreateDocument:
    """新建文档。"""

    def test_create(self, login: TestClient) -> None:
        create_space(login)
        response = login.post(
            "/api/spaces/api-docs/documents",
            json={"document_name": "User Login", "markdown": "## 说明"},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 201
        data = response.json()
        assert data["document_name"] == "User Login"
        assert data["markdown"] == "## 说明"
        assert data["version"] == 1
        assert data["identify"] == "user-login"

    def test_create_with_chinese_name_generates_identify(self, login: TestClient) -> None:
        create_space(login)
        response = login.post(
            "/api/spaces/api-docs/documents",
            json={"document_name": "用户登录"},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 201
        # 中文名无法转出 ASCII 标识，退化为「前缀 + 随机后缀」
        assert response.json()["identify"].startswith("doc-")

    def test_create_requires_login(self, login: TestClient) -> None:
        """未登录时建文档被拒（401：未认证）。"""
        create_space(login)
        guest = TestClient(login.app)
        response = guest.post(
            "/api/spaces/api-docs/documents",
            json={"document_name": "非法"},
        )
        assert response.status_code == 401

    def test_create_requires_csrf(self, login: TestClient) -> None:
        create_space(login)
        response = login.post(
            "/api/spaces/api-docs/documents",
            json={"document_name": "缺 token"},
        )
        assert response.status_code == 403

    def test_create_with_invalid_name(self, login: TestClient) -> None:
        create_space(login)
        response = login.post(
            "/api/spaces/api-docs/documents",
            json={"document_name": "   "},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 422

    def test_create_conflict_identify(self, login: TestClient) -> None:
        create_space(login)
        create_document(login, identify="dup")
        response = login.post(
            "/api/spaces/api-docs/documents",
            json={"document_name": "另一个", "identify": "dup"},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 409


class TestListDocuments:
    """文档列表。"""

    def test_list(self, login: TestClient) -> None:
        create_space(login)
        create_document(login, "一")
        create_document(login, "二")
        response = login.get("/api/spaces/api-docs/documents")
        assert response.status_code == 200
        assert len(response.json()) == 4  # 根节点 + 空白文档 + 两篇

    def test_list_by_parent(self, login: TestClient) -> None:
        create_space(login)
        parent = create_document(login, "父")
        create_document(login, "子", parent_id=int(parent["document_id"]))
        response = login.get(
            "/api/spaces/api-docs/documents",
            params={"parent_id": int(parent["document_id"])},
        )
        assert response.status_code == 200
        names = [item["document_name"] for item in response.json()]
        assert names == ["子"]

    def test_guest_requires_login(self, login: TestClient) -> None:
        """默认要求登录：游客读取文档列表返回 401。"""
        create_space(login)
        guest = TestClient(login.app)
        assert guest.get("/api/spaces/api-docs/documents").status_code == 401

    def test_guest_can_read_public(self, login: TestClient, allow_guest_read: None) -> None:
        """关闭强制登录后，游客可读公开库的文档列表。"""
        create_space(login)
        guest = TestClient(login.app)
        assert guest.get("/api/spaces/api-docs/documents").status_code == 200

    def test_guest_denied_for_private(self, login: TestClient, allow_guest_read: None) -> None:
        create_space(login, is_private=1, access_password="secret123")
        guest = TestClient(login.app)
        assert guest.get("/api/spaces/api-docs/documents").status_code == 403


class TestGetDocument:
    """文档详情。"""

    def test_get(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "用户登录", markdown="# 标题")
        response = login.get(f"/api/spaces/api-docs/documents/{created['document_id']}")
        assert response.status_code == 200
        assert response.json()["markdown"] == "# 标题"

    def test_get_not_found(self, login: TestClient) -> None:
        create_space(login)
        assert login.get("/api/spaces/api-docs/documents/99999").status_code == 404

    def test_get_space_not_found(self, login: TestClient) -> None:
        assert login.get("/api/spaces/missing/documents/1").status_code == 404


class TestUpdateDocument:
    """更新文档。"""

    def test_update(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "用户登录", markdown="旧")
        response = login.put(
            f"/api/spaces/api-docs/documents/{created['document_id']}",
            json={"markdown": "新", "version": created["version"]},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["markdown"] == "新"
        assert data["version"] == created["version"] + 1

    def test_update_version_conflict(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "用户登录")
        response = login.put(
            f"/api/spaces/api-docs/documents/{created['document_id']}",
            json={"markdown": "新", "version": int(created["version"]) + 3},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 409

    def test_update_requires_version(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "用户登录")
        response = login.put(
            f"/api/spaces/api-docs/documents/{created['document_id']}",
            json={"markdown": "新"},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 422

    def test_update_requires_csrf(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "用户登录")
        response = login.put(
            f"/api/spaces/api-docs/documents/{created['document_id']}",
            json={"markdown": "新", "version": created["version"]},
        )
        assert response.status_code == 403


class TestUpdateDocumentLite:
    """更新文档的轻量响应（``lite=true``）。

    用途：自动保存是高频操作，完整响应会把整篇正文与渲染 HTML 传回浏览器，
    解析发生在主线程，会卡住用户下一次按键。轻量响应只回传必要字段。
    """

    def test_lite_returns_minimal_fields(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "用户登录", markdown="旧")
        response = login.put(
            f"/api/spaces/api-docs/documents/{created['document_id']}",
            params={"lite": "true"},
            json={"markdown": "新", "version": created["version"]},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["document_id"] == created["document_id"]
        assert data["document_name"] == "用户登录"
        assert data["version"] == created["version"] + 1

    def test_lite_omits_heavy_fields(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "用户登录", markdown="旧")
        response = login.put(
            f"/api/spaces/api-docs/documents/{created['document_id']}",
            params={"lite": "true"},
            json={"markdown": "新", "version": created["version"]},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        data = response.json()
        # 正文与渲染 HTML 不应出现在轻量响应里
        assert "markdown" not in data
        assert "content" not in data

    def test_lite_persists_content(self, login: TestClient) -> None:
        """轻量响应只是少返回字段，正文仍必须真正落库。"""
        create_space(login)
        created = create_document(login, "用户登录", markdown="旧")
        login.put(
            f"/api/spaces/api-docs/documents/{created['document_id']}",
            params={"lite": "true"},
            json={"markdown": "新", "version": created["version"]},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        detail = login.get(f"/api/spaces/api-docs/documents/{created['document_id']}")
        assert detail.status_code == 200
        assert detail.json()["markdown"] == "新"

    def test_lite_still_enforces_version(self, login: TestClient) -> None:
        """轻量模式同样受乐观锁保护。"""
        create_space(login)
        created = create_document(login, "用户登录")
        response = login.put(
            f"/api/spaces/api-docs/documents/{created['document_id']}",
            params={"lite": "true"},
            json={"markdown": "新", "version": int(created["version"]) + 3},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 409

    def test_default_response_keeps_full_document(self, login: TestClient) -> None:
        """不带 lite 时行为不变，仍返回完整文档。"""
        create_space(login)
        created = create_document(login, "用户登录", markdown="旧")
        response = login.put(
            f"/api/spaces/api-docs/documents/{created['document_id']}",
            json={"markdown": "新", "version": created["version"]},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["markdown"] == "新"
        assert data["content"] is not None


class TestDeleteDocument:
    """删除文档。"""

    def test_delete(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "待删除")
        response = login.delete(
            f"/api/spaces/api-docs/documents/{created['document_id']}",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        assert response.json()["success"] is True
        assert (
            login.get(f"/api/spaces/api-docs/documents/{created['document_id']}").status_code == 404
        )

    def test_delete_removes_children(self, login: TestClient) -> None:
        create_space(login)
        parent = create_document(login, "父")
        child = create_document(login, "子", parent_id=int(parent["document_id"]))
        login.delete(
            f"/api/spaces/api-docs/documents/{parent['document_id']}",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert (
            login.get(f"/api/spaces/api-docs/documents/{child['document_id']}").status_code == 404
        )

    def test_delete_root_rejected(self, login: TestClient) -> None:
        create_space(login)
        tree = login.get("/api/spaces/api-docs/tree").json()
        root_id = tree["tree"][0]["document_id"]
        response = login.delete(
            f"/api/spaces/api-docs/documents/{root_id}",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 400


class TestMoveDocument:
    """移动文档。"""

    def test_move(self, login: TestClient) -> None:
        create_space(login)
        target = create_document(login, "目标目录")
        moving = create_document(login, "待移动")
        response = login.post(
            f"/api/spaces/api-docs/documents/{moving['document_id']}/move",
            json={"parent_id": int(target["document_id"])},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        assert response.json()["parent_id"] == int(target["document_id"])

    def test_move_into_self_rejected(self, login: TestClient) -> None:
        create_space(login)
        parent = create_document(login, "父")
        response = login.post(
            f"/api/spaces/api-docs/documents/{parent['document_id']}/move",
            json={"parent_id": int(parent["document_id"])},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 400

    def test_move_requires_csrf(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "待移动")
        response = login.post(
            f"/api/spaces/api-docs/documents/{created['document_id']}/move",
            json={"parent_id": 0},
        )
        assert response.status_code == 403


class TestOpenState:
    """展开状态。"""

    def test_set_open(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "目录")
        response = login.post(
            f"/api/spaces/api-docs/documents/{created['document_id']}/open",
            params={"is_open": 1},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        assert response.json()["is_open"] == 1

    def test_invalid_is_open(self, login: TestClient) -> None:
        create_space(login)
        created = create_document(login, "目录")
        response = login.post(
            f"/api/spaces/api-docs/documents/{created['document_id']}/open",
            params={"is_open": 5},
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 422
