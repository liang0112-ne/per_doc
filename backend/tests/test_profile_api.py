"""个人资料与头像接口测试（F15 后端补齐）。

覆盖 ``PUT /api/auth/profile``、``POST /api/auth/avatar``、
``GET /api/auth/avatar/{id}``、``DELETE /api/auth/avatar`` 四个接口，
以及 ``auth_service.update_profile`` / ``avatar_service`` 的业务规则。
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.member import Member
from app.models.option import Option

# 1x1 像素 PNG（最小合法 PNG）
PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000a49444154789c6360000002000100ffff03000006000557bfabd4"
    "0000000049454e44ae426082"
)


@pytest.fixture()
def api_client(session: Session) -> Generator[TestClient, None, None]:
    """把 ``get_db`` 覆盖到测试 Session 上。"""
    from app.core.deps import get_db
    from app.main import app

    app.dependency_overrides[get_db] = lambda: session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture()
def member(session: Session) -> Member:
    """一个已启用的测试用户。"""
    user = Member(
        account="f15user",
        real_name="测试用户",
        password=hash_password("f15pass123"),
        status=0,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@pytest.fixture()
def logged_in(api_client: TestClient, member: Member) -> tuple[TestClient, str]:
    """登录并返回 ``(client, csrf_token)``。"""
    login = api_client.post(
        "/api/auth/login",
        json={"account": "f15user", "password": "f15pass123"},
    )
    assert login.status_code == 200
    return api_client, login.json()["csrf_token"]


class TestUpdateProfile:
    """更新个人资料。"""

    def test_update_profile_success(
        self, logged_in: tuple[TestClient, str], member: Member
    ) -> None:
        client, csrf = logged_in
        response = client.put(
            "/api/auth/profile",
            json={"real_name": "新昵称", "email": "new@example.com", "phone": "13800001111"},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["real_name"] == "新昵称"
        assert data["email"] == "new@example.com"
        assert data["phone"] == "13800001111"
        # 账号属于管理字段，不可自改
        assert data["account"] == "f15user"

    def test_update_profile_requires_login(self, api_client: TestClient) -> None:
        response = api_client.put("/api/auth/profile", json={"real_name": "x"})
        assert response.status_code == 401

    def test_update_profile_requires_csrf(self, api_client: TestClient, member: Member) -> None:
        api_client.post(
            "/api/auth/login",
            json={"account": "f15user", "password": "f15pass123"},
        )
        response = api_client.put("/api/auth/profile", json={"real_name": "x"})
        assert response.status_code == 403

    def test_update_profile_rejects_invalid_email(
        self, logged_in: tuple[TestClient, str]
    ) -> None:
        client, csrf = logged_in
        response = client.put(
            "/api/auth/profile",
            json={"email": "not-an-email"},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 422

    def test_update_profile_rejects_invalid_phone(
        self, logged_in: tuple[TestClient, str]
    ) -> None:
        client, csrf = logged_in
        response = client.put(
            "/api/auth/profile",
            json={"phone": "abc<script>"},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 422

    def test_update_profile_rejects_duplicated_email(
        self, logged_in: tuple[TestClient, str], session: Session
    ) -> None:
        client, csrf = logged_in
        other = Member(
            account="other",
            real_name="他人",
            password=hash_password("other123"),
            email="taken@example.com",
            status=0,
        )
        session.add(other)
        session.commit()

        response = client.put(
            "/api/auth/profile",
            json={"email": "taken@example.com"},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 409
        assert response.json()["message"] == "该邮箱已被占用"

    def test_update_profile_allows_own_email(
        self, logged_in: tuple[TestClient, str]
    ) -> None:
        """把自己的邮箱再提交一次不应被判定为占用。"""
        client, csrf = logged_in
        client.put(
            "/api/auth/profile",
            json={"email": "mine@example.com"},
            headers={"X-CSRF-Token": csrf},
        )
        response = client.put(
            "/api/auth/profile",
            json={"email": "mine@example.com"},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 200

    def test_update_profile_clears_fields(self, logged_in: tuple[TestClient, str]) -> None:
        """传空值表示清空该字段。"""
        client, csrf = logged_in
        client.put(
            "/api/auth/profile",
            json={"email": "mine@example.com", "phone": "13800001111"},
            headers={"X-CSRF-Token": csrf},
        )
        response = client.put(
            "/api/auth/profile",
            json={"email": "", "phone": ""},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 200
        assert response.json()["email"] is None
        assert response.json()["phone"] is None


class TestIsAdminFlag:
    """``MemberOut.is_admin`` 由管理员白名单计算后下发。

    管理员身份不是用户表的一列，而是「账号是否在
    ``md_options.admin_accounts`` 里」，因此该字段是计算字段。
    前端用它决定是否展示「后台管理」入口。
    """

    def test_me_reports_admin_flag(self, api_client: TestClient, session: Session) -> None:
        admin = Member(
            account="flagboss",
            real_name="站长",
            password=hash_password("flag123456"),
            status=0,
        )
        session.add(admin)
        session.add(Option(option_key="admin_accounts", option_value="flagboss"))
        session.commit()

        api_client.post(
            "/api/auth/login", json={"account": "flagboss", "password": "flag123456"}
        )
        data = api_client.get("/api/auth/me").json()
        assert data["is_admin"] is True

    def test_me_reports_non_admin_flag(self, api_client: TestClient, session: Session) -> None:
        plain = Member(
            account="flagplain",
            real_name="普通用户",
            password=hash_password("flag123456"),
            status=0,
        )
        session.add(plain)
        session.add(Option(option_key="admin_accounts", option_value="someoneelse"))
        session.commit()

        api_client.post(
            "/api/auth/login", json={"account": "flagplain", "password": "flag123456"}
        )
        data = api_client.get("/api/auth/me").json()
        assert data["is_admin"] is False

    def test_login_response_includes_admin_flag(
        self, api_client: TestClient, session: Session
    ) -> None:
        """登录响应里的 user 也带 is_admin，省得前端再发一次请求。"""
        admin = Member(
            account="loginboss",
            real_name="站长",
            password=hash_password("flag123456"),
            status=0,
        )
        session.add(admin)
        session.add(Option(option_key="admin_accounts", option_value="loginboss"))
        session.commit()

        response = api_client.post(
            "/api/auth/login", json={"account": "loginboss", "password": "flag123456"}
        )
        assert response.status_code == 200
        assert response.json()["user"]["is_admin"] is True


class TestAvatar:
    """头像上传 / 读取 / 清除。"""

    def test_upload_avatar_success(
        self, logged_in: tuple[TestClient, str], member: Member
    ) -> None:
        client, csrf = logged_in
        response = client.post(
            "/api/auth/avatar",
            files={"file": ("avatar.png", PNG_BYTES, "image/png")},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 201
        assert response.json()["avatar"] == f"/api/auth/avatar/{member.member_id}"

    def test_upload_avatar_requires_login(self, api_client: TestClient) -> None:
        response = api_client.post(
            "/api/auth/avatar",
            files={"file": ("avatar.png", PNG_BYTES, "image/png")},
        )
        assert response.status_code == 401

    def test_upload_avatar_requires_csrf(self, api_client: TestClient, member: Member) -> None:
        api_client.post(
            "/api/auth/login",
            json={"account": "f15user", "password": "f15pass123"},
        )
        response = api_client.post(
            "/api/auth/avatar",
            files={"file": ("avatar.png", PNG_BYTES, "image/png")},
        )
        assert response.status_code == 403

    def test_upload_avatar_rejects_bad_extension(
        self, logged_in: tuple[TestClient, str]
    ) -> None:
        client, csrf = logged_in
        response = client.post(
            "/api/auth/avatar",
            files={"file": ("avatar.svg", b"<svg/>", "image/svg+xml")},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 400
        assert "头像仅支持" in response.json()["message"]

    def test_upload_avatar_rejects_empty_file(self, logged_in: tuple[TestClient, str]) -> None:
        client, csrf = logged_in
        response = client.post(
            "/api/auth/avatar",
            files={"file": ("avatar.png", b"", "image/png")},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 400

    def test_upload_avatar_rejects_oversize(self, logged_in: tuple[TestClient, str]) -> None:
        client, csrf = logged_in
        big = b"\x89PNG" + b"0" * (3 * 1024 * 1024)
        response = client.post(
            "/api/auth/avatar",
            files={"file": ("avatar.png", big, "image/png")},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 400
        assert "头像大小超过限制" in response.json()["message"]

    def test_download_avatar_returns_image(
        self, logged_in: tuple[TestClient, str], member: Member
    ) -> None:
        client, csrf = logged_in
        client.post(
            "/api/auth/avatar",
            files={"file": ("avatar.png", PNG_BYTES, "image/png")},
            headers={"X-CSRF-Token": csrf},
        )
        response = client.get(f"/api/auth/avatar/{member.member_id}")
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert response.content == PNG_BYTES

    def test_download_avatar_without_avatar_returns_404(
        self, api_client: TestClient, member: Member
    ) -> None:
        response = api_client.get(f"/api/auth/avatar/{member.member_id}")
        assert response.status_code == 404

    def test_delete_avatar(self, logged_in: tuple[TestClient, str], member: Member) -> None:
        client, csrf = logged_in
        client.post(
            "/api/auth/avatar",
            files={"file": ("avatar.png", PNG_BYTES, "image/png")},
            headers={"X-CSRF-Token": csrf},
        )
        response = client.delete("/api/auth/avatar", headers={"X-CSRF-Token": csrf})
        assert response.status_code == 200
        assert client.get(f"/api/auth/avatar/{member.member_id}").status_code == 404
