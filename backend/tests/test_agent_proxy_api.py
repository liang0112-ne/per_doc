"""AG11 代理层测试。

验证三件事：
    1. **代理层是薄的** —— 不含业务判断，只转发 + 翻译错误
    2. **SSE 真的被透传** —— 字节流原样到达前端
    3. **错误被正确翻译** —— agent 服务挂了要说人话，不透传堆栈

用 ``httpx.MockTransport`` 假扮 agent 服务 ——
不引入真实网络依赖，测试稳定且快。
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.exceptions import UpstreamError


class _Stub:
    """记录请求并按 handler 返回响应。"""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.handler: httpx.MockTransport = httpx.MockTransport(self._default)

    def _default(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/agent/agents":
            return httpx.Response(
                200,
                json=[{"name": "kb_qa", "description": "知识库问答", "version": "0.1.0"}],
            )
        if request.url.path == "/agent/approvals":
            return httpx.Response(200, json=[])
        if request.url.path == "/agent/chat":
            body = (
                'event: token\ndata: {"type":"token","text":"你好"}\n\n'
                'event: done\ndata: {"type":"done","text":"你好"}\n\n'
            )
            return httpx.Response(
                200,
                content=body.encode("utf-8"),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(404, json={"code": 4004, "message": "不存在"})


@pytest.fixture()
def mock_agent(monkeypatch: pytest.MonkeyPatch) -> _Stub:
    """把 httpx 的传输层换成桩。"""
    monkeypatch.setenv("PER_DOC_AGENT_SERVICE_TOKEN", "test-agent-token")
    get_settings.cache_clear()

    stub = _Stub()

    original_init = httpx.Client.__init__
    original_async_init = httpx.AsyncClient.__init__

    def _client_init(self: Any, **kwargs: Any) -> None:
        kwargs["transport"] = stub.handler
        original_init(self, **kwargs)

    def _async_client_init(self: Any, **kwargs: Any) -> None:
        kwargs["transport"] = stub.handler
        original_async_init(self, **kwargs)

    monkeypatch.setattr(httpx.Client, "__init__", _client_init)
    monkeypatch.setattr(httpx.AsyncClient, "__init__", _async_client_init)
    return stub


class TestAgentListProxy:
    """智能体清单透传。"""

    def test_returns_agent_list(self, client: TestClient, mock_agent: _Stub) -> None:
        """agent 侧的清单被原样返回。"""
        response = client.get("/api/agent/agents")
        assert response.status_code == 200
        payload = response.json()
        assert payload[0]["name"] == "kb_qa"

    def test_forwards_service_token(self, client: TestClient, mock_agent: _Stub) -> None:
        """共享密钥被透传给 agent 服务。"""
        client.get("/api/agent/agents")
        assert mock_agent.requests
        assert mock_agent.requests[0].headers.get("X-Agent-Token")


class TestChatProxy:
    """对话代理与 SSE 透传。"""

    def test_streams_sse_unchanged(self, client: TestClient, mock_agent: _Stub) -> None:
        """SSE 字节流原样到达前端。"""
        response = client.post(
            "/api/agent/chat",
            json={"conversation_id": "c1", "message": "你好"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert "event: token" in response.text
        assert "你好" in response.text

    def test_forwards_account_as_identity(self, client: TestClient, mock_agent: _Stub) -> None:
        """游客对话时账号透传为 guest。"""
        client.post("/api/agent/chat", json={"conversation_id": "c1", "message": "你好"})
        body = json.loads(mock_agent.requests[-1].content)
        assert body["account"] == "guest"

    def test_forwards_write_mode(self, client: TestClient, mock_agent: _Stub) -> None:
        """写模式被透传 —— 裁决权在 per_doc 侧。"""
        client.post(
            "/api/agent/chat",
            json={"conversation_id": "c1", "message": "写", "write_mode": "manual"},
        )
        body = json.loads(mock_agent.requests[-1].content)
        assert body["write_mode"] == "manual"

    def test_rejects_invalid_write_mode(self, client: TestClient, mock_agent: _Stub) -> None:
        """非法写模式在代理层就被拒 —— 不浪费一次往返。"""
        response = client.post(
            "/api/agent/chat",
            json={"conversation_id": "c1", "message": "写", "write_mode": "turbo"},
        )
        assert response.status_code == 400
        assert response.json()["code"] == 4000

    def test_rejects_empty_message(self, client: TestClient, mock_agent: _Stub) -> None:
        """空消息被拒。"""
        response = client.post("/api/agent/chat", json={"conversation_id": "c1", "message": ""})
        assert response.status_code == 422


class TestApprovalProxy:
    """审批代理。"""

    def test_lists_pending(self, client: TestClient, mock_agent: _Stub) -> None:
        """待审批列表被透传。"""
        response = client.get("/api/agent/approvals")
        assert response.status_code == 200
        assert response.json() == []

    def test_submits_decision(self, client: TestClient, mock_agent: _Stub) -> None:
        """决策被转发给 agent 服务。"""
        response = client.post(
            "/api/agent/approvals",
            json={
                "conversation_id": "c1",
                "decisions": [{"request_id": "r1", "decision": "approve"}],
            },
        )
        assert response.status_code == 200
        body = json.loads(mock_agent.requests[-1].content)
        assert body["decisions"][0]["decision"] == "approve"
        assert body["account"] == "guest"

    def test_rejects_invalid_decision(self, client: TestClient, mock_agent: _Stub) -> None:
        """非法决策类型在代理层被拒。"""
        response = client.post(
            "/api/agent/approvals",
            json={
                "conversation_id": "c1",
                "decisions": [{"request_id": "r1", "decision": "maybe"}],
            },
        )
        assert response.status_code == 400
        assert response.json()["code"] == 4000


class TestErrorTranslation:
    """错误翻译。"""

    def test_agent_unavailable_returns_502(self, client: TestClient, mock_agent: _Stub) -> None:
        """agent 服务不可用时返回 502 + 可读提示。"""

        def _boom(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused")

        mock_agent.handler = httpx.MockTransport(_boom)

        response = client.get("/api/agent/agents")
        assert response.status_code == 502
        body = response.json()
        assert body["code"] == 5020
        assert "智能体服务" in body["message"]

    def test_agent_401_is_translated(self, client: TestClient, mock_agent: _Stub) -> None:
        """agent 侧鉴权失败被翻译成密钥配置提示。"""

        def _unauthorized(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"code": 4010, "message": "服务间鉴权失败"})

        mock_agent.handler = httpx.MockTransport(_unauthorized)

        response = client.get("/api/agent/agents")
        assert response.status_code == 502
        assert "密钥" in response.json()["message"]

    def test_agent_500_is_translated(self, client: TestClient, mock_agent: _Stub) -> None:
        """agent 侧 5xx 被翻译，不透传原始错误体。"""

        def _server_error(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, content=b"Traceback: secret path /etc/passwd")

        mock_agent.handler = httpx.MockTransport(_server_error)

        response = client.get("/api/agent/agents")
        assert response.status_code == 502
        assert "secret path" not in response.text

    def test_upstream_error_carries_no_detail(self) -> None:
        """UpstreamError 的响应体不含内部细节。"""
        error = UpstreamError()
        assert error.to_dict()["detail"] is None
        assert "智能体" in error.message
