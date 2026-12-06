"""智能体内部通道测试（AG9）。

覆盖：共享密钥鉴权、载荷校验、用量落库、审计不重复记录。

**为什么单独测内部通道**：它是 per_doc 唯一一处
「用服务间密钥而不是用户 session」授权的接口 ——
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
from app.models.log import Log

# 测试用的共享密钥
TEST_TOKEN = "test-internal-token"  # noqa: S105 - 测试夹具的临时密钥，非生产凭据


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


def _payload(**overrides: object) -> dict[str, object]:
    """构造一份用量载荷。"""
    payload: dict[str, object] = {
        "conversation_id": "conv-1",
        "agent": "kb_qa",
        "model": "deepseek-chat",
        "provider": "openai",
        "input_tokens": 100,
        "output_tokens": 30,
        "total_tokens": 130,
        "estimated": False,
        "round_count": 2,
        "account": "alice",
    }
    payload.update(overrides)
    return payload


class TestUsageReportAuth:
    """内部通道鉴权。"""

    def test_rejects_missing_token(self, api_client: TestClient) -> None:
        """缺密钥一律拒绝（fail-closed）。"""
        response = api_client.post("/api/internal/agent/usage", json=_payload())

        assert response.status_code == 401

    def test_rejects_wrong_token(self, api_client: TestClient) -> None:
        """错密钥拒绝。"""
        response = api_client.post(
            "/api/internal/agent/usage",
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
                "/api/internal/agent/usage",
                json=_payload(),
                headers={"X-Agent-Token": TEST_TOKEN},
            )
        app.dependency_overrides.clear()

        assert response.status_code == 401

    def test_accepts_valid_token(self, api_client: TestClient) -> None:
        """正确密钥放行。"""
        response = api_client.post(
            "/api/internal/agent/usage",
            json=_payload(),
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200
        assert response.json()["success"] is True


class TestUsageReportPayload:
    """载荷校验。"""

    def test_rejects_negative_tokens(self, api_client: TestClient) -> None:
        """负数 token 被拒。"""
        response = api_client.post(
            "/api/internal/agent/usage",
            json=_payload(input_tokens=-1),
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 422

    def test_accepts_minimal_payload(self, api_client: TestClient) -> None:
        """最小载荷也能落库。"""
        response = api_client.post(
            "/api/internal/agent/usage",
            json={},
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        assert response.status_code == 200


class TestUsagePersistence:
    """落库。"""

    def test_writes_log_with_agent_chat_action(
        self,
        api_client: TestClient,
        session: Session,
    ) -> None:
        """写入一条 action=agent_chat 的日志。"""
        api_client.post(
            "/api/internal/agent/usage",
            json=_payload(),
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        logs = session.query(Log).filter(Log.action == "agent_chat").all()
        assert len(logs) == 1
        assert logs[0].username == "alice"

    def test_detail_contains_token_counts(
        self,
        api_client: TestClient,
        session: Session,
    ) -> None:
        """detail 里带 token 数与估算标记。"""
        api_client.post(
            "/api/internal/agent/usage",
            json=_payload(),
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        log = session.query(Log).filter(Log.action == "agent_chat").one()
        detail = json.loads(log.detail or "{}")

        assert detail["input_tokens"] == 100
        assert detail["output_tokens"] == 30
        assert detail["total_tokens"] == 130
        assert detail["estimated"] is False
        assert detail["round_count"] == 2
        assert detail["agent"] == "kb_qa"
        assert detail["model"] == "deepseek-chat"
        assert detail["conversation_id"] == "conv-1"
        assert detail["account"] == "alice"

    def test_detail_keeps_chinese_readable(
        self,
        api_client: TestClient,
        session: Session,
    ) -> None:
        """中文不被转义（后台直接展示 detail）。"""
        api_client.post(
            "/api/internal/agent/usage",
            json=_payload(account="张三"),
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        log = session.query(Log).filter(Log.action == "agent_chat").one()
        assert "张三" in (log.detail or "")

    def test_does_not_double_log(
        self,
        api_client: TestClient,
        session: Session,
    ) -> None:
        """审计中间件不重复记录（用量上报本身已是审计记录）。"""
        api_client.post(
            "/api/internal/agent/usage",
            json=_payload(),
            headers={"X-Agent-Token": TEST_TOKEN},
        )

        all_logs = session.query(Log).all()
        # 只应有用量这一条，不应再有中间件自动记的「写入数据」
        assert len(all_logs) == 1
        assert all_logs[0].action == "agent_chat"

    def test_rejected_request_is_not_logged(
        self,
        api_client: TestClient,
        session: Session,
    ) -> None:
        """鉴权失败的请求不落库。"""
        api_client.post("/api/internal/agent/usage", json=_payload())

        assert session.query(Log).count() == 0
