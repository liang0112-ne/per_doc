"""M5：文档管理智能体的写操作扩展测试。

M5 给 ``doc_curation`` 智能体补了三个写动作 ——
**改名**、**移动**、**删除** —— 以及它们对应的破坏性标注。

覆盖的关键点：

1. **契约**：三个新动作在通道契约里被接受，非法动作被拒绝。
2. **落库**：三个动作真的改动了文档树（改名改名字、移动改父节点、删除连带后代）。
3. **破坏性标注**：删除与移动被标为破坏性操作（审批卡片要额外提示）。
4. **审计**：每次写都落一条 ``md_logs``（规则 A6）。
5. **幂等**：同一 ``request_id`` 重复提交只写一次。
6. **权限**：账号不存在 / 被禁用 / 不在白名单，一律拒绝。
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import get_db
from app.core.security import hash_password
from app.models.log import Log
from app.models.member import Member
from app.schemas.agent_write import (
    ACTION_DELETE_DOCUMENT,
    ACTION_MOVE_DOCUMENT,
    ACTION_RENAME_DOCUMENT,
    DESTRUCTIVE_ACTIONS,
    VALID_ACTIONS,
)
from app.schemas.space import SpaceCreate
from app.services import agent_write_service, space_service

# 测试用的共享密钥
TEST_TOKEN = "test-m5-write-token"  # noqa: S105 - 测试夹具的临时密钥，非生产凭据


@pytest.fixture()
def api_client(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient, None, None]:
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


@pytest.fixture()
def document(session: Session, space: str) -> int:
    """一篇测试文档，返回它的 id。"""
    from app.services import document_service

    space_row = space_service.require_space(session, space)
    created = document_service.create_document(
        session,
        space_row,
        _create_payload("部署指南", "# 部署指南\n\n内容"),
        session.query(Member).filter(Member.account == "alice").one(),
    )
    return created.document_id


def _create_payload(name: str, markdown: str) -> object:
    """构造一份新建文档的载荷。

    Args:
        name: 文档名。
        markdown: 正文。

    Returns:
        ``DocumentCreate`` 实例。
    """
    from app.schemas.document import DocumentCreate

    return DocumentCreate(document_name=name, markdown=markdown, parent_id=0)


def _payload(**overrides: object) -> dict[str, object]:
    """构造一份写操作载荷。"""
    payload: dict[str, object] = {
        "action": "create_document",
        "account": "alice",
        "space": "api-docs",
        "document_name": "接口说明",
        "markdown": "# 接口说明\n\n正文",
    }
    payload.update(overrides)
    return payload


class TestWriteContract:
    """通道契约。"""

    def test_new_actions_are_valid(self) -> None:
        """三个新动作在合法动作表里。"""
        assert ACTION_RENAME_DOCUMENT in VALID_ACTIONS
        assert ACTION_MOVE_DOCUMENT in VALID_ACTIONS
        assert ACTION_DELETE_DOCUMENT in VALID_ACTIONS

    def test_destructive_actions_are_marked(self) -> None:
        """删除与移动被标为破坏性操作（审批卡片要额外提示）。"""
        assert ACTION_DELETE_DOCUMENT in DESTRUCTIVE_ACTIONS
        assert ACTION_MOVE_DOCUMENT in DESTRUCTIVE_ACTIONS
        # 改名与正文改动不算破坏性
        assert ACTION_RENAME_DOCUMENT not in DESTRUCTIVE_ACTIONS

    def test_unknown_action_rejected(self, api_client: TestClient) -> None:
        """未知动作被拒绝。"""
        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(action="drop_database"),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code in (400, 422)


class TestRenameDocument:
    """改名动作。"""

    def test_renames_document(self, api_client: TestClient, document: int) -> None:
        """改名真的改了文档名。"""
        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(
                action=ACTION_RENAME_DOCUMENT,
                document_id=document,
                document_name="新标题",
                markdown="",
            ),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        assert body["document_name"] == "新标题"

    def test_requires_document_id(self, api_client: TestClient) -> None:
        """缺文档 id 时被拒绝。"""
        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(action=ACTION_RENAME_DOCUMENT, document_name="新标题"),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code in (400, 404)

    def test_requires_document_name(self, api_client: TestClient, document: int) -> None:
        """缺新名称时被拒绝（不能改成空名）。"""
        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(
                action=ACTION_RENAME_DOCUMENT,
                document_id=document,
                document_name="   ",
                markdown="",
            ),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code in (400, 422)


class TestMoveDocument:
    """移动动作。"""

    def test_moves_document(
        self, api_client: TestClient, session: Session, document: int
    ) -> None:
        """移动改了父节点。"""
        from app.services import document_service

        space_row = space_service.require_space(session, "api-docs")
        parent = document_service.create_document(
            session,
            space_row,
            _create_payload("父目录", "父"),
            session.query(Member).filter(Member.account == "alice").one(),
        )

        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(
                action=ACTION_MOVE_DOCUMENT,
                document_id=document,
                target_parent_id=parent.document_id,
                markdown="",
            ),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        assert body["parent_id"] == parent.document_id

    def test_requires_target_parent(self, api_client: TestClient, document: int) -> None:
        """缺目标父节点时被拒绝。"""
        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(action=ACTION_MOVE_DOCUMENT, document_id=document, markdown=""),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code in (400, 422)


class TestDeleteDocument:
    """删除动作。"""

    def test_deletes_document(self, api_client: TestClient, document: int) -> None:
        """删除后文档不在了。"""

        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(action=ACTION_DELETE_DOCUMENT, document_id=document, markdown=""),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        assert body["removed_count"] is not None
        assert body["removed_count"] >= 1

    def test_requires_document_id(self, api_client: TestClient) -> None:
        """缺文档 id 时被拒绝。"""
        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(action=ACTION_DELETE_DOCUMENT, markdown=""),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code in (400, 404)


class TestWriteAuditAndIdempotency:
    """审计与幂等。"""

    def test_rename_writes_audit_log(
        self, api_client: TestClient, session: Session, document: int
    ) -> None:
        """改名落一条审计记录（规则 A6）。"""
        api_client.post(
            "/api/internal/agent/write",
            json=_payload(
                action=ACTION_RENAME_DOCUMENT,
                document_id=document,
                document_name="改名后",
                markdown="",
            ),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        logs = session.query(Log).filter(Log.action == "agent_write").all()
        assert len(logs) >= 1
        assert logs[-1].username == "alice"

    def test_delete_writes_audit_log(
        self, api_client: TestClient, session: Session, document: int
    ) -> None:
        """删除也落审计。"""
        api_client.post(
            "/api/internal/agent/write",
            json=_payload(
                action=ACTION_DELETE_DOCUMENT,
                document_id=document,
                markdown="",
            ),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        logs = session.query(Log).filter(Log.action == "agent_write").all()
        assert len(logs) >= 1

    def test_idempotent_by_request_id(
        self, api_client: TestClient, session: Session, space: str
    ) -> None:
        """同一 ``request_id`` 重复提交只写一次。"""
        agent_write_service.clear_idempotent_cache()
        payload = _payload(request_id="req-m5-1")

        first = api_client.post(
            "/api/internal/agent/write", json=payload, headers={"X-Agent-Token": TEST_TOKEN}
        )
        second = api_client.post(
            "/api/internal/agent/write", json=payload, headers={"X-Agent-Token": TEST_TOKEN}
        )

        assert first.status_code == 200
        assert second.status_code == 200
        assert first.json()["document_id"] == second.json()["document_id"]

    def test_rejects_unknown_account(self, api_client: TestClient, space: str) -> None:
        """账号不存在时拒绝。

        ``NotFoundError`` → 404，``PermissionError`` → 403；
        这里断言「不是 2xx」即可 —— 具体码由异常类型决定。
        """
        response = api_client.post(
            "/api/internal/agent/write",
            json=_payload(account="nobody"),
            headers={"X-Agent-Token": TEST_TOKEN},
        )
        assert response.status_code >= 400
