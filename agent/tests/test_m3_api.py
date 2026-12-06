"""M3 接口层测试：智能体清单、对话、审批。

覆盖的关键点：

- ``/agent/agents`` 返回已登记的智能体
- ``/agent/chat`` 缺少鉴权时 401
- ``/agent/approvals`` 的提交是**幂等**的
- 审批列表按账号隔离
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.agents.registry import registry as agents_registry
from app.approvals.repository import ApprovalStore
from app.approvals.store import ApprovalRecord
from app.backends.store_registry import reset_store
from tests.conftest import TEST_SERVICE_TOKEN


@pytest.fixture
def auth() -> dict[str, str]:
    """带服务密钥的请求头。"""
    return {"X-Agent-Token": TEST_SERVICE_TOKEN}


@pytest.fixture
def agent_registry() -> Iterator[None]:
    """登记一个测试用智能体。"""
    from app.agents.base import AgentDefinition

    agents_registry.register(
        AgentDefinition(name="test_agent", description="测试用", system_prompt="你是测试助手")
    )
    yield
    agents_registry.unregister("test_agent")


class TestListAgents:
    """智能体清单。"""

    def test_requires_token(self, client: TestClient) -> None:
        """没有密钥时 401。"""
        response = client.get("/agent/agents")
        assert response.status_code == 401

    def test_lists_registered_agents(
        self,
        client: TestClient,
        auth: dict[str, str],
        agent_registry: None,
    ) -> None:
        """返回已登记的智能体。"""
        response = client.get("/agent/agents", headers=auth)
        assert response.status_code == 200
        names = [item["name"] for item in response.json()]
        assert "test_agent" in names

    def test_entries_have_required_fields(
        self,
        client: TestClient,
        auth: dict[str, str],
        agent_registry: None,
    ) -> None:
        """清单条目含 name / description / version 与能力声明。"""
        response = client.get("/agent/agents", headers=auth)
        item = next(x for x in response.json() if x["name"] == "test_agent")
        # M7：智能体清单多两个字段 —— 前端切换入口靠它们渲染能力徽标。
        assert set(item) == {
            "name",
            "description",
            "version",
            "capabilities",
            "write_mode",
        }
        assert isinstance(item["capabilities"], list)
        assert item["write_mode"] in ("auto", "manual", "mixed")


class TestChat:
    """对话接口。"""

    def test_requires_token(self, client: TestClient) -> None:
        """没有密钥时 401。"""
        response = client.post("/agent/chat", json={"conversation_id": "c1", "message": "你好"})
        assert response.status_code == 401

    def test_validates_payload(self, client: TestClient, auth: dict[str, str]) -> None:
        """缺必填字段时 422。"""
        response = client.post("/agent/chat", json={"message": "你好"}, headers=auth)
        assert response.status_code == 422

    def test_returns_sse_stream(self, client: TestClient, auth: dict[str, str]) -> None:
        """返回 SSE 流。"""
        response = client.post(
            "/agent/chat",
            json={"conversation_id": "c1", "message": "你好", "account": "alice"},
            headers=auth,
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")

    def test_stream_ends_with_error_or_done(
        self,
        client: TestClient,
        auth: dict[str, str],
    ) -> None:
        """流以 done 或 error 收尾（不会静默中断）。"""
        response = client.post(
            "/agent/chat",
            json={"conversation_id": "c2", "message": "你好", "account": "alice"},
            headers=auth,
        )
        text = response.text
        assert "event: done" in text or "event: error" in text


class TestApprovals:
    """审批接口。"""

    @pytest.fixture
    def store(self) -> ApprovalStore:
        """审批仓储（用进程级 store）。"""
        reset_store()
        return ApprovalStore(_get_store())

    def test_list_requires_token(self, client: TestClient) -> None:
        """没有密钥时 401。"""
        response = client.get("/agent/approvals", params={"account": "alice"})
        assert response.status_code == 401

    def test_submit_is_idempotent(
        self,
        client: TestClient,
        auth: dict[str, str],
        store: ApprovalStore,
    ) -> None:
        """重复提交同一条决策只生效一次。"""
        store.create(
            ApprovalRecord(
                approval_id="ap_test",
                account="alice",
                tool="create_document",
                args={"space": "api"},
            )
        )

        body = {
            "conversation_id": "c1",
            "account": "alice",
            "decisions": [{"request_id": "ap_test", "decision": "reject"}],
        }
        first = client.post("/agent/approvals", json=body, headers=auth)
        second = client.post("/agent/approvals", json=body, headers=auth)

        assert first.status_code == 200
        assert first.json()[0]["changed"] is True
        assert second.json()[0]["changed"] is False

    def test_account_isolation(self, client: TestClient, auth: dict[str, str]) -> None:
        """别的账号看不到待审批。"""
        from app.backends.store_registry import get_store

        store = ApprovalStore(get_store())
        store.create(
            ApprovalRecord(
                approval_id="ap_iso",
                account="alice",
                tool="create_document",
                args={"space": "api"},
            )
        )
        response = client.get("/agent/approvals", params={"account": "bob"}, headers=auth)
        assert response.status_code == 200
        assert response.json() == []

    def test_list_returns_pending(
        self,
        client: TestClient,
        auth: dict[str, str],
    ) -> None:
        """待审列表含工具名与参数。"""
        from app.backends.store_registry import get_store

        store = ApprovalStore(get_store())
        store.create(
            ApprovalRecord(
                approval_id="ap_pending",
                account="carol",
                tool="create_document",
                args={"space": "api", "document_name": "x"},
            )
        )
        response = client.get("/agent/approvals", params={"account": "carol"}, headers=auth)
        items = response.json()
        assert len(items) == 1
        assert items[0]["tool"] == "create_document"
        assert items[0]["args"]["document_name"] == "x"


def _get_store() -> Any:
    """取进程级 store。"""
    from app.backends.store_registry import get_store

    return get_store()
