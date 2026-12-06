"""AG13 内部回写通道（写操作）测试。

覆盖三件事：

1. **鉴权**：共享密钥缺失 / 错误时一律拒绝（fail-closed）。
2. **权限**：写操作必须落到**真实的调用者账号**上 ——
   账号不存在、被禁用、不在管理员白名单，一律拒绝。
3. **审计与幂等**：每次写都落一条 ``md_logs``；同一 ``request_id``
   重复提交只写一次（规则 A6：写操作必须可追溯且不重复）。

**为什么单独测内部通道**：它是 per_doc 唯一一处
「用服务间密钥而不是用户 session」授权的写入口 ——
鉴权口径与用户侧完全不同，必须单独覆盖。
"""

from __future__ import annotations

import json
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import get_db
from app.core.security import hash_password
from app.models.log import Log
from app.models.member import Member
from app.schemas.space import SpaceCreate
from app.services import agent_write_service, space_service

# 测试用的共享密钥
TEST_TOKEN = "test-write-token"  # noqa: S105 - 测试夹具的临时密钥，非生产凭据


@pytest.fixture()
def api_client(session: Session, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    """把 ``get_db`` 覆盖到测试 Session 上，并配置内部通道密钥。"""
    from app.main import app

    monkeypatch.setenv("PER_DOC_AGENT_SERVICE_TOKEN", TEST_TOKEN)
    get_settings.cache_clear()

    app.dependency_overrides[get_db] = lambda: session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture()
def operator(session: Session) -> Member:
    """一个有写权限的调用者（管理员白名单内）。"""
    user = Member(
        account="alice",
        real_name="爱丽丝",
        password=hash_password("alice123456"),
        status=0,
    )
    session.add(user)
    session.commit()
    session.refresh(user)

    from app.models.option import Option

    session.add(Option(option_key="admin_accounts", option_value="alice"))
    session.commit()
    return user


@pytest.fixture()
def space(session: Session, operator: Member) -> str:
    """一个可写的文档库标识。"""
    created = space_service.create_space(
        session,
        SpaceCreate(space_name="接口文档", identify="api-docs"),
        operator,
    )
    return created.identify


def _payload(**overrides: object) -> dict[str, object]:
    """构造一份写操作载荷（默认是新建文档）。"""
    payload: dict[str, object] = {
        "action": "create_document",
        "account": "alice",
        "space": "api-docs",
        "document_name": "接口说明",
        "markdown": "# 接口说明\n\n正文",
    }
    payload.update(overrides)
    return payload


class TestWriteChannelAuth:
    """内部写通道鉴权。"""

    def test_rejects_missing_token(self, api_client: TestClient) -> None:
        """缺密钥一律拒绝（fail-closed）。"""
        response = api_client.post("/api/internal/agent/write", json=_payload())
        assert response.status_code == 401

    def test_rejects_wrong_token(self, api_client: TestClient) -> None:
        """错密钥拒绝。"""
        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(),
            headers={"X-Agent-Token": "wrong-token"},
        )
        assert response.status_code == 401

    def test_rejects_when_token_not_configured(
        self,
        session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """未配置密钥时拒绝一切请求。"""
        from app.main import app

        monkeypatch.setenv("PER_DOC_AGENT_SERVICE_TOKEN", "")
        get_settings.cache_clear()

        app.dependency_overrides[get_db] = lambda: session
        with TestClient(app) as client:
            response = client.post(
                "/api/internal/agent/write",
                json=_payload(),
                headers={"X-Agent-Token": TEST_TOKEN},
            )
        app.dependency_overrides.clear()

        assert response.status_code == 401


class TestWritePayloadValidation:
    """载荷校验。"""

    def test_rejects_unknown_action(self, api_client: TestClient) -> None:
        """未知写操作类型被拒。"""
        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(action="delete_everything"),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code == 400

    def test_rejects_missing_account(self, api_client: TestClient) -> None:
        """缺调用者账号被拒 —— 没有账号就无法判定权限与写审计。"""
        payload = _payload()
        payload.pop("account")
        response = api_client.post(
            "/api/internal/agent/write",
            json=payload,
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code == 422

    def test_rejects_unknown_space(self, api_client: TestClient, operator: Member) -> None:
        """目标文档库不存在时被拒。"""
        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(space="no-such-space"),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code == 404


class TestWritePermission:
    """权限判定在 per_doc 侧（规则 A4 / A10）。"""

    def test_rejects_unknown_account(
        self,
        api_client: TestClient,
        operator: Member,
        space: str,
    ) -> None:
        """账号不存在时拒绝写。"""
        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(account="nobody"),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code == 403

    def test_rejects_disabled_account(
        self,
        api_client: TestClient,
        operator: Member,
        space: str,
        session: Session,
    ) -> None:
        """账号被禁用时拒绝写。"""
        operator.status = 1
        session.commit()

        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code == 403

    def test_rejects_non_admin_account(
        self,
        api_client: TestClient,
        operator: Member,
        space: str,
        session: Session,
    ) -> None:
        """不在管理员白名单里的账号没有写入资格。"""
        from app.models.option import Option

        option = session.query(Option).filter(Option.option_key == "admin_accounts").one()
        option.option_value = "someone-else"
        session.commit()

        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code == 403


class TestWriteExecution:
    """写入本身。"""

    def test_creates_document(
        self,
        api_client: TestClient,
        operator: Member,
        space: str,
        session: Session,
    ) -> None:
        """新建文档成功并返回文档 id。"""
        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(),
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        assert body["document_id"]
        assert body["document_name"] == "接口说明"

        from app.models.document import Document

        document = session.get(Document, body["document_id"])
        assert document is not None
        assert document.markdown == "# 接口说明\n\n正文"

    def test_updates_document(
        self,
        api_client: TestClient,
        operator: Member,
        space: str,
        session: Session,
    ) -> None:
        """更新文档正文并自增版本号。"""
        created = api_client.post(
            "/api/internal/agent/write",
            json=_payload(),
            headers={"X-Agent-Token": TEST_TOKEN},
        ).json()

        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(
                action="update_document",
                document_id=created["document_id"],
                markdown="# 改过的正文",
                version=created["version"],
            ),
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        assert response.json()["version"] == created["version"] + 1

    def test_append_section_keeps_existing_content(
        self,
        api_client: TestClient,
        operator: Member,
        space: str,
        session: Session,
    ) -> None:
        """追加内容不会覆盖已有正文。"""
        created = api_client.post(
            "/api/internal/agent/write",
            json=_payload(),
            headers={"X-Agent-Token": TEST_TOKEN},
        ).json()

        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(
                action="append_section",
                document_id=created["document_id"],
                markdown="## 补充\n\n新增一节",
            ),
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200

        from app.models.document import Document

        document = session.get(Document, created["document_id"])
        assert document is not None
        assert "# 接口说明" in (document.markdown or "")
        assert "## 补充" in (document.markdown or "")


class TestWriteAudit:
    """审计强制（规则 A6）。"""

    def test_writes_audit_log(
        self,
        api_client: TestClient,
        operator: Member,
        space: str,
        session: Session,
    ) -> None:
        """每次写都落一条 action=agent_write 的日志。"""
        api_client.post(
            "/api/internal/agent/write",
            json=_payload(),
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        logs = session.query(Log).filter(Log.action == "agent_write").all()
        assert len(logs) == 1
        assert logs[0].username == "alice"

        detail = json.loads(logs[0].detail or "{}")
        assert detail["action"] == "create_document"
        assert detail["space"] == "api-docs"

    def test_audit_records_document_target(
        self,
        api_client: TestClient,
        operator: Member,
        space: str,
        session: Session,
    ) -> None:
        """审计里能看出写到了哪篇文档。"""
        body = api_client.post(
            "/api/internal/agent/write",
            json=_payload(),
            headers={"X-Agent-Token": TEST_TOKEN},
        ).json()

        log = session.query(Log).filter(Log.action == "agent_write").one()
        detail = json.loads(log.detail or "{}")
        assert detail["document_id"] == body["document_id"]
        assert detail["document_name"] == "接口说明"

    def test_rejected_write_is_not_audited(
        self,
        api_client: TestClient,
        operator: Member,
        space: str,
        session: Session,
    ) -> None:
        """被拒绝的写不落审计 —— 审计只记录真正发生的动作。"""
        api_client.post(
            "/api/internal/agent/write",
            json=_payload(account="nobody"),
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert session.query(Log).filter(Log.action == "agent_write").count() == 0


class TestWriteIdempotency:
    """幂等：同一请求重复提交只写一次。"""

    def test_same_request_id_writes_once(
        self,
        api_client: TestClient,
        operator: Member,
        space: str,
        session: Session,
    ) -> None:
        """重复提交返回同一结果，但不产生第二篇文档。"""
        first = api_client.post(
            "/api/internal/agent/write",
            json=_payload(request_id="req-1"),
            headers={"X-Agent-Token": TEST_TOKEN},
        ).json()
        second = api_client.post(
            "/api/internal/agent/write",
            json=_payload(request_id="req-1"),
            headers={"X-Agent-Token": TEST_TOKEN},
        ).json()

        assert first["document_id"] == second["document_id"]

        from app.models.document import Document

        documents = session.query(Document).filter(Document.document_name == "接口说明").all()
        assert len(documents) == 1


@pytest.fixture(autouse=True)
def _clear_idempotent_cache() -> Generator[None, None, None]:
    """幂等缓存是进程级的，测试之间必须隔离。"""
    agent_write_service.clear_idempotent_cache()
    yield
    agent_write_service.clear_idempotent_cache()
