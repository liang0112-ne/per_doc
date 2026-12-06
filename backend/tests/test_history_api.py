"""历史版本接口测试（B9 API 层）。

用 ``TestClient`` 打真实 HTTP 请求，覆盖历史版本模块 5 个接口的契约与权限。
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
    markdown: str = "# 用户登录\n\n原始正文",
    **overrides: object,
) -> dict[str, object]:
    """通过接口新建一篇文档。"""
    payload: dict[str, object] = {
        "document_name": name,
        "parent_id": 0,
        "markdown": markdown,
    }
    payload.update(overrides)
    response = api_client.post(
        "/api/spaces/api-docs/documents",
        json=payload,
        headers={"X-CSRF-Token": csrf_of(api_client)},
    )
    assert response.status_code == 201, response.text
    return response.json()


def update_document(
    api_client: TestClient,
    document_id: int,
    version: int,
    markdown: str,
    **overrides: object,
) -> dict[str, object]:
    """通过接口更新文档内容。"""
    payload: dict[str, object] = {"markdown": markdown, "version": version}
    payload.update(overrides)
    response = api_client.put(
        f"/api/spaces/api-docs/documents/{document_id}",
        json=payload,
        headers={"X-CSRF-Token": csrf_of(api_client)},
    )
    assert response.status_code == 200, response.text
    return response.json()


class TestListHistory:
    """历史版本列表。"""

    def test_list_empty(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        # 新建文档会写入首版快照，因此这里至少有一条
        response = login.get(f"/api/spaces/api-docs/documents/{document['document_id']}/history")
        assert response.status_code == 200
        body = response.json()
        assert body["total"] >= 1
        assert isinstance(body["items"], list)

    def test_list_after_update(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        update_document(login, document["document_id"], document["version"], "# 新内容")

        response = login.get(f"/api/spaces/api-docs/documents/{document['document_id']}/history")
        assert response.status_code == 200
        body = response.json()
        assert body["total"] >= 2

    def test_list_contains_modify_action(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        update_document(login, document["document_id"], document["version"], "# 新内容")

        response = login.get(f"/api/spaces/api-docs/documents/{document['document_id']}/history")
        actions = [item["action"] for item in response.json()["items"]]
        assert "create" in actions
        assert "modify" in actions

    def test_list_includes_modify_name(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)

        response = login.get(f"/api/spaces/api-docs/documents/{document['document_id']}/history")
        assert response.json()["items"][0]["modify_name"] == "admin"

    def test_list_document_not_found(self, login: TestClient) -> None:
        create_space(login)
        response = login.get("/api/spaces/api-docs/documents/99999/history")
        assert response.status_code == 404

    def test_list_pagination(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        for index in range(4):
            current = login.get(f"/api/spaces/api-docs/documents/{document['document_id']}").json()
            update_document(login, document["document_id"], current["version"], f"# 第 {index} 次")

        response = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history",
            params={"page": 1, "page_size": 2},
        )
        body = response.json()
        assert body["total"] >= 5
        assert len(body["items"]) == 2
        assert body["page_size"] == 2

    def test_list_space_not_found(self, login: TestClient) -> None:
        response = login.get("/api/spaces/no-such-space/documents/1/history")
        assert response.status_code == 404


class TestGetHistory:
    """历史版本详情。"""

    def test_get(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        history_id = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history"
        ).json()["items"][0]["history_id"]

        response = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history/{history_id}"
        )
        assert response.status_code == 200
        body = response.json()
        assert body["history_id"] == history_id
        assert body["markdown"] == "# 用户登录\n\n原始正文"

    def test_get_not_found(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        response = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history/99999"
        )
        assert response.status_code == 404


class TestRestoreHistory:
    """恢复历史版本。"""

    def test_restore(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        history_id = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history"
        ).json()["items"][0]["history_id"]

        update_document(login, document["document_id"], document["version"], "# 改过的内容")

        response = login.post(
            f"/api/spaces/api-docs/documents/{document['document_id']}"
            f"/history/{history_id}/restore",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["markdown"] == "# 用户登录\n\n原始正文"

    def test_restore_increments_version(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        history_id = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history"
        ).json()["items"][0]["history_id"]

        updated = update_document(
            login, document["document_id"], document["version"], "# 改过的内容"
        )

        response = login.post(
            f"/api/spaces/api-docs/documents/{document['document_id']}"
            f"/history/{history_id}/restore",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        assert response.json()["version"] == updated["version"] + 1

    def test_restore_requires_csrf(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        history_id = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history"
        ).json()["items"][0]["history_id"]

        response = login.post(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history/{history_id}/restore"
        )
        assert response.status_code == 403

    def test_restore_requires_login(self, login: TestClient, session: Session) -> None:
        """未登录用户不得恢复历史版本（401：未认证）。"""
        from app.main import app

        create_space(login)
        document = create_document(login)
        history_id = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history"
        ).json()["items"][0]["history_id"]

        app.dependency_overrides[get_db] = lambda: session
        with TestClient(app) as anonymous:
            response = anonymous.post(
                f"/api/spaces/api-docs/documents/{document['document_id']}"
                f"/history/{history_id}/restore",
                headers={"X-CSRF-Token": "x"},
            )
        assert response.status_code == 401

    def test_restore_history_not_found(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        response = login.post(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history/99999/restore",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 404


class TestDeleteHistory:
    """删除历史版本。"""

    def test_delete(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        history_id = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history"
        ).json()["items"][0]["history_id"]

        response = login.delete(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history/{history_id}",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 200
        assert response.json()["success"] is True

    def test_delete_requires_csrf(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        history_id = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history"
        ).json()["items"][0]["history_id"]

        response = login.delete(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history/{history_id}"
        )
        assert response.status_code == 403

    def test_delete_not_found(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        response = login.delete(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history/99999",
            headers={"X-CSRF-Token": csrf_of(login)},
        )
        assert response.status_code == 404


class TestCompareHistory:
    """版本对比。"""

    def test_compare(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        history_id = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history"
        ).json()["items"][0]["history_id"]

        update_document(
            login, document["document_id"], document["version"], "# 用户登录\n\n改过的正文"
        )

        response = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/compare/{history_id}"
        )
        assert response.status_code == 200
        body = response.json()
        assert body["history_id"] == history_id
        assert body["identical"] is False
        assert body["removed"] >= 1
        assert body["added"] >= 1
        assert len(body["lines"]) > 0

    def test_compare_identical(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        history_id = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/history"
        ).json()["items"][0]["history_id"]

        response = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/compare/{history_id}"
        )
        assert response.status_code == 200
        assert response.json()["identical"] is True

    def test_compare_not_found(self, login: TestClient) -> None:
        create_space(login)
        document = create_document(login)
        response = login.get(
            f"/api/spaces/api-docs/documents/{document['document_id']}/compare/99999"
        )
        assert response.status_code == 404
