"""两级身份模型的接口测试。

per_doc 的身份模型只有两级：

- **管理员** —— 账号在 ``md_options.admin_accounts`` 白名单中。
  可写全部内容（文档 / 文档库 / 附件 / 历史版本），并可进入后台管理。
- **普通用户** —— 其余已登录账号。只读全部内容，仅可修改自己的账号资料。

本文件锁定该模型的边界：
- 普通用户对每个写接口都应被拒（403）；
- 普通用户对每个读接口都应放行（200）；
- 未登录者对写接口被拒（401，未认证）；
- 首个注册账号自动获得管理员资格。
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.deps import get_db
from app.core.security import hash_password
from app.models.member import Member
from app.models.option import Option


@pytest.fixture()
def api_client(session: Session) -> Generator[TestClient, None, None]:
    """把 ``get_db`` 覆盖到测试 Session 上。

    注意：``TestClient`` 自带 Cookie jar，登录一个账号会覆盖另一个账号的会话。
    因此需要「管理员客户端」与「普通用户客户端」并存时，各自在
    ``admin_client`` / ``normal_client`` 夹具里创建独立实例。
    """
    from app.main import app

    app.dependency_overrides[get_db] = lambda: session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def _login_as(session: Session, account: str, password: str) -> TestClient:
    """建一个独立的已登录客户端。

    每个客户端有自己的 Cookie jar，互不干扰 —— 管理员与普通用户必须
    在不同的客户端上验证，否则后登录的会顶掉前一个的会话。
    """
    from app.main import app

    app.dependency_overrides[get_db] = lambda: session
    client = TestClient(app)
    response = client.post("/api/auth/login", json={"account": account, "password": password})
    assert response.status_code == 200, response.text
    return client


@pytest.fixture()
def admin(session: Session) -> Member:
    """管理员账号（在白名单中）。"""
    user = Member(
        account="boss",
        real_name="站长",
        password=hash_password("boss123456"),
        status=0,
    )
    session.add(user)
    session.add(Option(option_key="admin_accounts", option_value="boss"))
    session.commit()
    session.refresh(user)
    return user


@pytest.fixture()
def normal(session: Session) -> Member:
    """普通用户账号（不在白名单中）。"""
    user = Member(
        account="reader",
        real_name="只读用户",
        password=hash_password("reader123456"),
        status=0,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@pytest.fixture()
def admin_client(session: Session, admin: Member) -> Generator[TestClient, None, None]:
    """已登录的管理员客户端。"""
    client = _login_as(session, "boss", "boss123456")
    yield client
    client.close()


@pytest.fixture()
def normal_client(session: Session, normal: Member) -> Generator[TestClient, None, None]:
    """已登录的普通用户客户端。"""
    client = _login_as(session, "reader", "reader123456")
    yield client
    client.close()


def csrf_of(client: TestClient) -> str:
    """取 CSRF Token。"""
    return client.get("/api/auth/csrf").json()["csrf_token"]


def create_space(client: TestClient) -> dict[str, object]:
    """建一个文档库（需管理员）。"""
    response = client.post(
        "/api/spaces",
        json={"space_name": "只读测试库", "identify": "readonly-docs"},
        headers={"X-CSRF-Token": csrf_of(client)},
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_document(client: TestClient) -> dict[str, object]:
    """建一篇文档（需管理员）。"""
    response = client.post(
        "/api/spaces/readonly-docs/documents",
        json={"document_name": "只读文档"},
        headers={"X-CSRF-Token": csrf_of(client)},
    )
    assert response.status_code == 201, response.text
    return response.json()


class TestNormalUserCanRead:
    """普通用户可读全部内容。"""

    def test_can_list_spaces(self, admin_client: TestClient, normal_client: TestClient) -> None:
        create_space(admin_client)
        response = normal_client.get("/api/spaces")
        assert response.status_code == 200
        assert response.json()["total"] == 1

    def test_can_read_tree(self, admin_client: TestClient, normal_client: TestClient) -> None:
        create_space(admin_client)
        create_document(admin_client)
        response = normal_client.get("/api/spaces/readonly-docs/tree")
        assert response.status_code == 200

    def test_can_read_document(self, admin_client: TestClient, normal_client: TestClient) -> None:
        create_space(admin_client)
        document = create_document(admin_client)
        response = normal_client.get(
            f"/api/spaces/readonly-docs/documents/{document['document_id']}"
        )
        assert response.status_code == 200

    def test_can_search(self, admin_client: TestClient, normal_client: TestClient) -> None:
        create_space(admin_client)
        create_document(admin_client)
        response = normal_client.get("/api/search", params={"q": "只读"})
        assert response.status_code == 200

    def test_can_read_history_list(self, admin_client: TestClient, normal_client: TestClient) -> None:
        create_space(admin_client)
        document = create_document(admin_client)
        response = normal_client.get(
            f"/api/spaces/readonly-docs/documents/{document['document_id']}/history"
        )
        assert response.status_code == 200


class TestNormalUserCannotWrite:
    """普通用户不能写内容。"""

    def test_cannot_create_space(self, normal_client: TestClient) -> None:
        response = normal_client.post(
            "/api/spaces",
            json={"space_name": "偷偷建库", "identify": "sneaky"},
            headers={"X-CSRF-Token": csrf_of(normal_client)},
        )
        assert response.status_code == 403

    def test_cannot_update_space(
        self, admin_client: TestClient, normal_client: TestClient
    ) -> None:
        create_space(admin_client)
        response = normal_client.put(
            "/api/spaces/readonly-docs",
            json={"space_name": "改名"},
            headers={"X-CSRF-Token": csrf_of(normal_client)},
        )
        assert response.status_code == 403

    def test_cannot_delete_space(
        self, admin_client: TestClient, normal_client: TestClient
    ) -> None:
        create_space(admin_client)
        response = normal_client.delete(
            "/api/spaces/readonly-docs",
            headers={"X-CSRF-Token": csrf_of(normal_client)},
        )
        assert response.status_code == 403

    def test_cannot_create_document(self, admin_client: TestClient, normal_client: TestClient) -> None:
        create_space(admin_client)
        response = normal_client.post(
            "/api/spaces/readonly-docs/documents",
            json={"document_name": "偷偷新建"},
            headers={"X-CSRF-Token": csrf_of(normal_client)},
        )
        assert response.status_code == 403

    def test_cannot_update_document(
        self, admin_client: TestClient, normal_client: TestClient
    ) -> None:
        create_space(admin_client)
        document = create_document(admin_client)
        response = normal_client.put(
            f"/api/spaces/readonly-docs/documents/{document['document_id']}",
            json={"markdown": "篡改", "version": document["version"]},
            headers={"X-CSRF-Token": csrf_of(normal_client)},
        )
        assert response.status_code == 403

    def test_cannot_delete_document(
        self, admin_client: TestClient, normal_client: TestClient
    ) -> None:
        create_space(admin_client)
        document = create_document(admin_client)
        response = normal_client.delete(
            f"/api/spaces/readonly-docs/documents/{document['document_id']}",
            headers={"X-CSRF-Token": csrf_of(normal_client)},
        )
        assert response.status_code == 403

    def test_cannot_move_document(
        self, admin_client: TestClient, normal_client: TestClient
    ) -> None:
        create_space(admin_client)
        document = create_document(admin_client)
        response = normal_client.post(
            f"/api/spaces/readonly-docs/documents/{document['document_id']}/move",
            json={"parent_id": 0},
            headers={"X-CSRF-Token": csrf_of(normal_client)},
        )
        assert response.status_code == 403

    def test_cannot_publish_document(
        self, admin_client: TestClient, normal_client: TestClient
    ) -> None:
        create_space(admin_client)
        document = create_document(admin_client)
        response = normal_client.post(
            f"/api/spaces/readonly-docs/documents/{document['document_id']}/publish",
            headers={"X-CSRF-Token": csrf_of(normal_client)},
        )
        assert response.status_code == 403

    def test_cannot_upload_attachment(
        self, admin_client: TestClient, normal_client: TestClient
    ) -> None:
        create_space(admin_client)
        response = normal_client.post(
            "/api/attachments",
            files={"file": ("a.md", b"x", "application/octet-stream")},
            data={"space": "readonly-docs"},
            headers={"X-CSRF-Token": csrf_of(normal_client)},
        )
        assert response.status_code == 403

    def test_cannot_restore_history(
        self, admin_client: TestClient, normal_client: TestClient
    ) -> None:
        create_space(admin_client)
        document = create_document(admin_client)
        history_id = admin_client.get(
            f"/api/spaces/readonly-docs/documents/{document['document_id']}/history"
        ).json()["items"][0]["history_id"]
        response = normal_client.post(
            f"/api/spaces/readonly-docs/documents/{document['document_id']}"
            f"/history/{history_id}/restore",
            headers={"X-CSRF-Token": csrf_of(normal_client)},
        )
        assert response.status_code == 403

    def test_cannot_delete_history(
        self, admin_client: TestClient, normal_client: TestClient
    ) -> None:
        create_space(admin_client)
        document = create_document(admin_client)
        history_id = admin_client.get(
            f"/api/spaces/readonly-docs/documents/{document['document_id']}/history"
        ).json()["items"][0]["history_id"]
        response = normal_client.delete(
            f"/api/spaces/readonly-docs/documents/{document['document_id']}"
            f"/history/{history_id}",
            headers={"X-CSRF-Token": csrf_of(normal_client)},
        )
        assert response.status_code == 403


class TestNormalUserCanSetExpandState:
    """展开状态是浏览偏好，普通用户也能改。"""

    def test_can_set_open_state(
        self, admin_client: TestClient, normal_client: TestClient
    ) -> None:
        create_space(admin_client)
        document = create_document(admin_client)
        response = normal_client.post(
            f"/api/spaces/readonly-docs/documents/{document['document_id']}/open",
            params={"is_open": 1},
            headers={"X-CSRF-Token": csrf_of(normal_client)},
        )
        assert response.status_code == 200


class TestNormalUserCanManageSelf:
    """普通用户仍可修改自己的账号资料。"""

    def test_can_change_own_password(self, normal_client: TestClient) -> None:
        response = normal_client.put(
            "/api/auth/password",
            json={
                "old_password": "reader123456",
                "new_password": "newreader123456",
                "new_password_confirm": "newreader123456",
            },
            headers={"X-CSRF-Token": csrf_of(normal_client)},
        )
        assert response.status_code == 200

    def test_is_admin_flag_is_false(self, normal_client: TestClient) -> None:
        response = normal_client.get("/api/auth/me")
        assert response.status_code == 200
        assert response.json()["is_admin"] is False


class TestGuestCannotWrite:
    """未登录者对写接口一律被拒（401，未认证）。"""

    def test_create_document_denied(self, admin_client: TestClient) -> None:
        create_space(admin_client)
        guest = TestClient(admin_client.app)
        response = guest.post(
            "/api/spaces/readonly-docs/documents",
            json={"document_name": "游客新建"},
        )
        assert response.status_code == 401


class TestFirstRegisteredAccountIsAdmin:
    """库中首个账号自动获得管理员资格（兜底）。"""

    def test_first_registration_grants_admin(self, api_client: TestClient) -> None:
        response = api_client.post(
            "/api/auth/register",
            json={
                "account": "founder",
                "password": "founder123456",
                "password_confirm": "founder123456",
                "real_name": "创始人",
            },
            headers={"X-CSRF-Token": csrf_of(api_client)},
        )
        assert response.status_code == 201, response.text

        login = api_client.post(
            "/api/auth/login", json={"account": "founder", "password": "founder123456"}
        )
        assert login.status_code == 200
        assert login.json()["user"]["is_admin"] is True

    def test_second_registration_is_normal(self, api_client: TestClient) -> None:
        """第二个注册的账号是普通用户。"""
        first = api_client.post(
            "/api/auth/register",
            json={
                "account": "founder2",
                "password": "founder123456",
                "password_confirm": "founder123456",
                "real_name": "创始人",
            },
            headers={"X-CSRF-Token": csrf_of(api_client)},
        )
        assert first.status_code == 201

        second = api_client.post(
            "/api/auth/register",
            json={
                "account": "later",
                "password": "later1234567",
                "password_confirm": "later1234567",
                "real_name": "后来者",
            },
            headers={"X-CSRF-Token": csrf_of(api_client)},
        )
        assert second.status_code == 201, second.text

        login = api_client.post(
            "/api/auth/login", json={"account": "later", "password": "later1234567"}
        )
        assert login.status_code == 200
        assert login.json()["user"]["is_admin"] is False

    def test_existing_accounts_block_auto_grant(self, api_client: TestClient, admin: Member) -> None:
        """库里已有账号时，新注册的不是管理员。"""
        response = api_client.post(
            "/api/auth/register",
            json={
                "account": "newcomer",
                "password": "newcomer1234",
                "password_confirm": "newcomer1234",
                "real_name": "新来的",
            },
            headers={"X-CSRF-Token": csrf_of(api_client)},
        )
        assert response.status_code == 201, response.text

        login = api_client.post(
            "/api/auth/login", json={"account": "newcomer", "password": "newcomer1234"}
        )
        assert login.status_code == 200
        assert login.json()["user"]["is_admin"] is False
