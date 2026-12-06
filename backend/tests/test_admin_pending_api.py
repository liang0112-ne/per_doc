"""后台遗留待办补齐的接口测试。

覆盖本轮新增的四项能力：
- ``DELETE /admin/users/{id}`` 删除用户（归属改挂，不级联删内容）
- ``PUT  /admin/users/{id}/admin`` 授予 / 撤销管理员资格
- ``GET  /admin/stats`` 的「本月新增」三项指标
- ``GET  /admin/logs?user_id=`` 按用户筛选日志
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.deps import get_db
from app.core.security import hash_password
from app.models.document import Document
from app.models.log import Log
from app.models.member import Member
from app.models.option import Option
from app.models.space import Space


@pytest.fixture()
def api_client(session: Session) -> Generator[TestClient, None, None]:
    """把 ``get_db`` 覆盖到测试 Session 上。"""
    from app.main import app

    app.dependency_overrides[get_db] = lambda: session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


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
def admin_client(api_client: TestClient, admin: Member) -> tuple[TestClient, str]:
    """已登录的管理员客户端与 CSRF Token。"""
    login = api_client.post(
        "/api/auth/login", json={"account": "boss", "password": "boss123456"}
    )
    assert login.status_code == 200
    return api_client, login.json()["csrf_token"]


def _make_member(session: Session, account: str) -> Member:
    """建一个普通用户。"""
    user = Member(
        account=account,
        real_name=account,
        password=hash_password("pass123456"),
        status=0,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


class TestDeleteUser:
    """删除用户。"""

    def test_delete_user_removes_account(
        self, admin_client: tuple[TestClient, str], session: Session
    ) -> None:
        client, csrf = admin_client
        target = _make_member(session, "victim")
        response = client.delete(
            f"/api/admin/users/{target.member_id}", headers={"X-CSRF-Token": csrf}
        )
        assert response.status_code == 200
        assert response.json()["success"] is True
        assert session.get(Member, target.member_id) is None

    def test_delete_user_reassigns_ownership(
        self, admin_client: tuple[TestClient, str], session: Session, admin: Member
    ) -> None:
        """被删用户的内容应改挂到操作者名下，而不是被级联删除。"""
        client, csrf = admin_client
        target = _make_member(session, "owner")

        space = Space(
            space_name="遗留库",
            identify="legacy-space",
            member_id=target.member_id,
            is_private=0,
        )
        session.add(space)
        session.commit()
        session.refresh(space)

        doc = Document(
            document_name="遗留文档",
            identify="legacy-doc",
            space_id=space.space_id,
            parent_id=0,
            order_sort=0,
            markdown="正文",
            content="<p>正文</p>",
            version=1,
            is_open=0,
            member_id=target.member_id,
            modify_at=target.member_id,
        )
        session.add(doc)
        session.commit()

        response = client.delete(
            f"/api/admin/users/{target.member_id}", headers={"X-CSRF-Token": csrf}
        )
        assert response.status_code == 200
        affected = response.json()["affected"]
        assert affected["spaces"] == 1
        assert affected["documents"] == 1

        session.refresh(space)
        session.refresh(doc)
        assert space.member_id == admin.member_id
        assert doc.member_id == admin.member_id
        # 内容没有丢失
        assert doc.document_name == "遗留文档"

    def test_delete_user_keeps_logs(
        self, admin_client: tuple[TestClient, str], session: Session
    ) -> None:
        """审计日志不能因删人而丢失，但用户名要标记为已删除。"""
        client, csrf = admin_client
        target = _make_member(session, "logger")
        session.add(
            Log(user_id=target.member_id, username="logger", action="登录", ip="127.0.0.1")
        )
        session.commit()

        client.delete(f"/api/admin/users/{target.member_id}", headers={"X-CSRF-Token": csrf})
        log = session.query(Log).filter(Log.user_id == target.member_id).one()
        assert log.username == "已删除用户"

    def test_delete_self_is_rejected(self, admin_client: tuple[TestClient, str], admin: Member):
        client, csrf = admin_client
        response = client.delete(
            f"/api/admin/users/{admin.member_id}", headers={"X-CSRF-Token": csrf}
        )
        assert response.status_code == 400
        assert response.json()["message"] == "不能删除自己的账号"

    def test_delete_user_requires_admin(self, api_client: TestClient, session: Session):
        target = _make_member(session, "victim2")
        api_client.post("/api/auth/login", json={"account": "victim2", "password": "pass123456"})
        response = api_client.delete(f"/api/admin/users/{target.member_id}")
        assert response.status_code == 403

    def test_delete_unknown_user_returns_404(
        self, admin_client: tuple[TestClient, str]
    ) -> None:
        client, csrf = admin_client
        response = client.delete("/api/admin/users/999999", headers={"X-CSRF-Token": csrf})
        assert response.status_code == 404


class TestSetAdmin:
    """授予 / 撤销管理员资格。"""

    def test_grant_admin(
        self, admin_client: tuple[TestClient, str], session: Session
    ) -> None:
        client, csrf = admin_client
        target = _make_member(session, "newbie")
        response = client.put(
            f"/api/admin/users/{target.member_id}/admin",
            json={"is_admin": True},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 200
        assert response.json()["is_admin"] is True
        # 白名单已更新
        option = session.query(Option).filter(Option.option_key == "admin_accounts").one()
        assert "newbie" in option.option_value

    def test_granted_admin_can_enter_backend(
        self, admin_client: tuple[TestClient, str], session: Session
    ) -> None:
        client, csrf = admin_client
        target = _make_member(session, "newbie2")
        client.put(
            f"/api/admin/users/{target.member_id}/admin",
            json={"is_admin": True},
            headers={"X-CSRF-Token": csrf},
        )
        # 换一个客户端登录该账号
        other = TestClient(client.app)
        other.post("/api/auth/login", json={"account": "newbie2", "password": "pass123456"})
        response = other.get("/api/admin/users")
        assert response.status_code == 200
        other.close()

    def test_revoke_admin(
        self, admin_client: tuple[TestClient, str], session: Session
    ) -> None:
        client, csrf = admin_client
        target = _make_member(session, "temp")
        client.put(
            f"/api/admin/users/{target.member_id}/admin",
            json={"is_admin": True},
            headers={"X-CSRF-Token": csrf},
        )
        response = client.put(
            f"/api/admin/users/{target.member_id}/admin",
            json={"is_admin": False},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 200
        assert response.json()["is_admin"] is False
        option = session.query(Option).filter(Option.option_key == "admin_accounts").one()
        assert "temp" not in option.option_value

    def test_cannot_revoke_own_admin(
        self, admin_client: tuple[TestClient, str], admin: Member
    ) -> None:
        client, csrf = admin_client
        response = client.put(
            f"/api/admin/users/{admin.member_id}/admin",
            json={"is_admin": False},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 400
        assert response.json()["message"] == "不能撤销自己的管理员资格"


class TestStats:
    """统计概览。"""

    def test_stats_include_new_counts(self, admin_client: tuple[TestClient, str]) -> None:
        client, _ = admin_client
        response = client.get("/api/admin/stats")
        assert response.status_code == 200
        data = response.json()
        assert "new_user_count" in data
        assert "new_space_count" in data
        assert "new_document_count" in data
        assert data["new_user_count"] >= 1

    def test_new_counts_exclude_old_rows(
        self, admin_client: tuple[TestClient, str], session: Session
    ) -> None:
        """上个月创建的用户不计入本月新增。"""
        from datetime import datetime, timedelta

        client, _ = admin_client
        old = Member(
            account="oldguy",
            real_name="老用户",
            password=hash_password("pass123456"),
            status=0,
            create_time=datetime.now() - timedelta(days=90),
        )
        session.add(old)
        session.commit()

        data = client.get("/api/admin/stats").json()
        assert data["user_count"] == 2
        assert data["new_user_count"] == 1


class TestLogsFilter:
    """日志按用户筛选。"""

    def test_logs_filter_by_user_id(self, admin_client: tuple[TestClient, str], session: Session):
        client, _ = admin_client
        first = _make_member(session, "u1")
        second = _make_member(session, "u2")
        session.add(Log(user_id=first.member_id, username="u1", action="登录", ip="1.1.1.1"))
        session.add(Log(user_id=second.member_id, username="u2", action="登录", ip="2.2.2.2"))
        session.commit()

        response = client.get(f"/api/admin/logs?user_id={first.member_id}")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert data["items"][0]["username"] == "u1"
