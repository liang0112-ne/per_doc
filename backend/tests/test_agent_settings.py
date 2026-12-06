"""M1 模型配置中枢的后端测试。

覆盖三个层面：
- ``app.core.secret``：密钥派生 / 加解密 / 脱敏
- ``app.services.agent_settings_service``：档案读写、默认值、校验、版本号
- API 层：``/api/admin/agent/*`` 与 ``/api/internal/agent/config``

**为什么要单独建表测**：本阶段的核心风险有两条 ——
「API Key 以明文落库」与「改完配置不生效」。前者由 service 层断言密文形态，
后者由版本号变化 + 内部通道下发内容断言。
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core import secret
from app.core.deps import get_db
from app.core.exceptions import NotFoundError, ValidationError
from app.core.security import hash_password
from app.models.agent_setting import AgentSetting
from app.models.member import Member
from app.models.option import Option
from app.services import agent_settings_service

# 一份合法的档案入参
_VALID_PROFILE: dict[str, Any] = {
    "name": "DeepSeek Chat",
    "base_url": "https://api.deepseek.com/v1",
    "api_key": "sk-secret-value-1234",
    "model": "deepseek-chat",
    "provider": "openai_compat",
    "temperature": 0.3,
    "max_tokens": 4096,
    "timeout": 60,
    "supports_tools": True,
    "is_default": True,
    "is_active": True,
}


# --------------------------------------------------------------------------
# 夹具
# --------------------------------------------------------------------------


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


@pytest.fixture()
def agent_token(monkeypatch: pytest.MonkeyPatch) -> str:
    """配置内部通道密钥并返回它。"""
    from app.core.config import get_settings

    token = "internal-token-for-test"
    monkeypatch.setenv("PER_DOC_AGENT_SERVICE_TOKEN", token)
    get_settings.cache_clear()
    yield token
    get_settings.cache_clear()


def csrf_of(api_client: TestClient) -> str:
    """取 CSRF Token。"""
    return api_client.get("/api/auth/csrf").json()["csrf_token"]


# --------------------------------------------------------------------------
# 密钥工具
# --------------------------------------------------------------------------


class TestSecret:
    """``app.core.secret`` 的加解密与脱敏。"""

    def test_encrypt_decrypt_roundtrip(self) -> None:
        """加密后能原样解密。"""
        plain = "sk-abcdefghijklmnop"
        token = secret.encrypt(plain)
        assert token != plain
        assert secret.decrypt(token) == plain

    def test_ciphertext_differs_each_time(self) -> None:
        """同一明文两次加密得到不同密文（Fernet 带随机 IV）。"""
        plain = "sk-abcdefghijklmnop"
        assert secret.encrypt(plain) != secret.encrypt(plain)

    def test_decrypt_rejects_tampered(self) -> None:
        """密文被篡改时解密失败，不返回垃圾数据。"""
        token = secret.encrypt("sk-abcdefghijklmnop")
        tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
        with pytest.raises(ValidationError):
            secret.decrypt(tampered)

    def test_decrypt_empty_returns_empty(self) -> None:
        """空密文返回空串（不是错误）。"""
        assert secret.decrypt("") == ""

    def test_encrypt_empty_returns_empty(self) -> None:
        """空明文不产生密文。"""
        assert secret.encrypt("") == ""

    def test_mask_keeps_tail(self) -> None:
        """脱敏保留末 4 位，不泄露完整 Key。"""
        masked = secret.mask("sk-abcdefghijklmnop")
        assert masked.endswith("mnop")
        assert "abcdefghijkl" not in masked

    def test_mask_short_secret(self) -> None:
        """过短的 Key 全量遮蔽。"""
        assert secret.mask("ab") == "****"

    def test_mask_none(self) -> None:
        """空值返回空串。"""
        assert secret.mask(None) == ""


# --------------------------------------------------------------------------
# service 层
# --------------------------------------------------------------------------


class TestProfileService:
    """模型档案的读写与脱敏。"""

    def test_upsert_creates_profile(self, session: Session) -> None:
        """新增档案。"""
        result = agent_settings_service.upsert_profile(session, dict(_VALID_PROFILE))
        assert result["name"] == "DeepSeek Chat"
        assert result["id"]

    def test_stored_key_is_ciphertext(self, session: Session) -> None:
        """落库的 Key 必须是密文，不能是明文。"""
        agent_settings_service.upsert_profile(session, dict(_VALID_PROFILE))
        row = session.query(AgentSetting).filter_by(setting_key="model_profiles").one()
        assert "sk-secret-value-1234" not in (row.setting_value or "")

    def test_list_masks_key(self, session: Session) -> None:
        """列表输出脱敏，且带 ``has_api_key`` 标记。"""
        agent_settings_service.upsert_profile(session, dict(_VALID_PROFILE))
        items = agent_settings_service.list_profiles(session)
        assert len(items) == 1
        assert "sk-secret-value-1234" not in str(items[0])
        assert items[0]["has_api_key"] is True
        assert items[0]["api_key_masked"].endswith("1234")

    def test_get_profile_returns_plaintext(self, session: Session) -> None:
        """内部读取拿到明文 Key（供内部通道下发）。"""
        agent_settings_service.upsert_profile(session, dict(_VALID_PROFILE))
        profile = agent_settings_service.get_profile(session, agent_settings_service.list_profiles(session)[0]["id"])
        assert profile["api_key"] == "sk-secret-value-1234"

    def test_update_keeps_key_when_omitted(self, session: Session) -> None:
        """``api_key`` 为空表示「不修改」，Key 保持不变。"""
        created = agent_settings_service.upsert_profile(session, dict(_VALID_PROFILE))
        payload = {**_VALID_PROFILE, "id": created["id"], "name": "改名了"}
        payload.pop("api_key")
        updated = agent_settings_service.upsert_profile(session, payload)
        profile = agent_settings_service.get_profile(session, updated["id"])
        assert profile["api_key"] == "sk-secret-value-1234"
        assert updated["name"] == "改名了"

    def test_update_keeps_key_when_masked(self, session: Session) -> None:
        """回传脱敏值同样表示「不修改」。"""
        created = agent_settings_service.upsert_profile(session, dict(_VALID_PROFILE))
        payload = {**_VALID_PROFILE, "id": created["id"], "api_key": created["api_key_masked"]}
        updated = agent_settings_service.upsert_profile(session, payload)
        profile = agent_settings_service.get_profile(session, updated["id"])
        assert profile["api_key"] == "sk-secret-value-1234"

    def test_update_replaces_key(self, session: Session) -> None:
        """传入新 Key 会覆盖旧 Key。"""
        created = agent_settings_service.upsert_profile(session, dict(_VALID_PROFILE))
        payload = {**_VALID_PROFILE, "id": created["id"], "api_key": "sk-new-key-5678"}
        agent_settings_service.upsert_profile(session, payload)
        profile = agent_settings_service.get_profile(session, created["id"])
        assert profile["api_key"] == "sk-new-key-5678"

    def test_new_profile_requires_key(self, session: Session) -> None:
        """新增档案必须给 Key。"""
        payload = dict(_VALID_PROFILE)
        payload.pop("api_key")
        with pytest.raises(ValidationError):
            agent_settings_service.upsert_profile(session, payload)

    def test_duplicate_default_is_normalized(self, session: Session) -> None:
        """默认档案至多一个 —— 新的默认会把旧的降级。"""
        first = agent_settings_service.upsert_profile(session, dict(_VALID_PROFILE))
        second_payload = {**_VALID_PROFILE, "name": "另一个", "is_default": True}
        second = agent_settings_service.upsert_profile(session, second_payload)
        items = {item["id"]: item for item in agent_settings_service.list_profiles(session)}
        assert items[second["id"]]["is_default"] is True
        assert items[first["id"]]["is_default"] is False

    def test_delete_profile(self, session: Session) -> None:
        """删除档案。"""
        created = agent_settings_service.upsert_profile(session, dict(_VALID_PROFILE))
        agent_settings_service.delete_profile(session, created["id"])
        assert agent_settings_service.list_profiles(session) == []

    def test_delete_missing_profile_raises(self, session: Session) -> None:
        """删除不存在的档案返回「资源不存在」。"""
        with pytest.raises(NotFoundError):
            agent_settings_service.delete_profile(session, "nope")

    def test_get_missing_profile_raises(self, session: Session) -> None:
        """读取不存在的档案返回「资源不存在」。"""
        with pytest.raises(NotFoundError):
            agent_settings_service.get_profile(session, "nope")

    def test_upsert_with_unknown_id_raises(self, session: Session) -> None:
        """给了不存在的 id 却试图更新 → 拒绝，不允许静默改 id。"""
        with pytest.raises(NotFoundError):
            agent_settings_service.upsert_profile(session, {**_VALID_PROFILE, "id": "ghost"})

    def test_invalid_profile_id_raises(self, session: Session) -> None:
        """档案 id 只允许字母数字与连字符下划线。"""
        with pytest.raises(ValidationError):
            agent_settings_service.upsert_profile(session, {**_VALID_PROFILE, "id": "bad id!"})


class TestGroupService:
    """其它分组配置的默认值与校验。"""

    def test_default_values(self, session: Session) -> None:
        """未配置时返回声明中的默认值。"""
        values = agent_settings_service.get_group_values(session, "retrieval")
        assert values["enable_vector"] is True
        assert values["chunk_size"] == 600
        assert values["chunk_overlap"] == 100

    def test_update_persists(self, session: Session) -> None:
        """保存后立即生效。"""
        agent_settings_service.update_group_values(session, "retrieval", {"chunk_size": 800})
        assert agent_settings_service.get_group_values(session, "retrieval")["chunk_size"] == 800

    def test_update_rejects_unknown_key(self, session: Session) -> None:
        """未知配置键被拒绝，避免污染配置表。"""
        with pytest.raises(ValidationError):
            agent_settings_service.update_group_values(session, "retrieval", {"nope": 1})

    def test_update_rejects_out_of_range(self, session: Session) -> None:
        """超出取值范围被拒绝。"""
        with pytest.raises(ValidationError):
            agent_settings_service.update_group_values(session, "retrieval", {"chunk_size": 99999})

    def test_update_rejects_bad_type(self, session: Session) -> None:
        """类型不符被拒绝。"""
        with pytest.raises(ValidationError):
            agent_settings_service.update_group_values(session, "retrieval", {"chunk_size": "abc"})

    def test_unknown_group_raises(self, session: Session) -> None:
        """未知分组返回「资源不存在」。"""
        with pytest.raises(NotFoundError):
            agent_settings_service.get_group_values(session, "not_a_group")


class TestConfigExport:
    """内部通道下发的配置快照。"""

    def test_version_changes_with_content(self, session: Session) -> None:
        """内容变化 → 版本号变化（agent 据此重建实例）。"""
        before = agent_settings_service.compute_version(session)
        agent_settings_service.upsert_profile(session, dict(_VALID_PROFILE))
        after = agent_settings_service.compute_version(session)
        assert before != after

    def test_version_stable_without_change(self, session: Session) -> None:
        """内容不变 → 版本号不变。"""
        agent_settings_service.upsert_profile(session, dict(_VALID_PROFILE))
        first = agent_settings_service.compute_version(session)
        second = agent_settings_service.compute_version(session)
        assert first == second

    def test_export_contains_plaintext_key(self, session: Session) -> None:
        """内部快照含明文 Key（供 agent 在内存中使用）。"""
        agent_settings_service.upsert_profile(session, dict(_VALID_PROFILE))
        snapshot = agent_settings_service.export_config(session)
        assert snapshot["model_profiles"][0]["api_key"] == "sk-secret-value-1234"

    def test_export_contains_all_groups(self, session: Session) -> None:
        """快照包含所有需要下发的分组。"""
        snapshot = agent_settings_service.export_config(session)
        for group in agent_settings_service.EXPORTED_GROUPS:
            assert group in snapshot
            assert isinstance(snapshot[group], dict)


# --------------------------------------------------------------------------
# API 层
# --------------------------------------------------------------------------


class TestAdminAgentProfilesApi:
    """``/api/admin/agent/profiles`` 接口。"""

    def test_list_requires_login(self, api_client: TestClient) -> None:
        """未登录返回 401。"""
        assert api_client.get("/api/admin/agent/profiles").status_code == 401

    def test_list_requires_admin(self, plain_login: TestClient) -> None:
        """非管理员返回 403。"""
        assert plain_login.get("/api/admin/agent/profiles").status_code == 403

    def test_save_and_list(self, admin_login: TestClient) -> None:
        """保存后可读回，Key 已脱敏。"""
        response = admin_login.put(
            "/api/admin/agent/profiles",
            json=_VALID_PROFILE,
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200
        body = response.json()
        assert "sk-secret-value-1234" not in str(body)
        assert body["api_key_masked"].endswith("1234")

        listed = admin_login.get("/api/admin/agent/profiles").json()["items"]
        assert len(listed) == 1
        assert "sk-secret-value-1234" not in str(listed)

    def test_save_requires_csrf(self, admin_login: TestClient) -> None:
        """保存需要 CSRF Token。"""
        response = admin_login.put("/api/admin/agent/profiles", json=_VALID_PROFILE)
        assert response.status_code == 403

    def test_save_rejects_bad_url(self, admin_login: TestClient) -> None:
        """端点地址必须是 http/https 绝对地址。"""
        response = admin_login.put(
            "/api/admin/agent/profiles",
            json={**_VALID_PROFILE, "base_url": "api.deepseek.com"},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 422

    def test_save_rejects_unknown_provider(self, admin_login: TestClient) -> None:
        """提供方取值受控。"""
        response = admin_login.put(
            "/api/admin/agent/profiles",
            json={**_VALID_PROFILE, "provider": "unknown"},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 422

    def test_save_rejects_bad_temperature(self, admin_login: TestClient) -> None:
        """温度超出范围被拒绝。"""
        response = admin_login.put(
            "/api/admin/agent/profiles",
            json={**_VALID_PROFILE, "temperature": 9},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 422

    def test_delete_profile(self, admin_login: TestClient) -> None:
        """删除档案。"""
        created = admin_login.put(
            "/api/admin/agent/profiles",
            json=_VALID_PROFILE,
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        ).json()
        response = admin_login.delete(
            f"/api/admin/agent/profiles/{created['id']}",
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200
        assert admin_login.get("/api/admin/agent/profiles").json()["items"] == []

    def test_delete_missing_profile(self, admin_login: TestClient) -> None:
        """删除不存在的档案返回 404。"""
        response = admin_login.delete(
            "/api/admin/agent/profiles/ghost",
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 404


class TestAdminAgentSettingsApi:
    """``/api/admin/agent/settings`` 接口。"""

    def test_read_groups(self, admin_login: TestClient) -> None:
        """读出全部分组。"""
        response = admin_login.get("/api/admin/agent/settings")
        assert response.status_code == 200
        groups = response.json()["groups"]
        assert "retrieval" in groups
        assert "sandbox" in groups

    def test_update_group(self, admin_login: TestClient) -> None:
        """保存分组配置并立即生效。"""
        response = admin_login.put(
            "/api/admin/agent/settings",
            json={"group": "retrieval", "values": {"chunk_size": 900}},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200
        assert response.json()["values"]["chunk_size"] == 900

        groups = admin_login.get("/api/admin/agent/settings").json()["groups"]
        assert groups["retrieval"]["chunk_size"] == 900

    def test_update_requires_csrf(self, admin_login: TestClient) -> None:
        """保存需要 CSRF。"""
        response = admin_login.put(
            "/api/admin/agent/settings",
            json={"group": "retrieval", "values": {"chunk_size": 900}},
        )
        assert response.status_code == 403

    def test_update_rejects_unknown_group(self, admin_login: TestClient) -> None:
        """未知分组返回 404。"""
        response = admin_login.put(
            "/api/admin/agent/settings",
            json={"group": "ghost", "values": {}},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 404

    def test_update_rejects_unknown_key(self, admin_login: TestClient) -> None:
        """未知配置键返回 400。"""
        response = admin_login.put(
            "/api/admin/agent/settings",
            json={"group": "retrieval", "values": {"ghost": 1}},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 400


class TestInternalConfigApi:
    """``/api/internal/agent/config`` 内部通道。"""

    def test_requires_token(self, api_client: TestClient, agent_token: str) -> None:
        """缺密钥被拒（fail-closed）。"""
        assert api_client.post("/api/internal/agent/config").status_code == 401

    def test_rejects_wrong_token(self, api_client: TestClient, agent_token: str) -> None:
        """错误密钥被拒。"""
        response = api_client.post(
            "/api/internal/agent/config",
            headers={"X-Agent-Token": "wrong"},
        )
        assert response.status_code == 401

    def test_returns_config_with_version(self, api_client: TestClient, agent_token: str) -> None:
        """带密钥可拉到配置快照（含版本号）。"""
        response = api_client.post(
            "/api/internal/agent/config",
            headers={"X-Agent-Token": agent_token},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["version"]
        assert "model_profiles" in body

    def test_version_changes_after_save(
        self,
        api_client: TestClient,
        admin_login: TestClient,
        agent_token: str,
    ) -> None:
        """后台改配置后，内部通道的版本号随之变化。"""
        before = api_client.post(
            "/api/internal/agent/config",
            headers={"X-Agent-Token": agent_token},
        ).json()["version"]

        admin_login.put(
            "/api/admin/agent/profiles",
            json=_VALID_PROFILE,
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )

        after = api_client.post(
            "/api/internal/agent/config",
            headers={"X-Agent-Token": agent_token},
        ).json()["version"]
        assert before != after
