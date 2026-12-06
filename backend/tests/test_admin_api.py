"""后台管理与公开配置接口测试（B13 API 层）。

用 ``TestClient`` 打真实 HTTP 请求，覆盖接口契约与权限。
"""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.deps import get_db
from app.core.security import hash_password
from app.models.log import Log
from app.models.member import Member
from app.models.option import Option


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
    """一个已启用的测试用户。"""
    user = Member(
        account="admin",
        real_name="管理员",
        password=hash_password("admin123"),
        status=0,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@pytest.fixture()
def admin_login(api_client: TestClient, member: Member, session: Session) -> TestClient:
    """已登录且在管理员白名单中的客户端。"""
    session.add(Option(option_key="admin_accounts", option_value="admin"))
    session.commit()
    api_client.post("/api/auth/login", json={"account": "admin", "password": "admin123"})
    return api_client


@pytest.fixture()
def plain_login(api_client: TestClient, member: Member) -> TestClient:
    """已登录但不在管理员白名单中的客户端。"""
    api_client.post("/api/auth/login", json={"account": "admin", "password": "admin123"})
    return api_client


def csrf_of(api_client: TestClient) -> str:
    """取 CSRF Token。"""
    return api_client.get("/api/auth/csrf").json()["csrf_token"]


class TestPublicOptions:
    """公开配置接口。"""

    def test_read_options_anonymous(self, api_client: TestClient) -> None:
        """匿名可读公开配置。"""
        response = api_client.get("/api/options")
        assert response.status_code == 200
        data = response.json()
        assert "site_name" in data
        assert "allow_register" in data

    def test_options_exclude_internal_keys(self, api_client: TestClient) -> None:
        """公开配置不含管理员白名单等内部项。"""
        data = api_client.get("/api/options").json()
        assert "admin_accounts" not in data
        assert "upload_extensions" not in data


class TestAdminAccess:
    """后台准入。"""

    def test_stats_requires_login(self, api_client: TestClient) -> None:
        """未登录访问后台返回 401。"""
        assert api_client.get("/api/admin/stats").status_code == 401

    def test_stats_requires_admin_whitelist(self, plain_login: TestClient, member: Member) -> None:
        """已登录但不在白名单中返回 403。"""
        assert plain_login.get("/api/admin/stats").status_code == 403

    def test_stats_ok_for_admin(self, admin_login: TestClient) -> None:
        """白名单账号可读统计。"""
        response = admin_login.get("/api/admin/stats")
        assert response.status_code == 200
        assert response.json()["user_count"] >= 1

    def test_users_requires_admin(self, plain_login: TestClient) -> None:
        """用户列表同样受白名单保护。"""
        assert plain_login.get("/api/admin/users").status_code == 403

    def test_logs_requires_admin(self, plain_login: TestClient) -> None:
        """日志接口同样受白名单保护。"""
        assert plain_login.get("/api/admin/logs").status_code == 403

    def test_spaces_requires_admin(self, plain_login: TestClient) -> None:
        """文档库列表同样受白名单保护。"""
        assert plain_login.get("/api/admin/spaces").status_code == 403


class TestAdminOptions:
    """后台配置管理。"""

    def test_read_options(self, admin_login: TestClient) -> None:
        """读取全部配置。"""
        response = admin_login.get("/api/admin/options")
        assert response.status_code == 200
        keys = {item["option_key"] for item in response.json()["items"]}
        assert "site_name" in keys
        assert "admin_accounts" in keys

    def test_update_options(self, admin_login: TestClient) -> None:
        """修改配置。"""
        response = admin_login.put(
            "/api/admin/options",
            json={"values": {"site_name": "新站点名称"}},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200
        # 公开接口应立即反映新值
        assert admin_login.get("/api/options").json()["site_name"] == "新站点名称"

    def test_update_options_requires_csrf(self, admin_login: TestClient) -> None:
        """修改配置需要 CSRF Token。"""
        response = admin_login.put("/api/admin/options", json={"values": {"site_name": "x"}})
        assert response.status_code == 403

    def test_update_options_rejects_unknown_key(self, admin_login: TestClient) -> None:
        """未知配置键返回 400。"""
        response = admin_login.put(
            "/api/admin/options",
            json={"values": {"unknown_key": "x"}},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 400

    def test_update_options_rejects_invalid_value(self, admin_login: TestClient) -> None:
        """非法值返回 400。"""
        response = admin_login.put(
            "/api/admin/options",
            json={"values": {"allow_register": "maybe"}},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 400

    def test_register_switch_takes_effect(self, admin_login: TestClient) -> None:
        """关闭注册后注册接口立即拒绝。"""
        response = admin_login.put(
            "/api/admin/options",
            json={"values": {"allow_register": "false"}},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200
        register = admin_login.post(
            "/api/auth/register",
            json={
                "account": "newbie",
                "password": "pass1234",
                "password_confirm": "pass1234",
            },
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert register.status_code == 400


class TestAdminUsers:
    """后台用户管理。"""

    def test_list_users(self, admin_login: TestClient) -> None:
        """用户列表。"""
        response = admin_login.get("/api/admin/users")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] >= 1
        assert data["items"][0]["account"] == "admin"

    def test_list_users_marks_admin(self, admin_login: TestClient) -> None:
        """白名单账号标记为管理员。"""
        items = admin_login.get("/api/admin/users").json()["items"]
        assert items[0]["is_admin"] is True

    def test_list_users_filters(self, admin_login: TestClient) -> None:
        """用户列表支持关键字过滤。"""
        response = admin_login.get("/api/admin/users", params={"keyword": "adm"})
        assert response.json()["total"] == 1

    def test_create_user(self, admin_login: TestClient) -> None:
        """新建用户。"""
        response = admin_login.post(
            "/api/admin/users",
            json={"account": "zhangsan", "password": "pass1234", "real_name": "张三"},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 201
        assert response.json()["account"] == "zhangsan"

    def test_create_user_requires_csrf(self, admin_login: TestClient) -> None:
        """新建用户需要 CSRF。"""
        response = admin_login.post(
            "/api/admin/users", json={"account": "zhangsan", "password": "pass1234"}
        )
        assert response.status_code == 403

    def test_create_user_rejects_duplicate(self, admin_login: TestClient) -> None:
        """账号重复返回 409。"""
        response = admin_login.post(
            "/api/admin/users",
            json={"account": "admin", "password": "pass1234"},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 409

    def test_update_user_status(self, admin_login: TestClient) -> None:
        """禁用用户。"""
        created = admin_login.post(
            "/api/admin/users",
            json={"account": "zhangsan", "password": "pass1234"},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        member_id = created.json()["member_id"]
        response = admin_login.put(
            f"/api/admin/users/{member_id}/status",
            json={"status": 1},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200
        assert response.json()["status"] == 1

    def test_cannot_disable_self(self, admin_login: TestClient, member: Member) -> None:
        """不能禁用自己的账号。"""
        response = admin_login.put(
            f"/api/admin/users/{member.member_id}/status",
            json={"status": 1},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 400

    def test_reset_password(self, admin_login: TestClient) -> None:
        """重置用户密码。"""
        created = admin_login.post(
            "/api/admin/users",
            json={"account": "zhangsan", "password": "pass1234"},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        member_id = created.json()["member_id"]
        response = admin_login.post(
            f"/api/admin/users/{member_id}/password/reset",
            json={"password": "newpass123"},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200

    def test_reset_password_rejects_weak(self, admin_login: TestClient, member: Member) -> None:
        """重置的密码需满足强度要求。

        长度不足时会被 Pydantic 的 ``min_length`` 拦下（422），
        这里用「有字母但没数字」的密码验证业务层的强度校验（400）。
        """
        response = admin_login.post(
            f"/api/admin/users/{member.member_id}/password/reset",
            json={"password": "weakpassword"},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 400


class TestAdminSpaces:
    """后台文档库管理。"""

    def test_list_spaces(self, admin_login: TestClient) -> None:
        """文档库列表。"""
        response = admin_login.get("/api/admin/spaces")
        assert response.status_code == 200
        assert "items" in response.json()

    def test_delete_space(
        self,
        session: Session,
        admin_login: TestClient,
        member: Member,
    ) -> None:
        """后台删除任意文档库（不要求是创建者）。

        这里刻意让文档库归属另一个 member_id，验证管理员口径
        与 B5 的「仅创建者可删」不同。
        """
        from app.models.space import Space

        space = Space(
            space_name="他人库",
            identify="lib",
            member_id=member.member_id + 999,
            is_private=1,
        )
        session.add(space)
        session.commit()
        session.refresh(space)

        response = admin_login.delete(
            f"/api/admin/spaces/{space.space_id}",
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200
        assert session.get(Space, space.space_id) is None

    def test_delete_space_requires_csrf(self, admin_login: TestClient) -> None:
        """删除文档库需要 CSRF。"""
        response = admin_login.delete("/api/admin/spaces/1")
        assert response.status_code == 403


class TestAdminLogs:
    """后台日志与统计。"""

    def test_list_logs(self, admin_login: TestClient) -> None:
        """日志列表。"""
        response = admin_login.get("/api/admin/logs")
        assert response.status_code == 200
        assert "total" in response.json()

    def test_login_is_logged(self, admin_login: TestClient) -> None:
        """登录动作会被记录。"""
        logs = admin_login.get("/api/admin/logs").json()["items"]
        assert any(item["action"] == "登录" for item in logs)

    def test_stats_reflects_data(self, admin_login: TestClient) -> None:
        """统计概览反映真实数据。"""
        stats = admin_login.get("/api/admin/stats").json()
        assert stats["user_count"] >= 1
        assert stats["log_count"] >= 1

    def test_rebuild_search_index(self, admin_login: TestClient) -> None:
        """重建全文索引。"""
        response = admin_login.post(
            "/api/admin/search-index/rebuild",
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200
        assert response.json()["success"] is True


class TestAdminLogCleanup:
    """日志清理接口（§5.4 A-5）。"""

    def test_cleanup_requires_admin(self, plain_login: TestClient) -> None:
        """非管理员不能清理日志。"""
        response = plain_login.post(
            "/api/admin/logs/cleanup",
            json={"before": "2099-01-01T00:00:00"},
            headers={"X-CSRF-Token": csrf_of(plain_login)},
        )
        assert response.status_code == 403

    def test_cleanup_requires_csrf(self, admin_login: TestClient) -> None:
        """清理日志需要 CSRF Token（写操作保护）。"""
        response = admin_login.post(
            "/api/admin/logs/cleanup",
            json={"before": "2099-01-01T00:00:00"},
        )
        assert response.status_code == 403

    def test_cleanup_deletes_old_logs(self, admin_login: TestClient) -> None:
        """按时间下界清理：早于下界的日志被删除，保留其余。"""
        session = admin_login.app.dependency_overrides[get_db]()
        # 服务端日志时间统一用 UTC naive 存储，比较时与 SQLite 的 now() 一致
        now = datetime.now(UTC).replace(tzinfo=None)
        # 下界取「两天前」：90 天前的日志应被删，一天前的日志应保留
        before = now - timedelta(days=2)
        old = Log(
            user_id=0,
            username="old",
            action="旧日志",
            ip="127.0.0.1",
            create_time=now - timedelta(days=90),
        )
        recent = Log(
            user_id=0,
            username="new",
            action="新日志",
            ip="127.0.0.1",
            create_time=now - timedelta(days=1),
        )
        session.add_all([old, recent])
        session.commit()

        response = admin_login.post(
            "/api/admin/logs/cleanup",
            json={"before": before.isoformat()},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200
        # 清理前存在的日志都早于下界，因此都会被删掉
        assert response.json()["deleted"] >= 1
        assert response.json()["dry_run"] is False

        actions = {item.action for item in session.query(Log).all()}
        assert "旧日志" not in actions
        assert "新日志" in actions

    def test_cleanup_dry_run_does_not_delete(self, admin_login: TestClient) -> None:
        """试运行只统计不删除。"""
        session = admin_login.app.dependency_overrides[get_db]()
        now = datetime.now(UTC).replace(tzinfo=None)
        before = now - timedelta(days=2)
        session.add(
            Log(
                user_id=0,
                username="old",
                action="旧日志",
                ip="127.0.0.1",
                create_time=now - timedelta(days=90),
            )
        )
        session.commit()

        response = admin_login.post(
            "/api/admin/logs/cleanup",
            json={"before": before.isoformat(), "dry_run": True},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200
        assert response.json()["deleted"] >= 1
        assert response.json()["dry_run"] is True
        # 试运行不删任何东西
        assert session.query(Log).count() >= 1
        assert session.query(Log).filter_by(action="旧日志").count() == 1
