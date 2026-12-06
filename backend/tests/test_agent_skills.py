"""M3.5 Skills 管理的后端测试。

覆盖三个层面：
- ``app.services.agent_skill_service``：用户 Skill 的 CRUD、可见性、校验
- API 层：``/api/admin/agent/skills/*`` 的鉴权与行为
- 内部通道：``/api/internal/agent/skills`` 按账号下发

**核心风险有两条**：
1. **用户 Skill 泄漏** —— A 用户的 Skill 不该出现在 B 用户的列表里；
2. **公共记录重复** —— 同名公共记录必须被唯一约束拦住（SQLite 的 NULL 陷阱）。

市场安装与路径安全在 agent 侧测（``agent/tests/test_m35_installer.py``）——
那部分逻辑全在 agent 进程里，per_doc 只是转发方。
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.deps import get_db
from app.core.exceptions import NotFoundError, ValidationError
from app.core.security import hash_password
from app.models.agent_skill import AgentSkill
from app.models.member import Member
from app.models.option import Option
from app.services import agent_skill_service

# 一份合法的用户 Skill 入参
_VALID_SKILL: dict[str, Any] = {
    "name": "my-skill",
    "description": "我的技能：演示用",
    "body": "# 我的技能\n\n正文内容\n",
    "allowed_tools": ["search_chunks", "get_document"],
    "version": "1.0.0",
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


@pytest.fixture(autouse=True)
def stub_agent_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """把 agent 服务的出站调用打桩。

    **为什么必须打桩**：Skill 写操作会调 agent 服务通知「缓存失效」。
    不打桩的话每个用例都要等一次真实的 HTTP 超时（agent 服务没起），
    测试从 3 秒变成 80 秒。

    **打桩不影响被测逻辑**：被测的是「记录落库 + 可见性」，
    通知只是「让生效更快」的优化，失败也不该影响写操作。
    """
    from app.clients import agent_client as agent_client_module

    monkeypatch.setattr(
        agent_client_module.AgentClient,
        "notify_skill_changed",
        lambda self, account: True,
    )
    monkeypatch.setattr(
        agent_client_module.AgentClient,
        "list_skills",
        lambda self: [],
    )
    monkeypatch.setattr(
        agent_client_module.AgentClient,
        "delete_skill",
        lambda self, name: True,
    )


@pytest.fixture()
def other_member(session: Session) -> Member:
    """另一个账号 —— 用于验证「用户 Skill 隔离」。"""
    user = Member(
        account="other",
        real_name="另一个人",
        password=hash_password("other123"),
        status=0,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def csrf_of(api_client: TestClient) -> str:
    """取 CSRF Token（写操作必须带）。"""
    return api_client.get("/api/auth/csrf").json()["csrf_token"]


@pytest.fixture()
def agent_token(monkeypatch: pytest.MonkeyPatch) -> str:
    """配置内部通道密钥并返回它。"""
    from app.core.config import get_settings

    token = "internal-token-for-test"
    monkeypatch.setenv("PER_DOC_AGENT_SERVICE_TOKEN", token)
    get_settings.cache_clear()
    yield token
    get_settings.cache_clear()


# --------------------------------------------------------------------------
# service 层
# --------------------------------------------------------------------------


class TestUserSkillCrud:
    """用户私有 Skill 的增删改查。"""

    def test_create_returns_detail(self, session: Session) -> None:
        """新建后返回完整详情（含正文）。"""
        result = agent_skill_service.create_user_skill(
            session, _VALID_SKILL, account="admin"
        )
        assert result["name"] == "my-skill"
        assert result["body"] == _VALID_SKILL["body"]
        assert result["is_user"] is True
        assert result["source"] == "user"

    def test_create_rejects_duplicate(self, session: Session) -> None:
        """同名重复创建被拒。"""
        agent_skill_service.create_user_skill(session, _VALID_SKILL, account="admin")
        with pytest.raises(ValidationError):
            agent_skill_service.create_user_skill(session, _VALID_SKILL, account="admin")

    def test_update_changes_body(self, session: Session) -> None:
        """修改后正文更新。"""
        agent_skill_service.create_user_skill(session, _VALID_SKILL, account="admin")
        result = agent_skill_service.update_user_skill(
            session,
            "my-skill",
            {"body": "# 新正文\n"},
            account="admin",
        )
        assert result["body"] == "# 新正文\n"

    def test_update_of_missing_raises(self, session: Session) -> None:
        """改不存在的 Skill 抛 NotFoundError。"""
        with pytest.raises(NotFoundError):
            agent_skill_service.update_user_skill(
                session, "nope", {"body": "x"}, account="admin"
            )

    def test_delete_removes_record(self, session: Session) -> None:
        """删除后记录消失。"""
        agent_skill_service.create_user_skill(session, _VALID_SKILL, account="admin")
        agent_skill_service.delete_user_skill(session, "my-skill", account="admin")
        with pytest.raises(NotFoundError):
            agent_skill_service.get_skill(session, "my-skill", account="admin")

    def test_delete_of_other_account_raises(self, session: Session) -> None:
        """不能删别人的 Skill。"""
        agent_skill_service.create_user_skill(session, _VALID_SKILL, account="other")
        with pytest.raises(NotFoundError):
            agent_skill_service.delete_user_skill(session, "my-skill", account="admin")


class TestVisibility:
    """可见性 —— 用户 Skill 必须账号隔离。"""

    def test_list_includes_own_and_public(self, session: Session) -> None:
        """列表含公共记录与自己账号的记录。"""
        agent_skill_service.register_builtin(
            session, name="builtin-skill", description="系统自带"
        )
        agent_skill_service.create_user_skill(session, _VALID_SKILL, account="admin")
        items = agent_skill_service.list_skills(session, account="admin")
        names = {item["name"] for item in items}
        assert "builtin-skill" in names
        assert "my-skill" in names

    def test_list_excludes_other_account(self, session: Session) -> None:
        """别人的用户 Skill 不可见。"""
        agent_skill_service.create_user_skill(session, _VALID_SKILL, account="other")
        items = agent_skill_service.list_skills(session, account="admin")
        assert all(item["name"] != "my-skill" for item in items)

    def test_get_excludes_other_account(self, session: Session) -> None:
        """读不到别人的用户 Skill。"""
        agent_skill_service.create_user_skill(session, _VALID_SKILL, account="other")
        with pytest.raises(NotFoundError):
            agent_skill_service.get_skill(session, "my-skill", account="admin")

    def test_internal_channel_is_account_scoped(self, session: Session) -> None:
        """内部通道只返回该账号自己的 Skill。"""
        agent_skill_service.create_user_skill(session, _VALID_SKILL, account="other")
        agent_skill_service.create_user_skill(
            session, {**_VALID_SKILL, "name": "second"}, account="admin"
        )
        items = agent_skill_service.list_user_skills_for_account(session, "admin")
        assert [item["name"] for item in items] == ["second"]


class TestValidation:
    """字段校验。"""

    def test_rejects_bad_name(self, session: Session) -> None:
        """非法名被拒。"""
        for bad in ["My Skill", "my_skill", "-skill", "skill-", ""]:
            with pytest.raises(ValidationError):
                agent_skill_service.create_user_skill(
                    session, {**_VALID_SKILL, "name": bad}, account="admin"
                )

    def test_accepts_valid_name(self, session: Session) -> None:
        """合法名通过。"""
        result = agent_skill_service.create_user_skill(
            session, {**_VALID_SKILL, "name": "my-skill-2"}, account="admin"
        )
        assert result["name"] == "my-skill-2"

    def test_rejects_oversized_body(self, session: Session) -> None:
        """超长正文被拒。"""
        with pytest.raises(ValidationError):
            agent_skill_service.create_user_skill(
                session, {**_VALID_SKILL, "body": "x" * 200_000}, account="admin"
            )

    def test_normalizes_tools(self, session: Session) -> None:
        """工具白名单去重且保序。"""
        result = agent_skill_service.create_user_skill(
            session,
            {**_VALID_SKILL, "allowed_tools": ["a", "b", "a"]},
            account="admin",
        )
        assert result["allowed_tools"] == ["a", "b"]


class TestPublicUniqueness:
    """公共记录的唯一性（SQLite 的 NULL 陷阱）。"""

    def test_duplicate_public_name_is_blocked(self, session: Session) -> None:
        """同名公共记录不能重复插入。"""
        from sqlalchemy.exc import IntegrityError

        session.add(
            AgentSkill(
                account=None,
                scope="common",
                name="dup",
                description="第一份",
                source="market",
            )
        )
        session.commit()
        session.add(
            AgentSkill(
                account=None,
                scope="common",
                name="dup",
                description="第二份",
                source="market",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

    def test_same_name_different_account_allowed(self, session: Session) -> None:
        """不同账号可以有同名用户 Skill。"""
        agent_skill_service.create_user_skill(session, _VALID_SKILL, account="admin")
        agent_skill_service.create_user_skill(session, _VALID_SKILL, account="other")
        items = agent_skill_service.list_skills(session, account="admin")
        assert len([item for item in items if item["name"] == "my-skill"]) == 1


class TestMarketRecord:
    """市场安装记录。"""

    def test_record_is_idempotent(self, session: Session) -> None:
        """重复记录同一 Skill 只留一条。"""
        for _ in range(2):
            agent_skill_service.record_market_install(
                session,
                name="market-skill",
                description="市场技能",
                scope="common",
                source_url="https://example.com/skill.zip",
            )
        items = agent_skill_service.list_skills(session, account="admin")
        matching = [item for item in items if item["name"] == "market-skill"]
        assert len(matching) == 1
        assert matching[0]["source"] == "market"

    def test_builtin_registration_is_idempotent(self, session: Session) -> None:
        """系统 Skill 重复登记只留一条。"""
        for _ in range(2):
            agent_skill_service.register_builtin(
                session, name="builtin", description="系统自带"
            )
        items = agent_skill_service.list_builtin_skills(session)
        assert len([item for item in items if item["name"] == "builtin"]) == 1


# --------------------------------------------------------------------------
# API 层
# --------------------------------------------------------------------------


class TestSkillsApi:
    """``/api/admin/agent/skills/*``。"""

    def test_list_requires_auth(self, api_client: TestClient) -> None:
        """未登录访问被拒。"""
        response = api_client.get("/api/admin/agent/skills")
        assert response.status_code in (401, 403)

    def test_create_and_list(self, admin_login: TestClient) -> None:
        """新建后能在列表里看到。"""
        response = admin_login.post(
            "/api/admin/agent/skills",
            json=_VALID_SKILL,
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200
        assert response.json()["name"] == "my-skill"

        listed = admin_login.get("/api/admin/agent/skills")
        assert listed.status_code == 200
        names = {item["name"] for item in listed.json()["items"]}
        assert "my-skill" in names

    def test_detail_includes_body(self, admin_login: TestClient) -> None:
        """详情含正文。"""
        admin_login.post(
            "/api/admin/agent/skills",
            json=_VALID_SKILL,
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        response = admin_login.get("/api/admin/agent/skills/my-skill")
        assert response.status_code == 200
        assert response.json()["body"] == _VALID_SKILL["body"]

    def test_update(self, admin_login: TestClient) -> None:
        """修改生效。"""
        admin_login.post(
            "/api/admin/agent/skills",
            json=_VALID_SKILL,
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        response = admin_login.put(
            "/api/admin/agent/skills/my-skill",
            json={**_VALID_SKILL, "body": "# 新正文"},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200
        assert response.json()["body"] == "# 新正文"

    def test_delete(self, admin_login: TestClient) -> None:
        """删除生效。"""
        admin_login.post(
            "/api/admin/agent/skills",
            json=_VALID_SKILL,
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        response = admin_login.delete(
            "/api/admin/agent/skills/my-skill",
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 200
        listed = admin_login.get("/api/admin/agent/skills")
        assert all(item["name"] != "my-skill" for item in listed.json()["items"])

    def test_write_requires_csrf(self, admin_login: TestClient) -> None:
        """写操作需要 CSRF Token。"""
        response = admin_login.post("/api/admin/agent/skills", json=_VALID_SKILL)
        assert response.status_code == 403

    def test_rejects_invalid_name(self, admin_login: TestClient) -> None:
        """非法名返回业务错误（服务层校验）。"""
        response = admin_login.post(
            "/api/admin/agent/skills",
            json={**_VALID_SKILL, "name": "Bad Name"},
            headers={"X-CSRF-Token": csrf_of(admin_login)},
        )
        assert response.status_code == 400

    def test_duplicate_returns_error(self, admin_login: TestClient) -> None:
        """重复创建返回业务错误。"""
        headers = {"X-CSRF-Token": csrf_of(admin_login)}
        admin_login.post("/api/admin/agent/skills", json=_VALID_SKILL, headers=headers)
        response = admin_login.post(
            "/api/admin/agent/skills", json=_VALID_SKILL, headers=headers
        )
        assert response.status_code == 400


class TestInternalSkillsChannel:
    """``/api/internal/agent/skills``。"""

    def test_requires_service_token(self, api_client: TestClient) -> None:
        """缺共享密钥被拒。"""
        response = api_client.post("/api/internal/agent/skills", json={"account": "admin"})
        assert response.status_code == 401

    def test_returns_account_skills(
        self,
        api_client: TestClient,
        session: Session,
        agent_token: str,
    ) -> None:
        """按账号下发，含正文。"""
        agent_skill_service.create_user_skill(session, _VALID_SKILL, account="admin")

        response = api_client.post(
            "/api/internal/agent/skills",
            json={"account": "admin"},
            headers={"X-Agent-Token": agent_token},
        )
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["skills"]) == 1
        assert payload["skills"][0]["name"] == "my-skill"
        assert payload["skills"][0]["body"] == _VALID_SKILL["body"]
