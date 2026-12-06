"""M7：代理层契约 + 配置项的测试。

**为什么需要这组测试**：M7 改了**跨进程契约**（审批载荷多三个字段、
智能体清单多两个字段），而契约这种东西一旦两端不一致，
表现是「前端拿到 undefined 然后渲染出空白」—— 不报错，只是什么都不显示。

所以这里测的是**代理层是否原样透传**：

| 契约 | 两端不一致时的表现 |
|---|---|
| ``diff`` / ``decided_args`` / ``decision`` | 审批卡片不显示「改了什么」 |
| ``capabilities`` / ``write_mode`` | 切换器不显示能力徽标 |

**为什么还要测配置项**：``vector_index_max_mb`` 是「上限旋钮」。
如果它没被声明在 ``GROUP_SPECS`` 里，前端就渲染不出来、
后端也不校验范围 —— 配置项等于不存在。
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.services.agent_settings_service import GROUP_RETRIEVAL, group_spec_map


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
                json=[
                    {
                        "name": "kb_qa",
                        "description": "知识库问答",
                        "version": "0.1.0",
                        "capabilities": ["read"],
                        "write_mode": "manual",
                    },
                    {
                        "name": "doc_curation",
                        "description": "文档整理",
                        "version": "0.1.0",
                        "capabilities": ["read", "write"],
                        "write_mode": "manual",
                    },
                ],
            )
        if request.url.path == "/agent/approvals":
            return httpx.Response(
                200,
                json=[
                    {
                        "request_id": "ap_1",
                        "tool": "update_document",
                        "args": {"document_name": "旧名"},
                        "diff": [
                            {
                                "field": "document_name",
                                "label": "文档名称",
                                "before": "旧名",
                                "after": "新名",
                                "kind": "text",
                            }
                        ],
                        "decided_args": {"document_name": "新名"},
                        "decision": "edit",
                    }
                ],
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


class TestAgentSummaryProxy:
    """智能体清单的代理契约。"""

    def test_capabilities_are_passed_through(self, client: TestClient, mock_agent: _Stub) -> None:
        """能力声明原样透传 —— 切换器靠它渲染徽标。"""
        response = client.get("/api/agent/agents")

        assert response.status_code == 200
        items = response.json()
        assert items[0]["capabilities"] == ["read"]
        assert items[1]["capabilities"] == ["read", "write"]

    def test_write_mode_is_passed_through(self, client: TestClient, mock_agent: _Stub) -> None:
        """写模式原样透传。"""
        response = client.get("/api/agent/agents")

        items = response.json()
        assert items[0]["write_mode"] == "manual"

    def test_description_is_available_for_the_switcher(self, client: TestClient, mock_agent: _Stub) -> None:
        """描述透传 —— 切换器要显示「这个智能体干什么的」。"""
        response = client.get("/api/agent/agents")

        items = response.json()
        assert items[1]["description"] == "文档整理"


class TestApprovalDiffProxy:
    """审批 diff 的代理契约。"""

    def test_diff_is_passed_through(self, client: TestClient, mock_agent: _Stub) -> None:
        """diff 原样透传 —— 审批卡片靠它显示「改了什么」。"""
        response = client.get("/api/agent/approvals")

        assert response.status_code == 200
        items = response.json()
        assert items[0]["diff"][0]["field"] == "document_name"
        assert items[0]["diff"][0]["label"] == "文档名称"
        assert items[0]["diff"][0]["before"] == "旧名"
        assert items[0]["diff"][0]["after"] == "新名"

    def test_decided_args_and_decision_are_passed_through(
        self, client: TestClient, mock_agent: _Stub
    ) -> None:
        """决策结果透传 —— 前端据此把卡片切成「已决定」态。"""
        response = client.get("/api/agent/approvals")

        items = response.json()
        assert items[0]["decided_args"] == {"document_name": "新名"}
        assert items[0]["decision"] == "edit"


class TestVectorIndexMaxMbSetting:
    """``vector_index_max_mb`` 配置项。"""

    def test_setting_is_declared(self) -> None:
        """配置项在检索分组里声明 —— 否则前端渲染不出来。"""
        specs = group_spec_map()[GROUP_RETRIEVAL].specs
        keys = {spec.key for spec in specs}

        assert "vector_index_max_mb" in keys

    def test_default_is_256mb(self) -> None:
        """默认 256 MB。"""
        specs = group_spec_map()[GROUP_RETRIEVAL].specs
        spec = next(s for s in specs if s.key == "vector_index_max_mb")

        assert spec.default == 256

    def test_bounds_are_enforced(self) -> None:
        """范围被限定 —— 太小会让向量路彻底不通，太大会吃光内存。"""
        specs = group_spec_map()[GROUP_RETRIEVAL].specs
        spec = next(s for s in specs if s.key == "vector_index_max_mb")

        assert spec.minimum == 16
        assert spec.maximum == 8192

    def test_setting_is_exported_to_agent(self) -> None:
        """配置会被下发给 agent 服务 —— 上限要真的生效。"""
        from app.services.agent_settings_service import EXPORTED_GROUPS

        assert GROUP_RETRIEVAL in EXPORTED_GROUPS


class TestApprovalSchemaMirror:
    """代理层 schema 必须能承载新字段。"""

    def test_approval_out_accepts_diff(self) -> None:
        """``AgentApprovalOut`` 能解析带 diff 的载荷。"""
        from app.schemas.agent_proxy import AgentApprovalOut

        payload: dict[str, Any] = {
            "request_id": "ap_1",
            "tool": "update_document",
            "args": {},
            "diff": [
                {
                    "field": "document_name",
                    "label": "文档名称",
                    "before": "旧名",
                    "after": "新名",
                    "kind": "text",
                }
            ],
            "decided_args": {"document_name": "新名"},
            "decision": "edit",
        }

        parsed = AgentApprovalOut.model_validate(payload)
        assert parsed.diff is not None
        assert parsed.diff[0]["label"] == "文档名称"
        assert parsed.decision == "edit"

    def test_approval_out_allows_missing_diff(self) -> None:
        """diff 可以缺席 —— 老版本 agent 不带这个字段也不该报错。

        缺席时退化成**空列表**而不是 ``None``：前端要能直接
        ``v-for`` 渲染，不必写 ``(diff || [])``。
        """
        from app.schemas.agent_proxy import AgentApprovalOut

        parsed = AgentApprovalOut.model_validate(
            {"request_id": "ap_1", "tool": "x", "args": {}}
        )

        assert parsed.diff == []

    def test_summary_out_accepts_capabilities(self) -> None:
        """``AgentSummaryOut`` 能解析带能力的清单条目。"""
        from app.schemas.agent_proxy import AgentSummaryOut

        parsed = AgentSummaryOut.model_validate(
            {
                "name": "kb_qa",
                "description": "知识库问答",
                "version": "0.1.0",
                "capabilities": ["read"],
                "write_mode": "manual",
            }
        )

        assert parsed.capabilities == ["read"]
        assert parsed.write_mode == "manual"

    def test_summary_out_allows_missing_capabilities(self) -> None:
        """能力可以缺席 —— 老版本 agent 不带也不该报错。

        缺席时退化成**空列表**：前端据此判断「这个智能体没声明能力」，
        于是不渲染徽标，而不是渲染一个空白徽标。
        """
        from app.schemas.agent_proxy import AgentSummaryOut

        parsed = AgentSummaryOut.model_validate(
            {"name": "kb_qa", "description": "d", "version": "0.1.0"}
        )

        assert parsed.capabilities == []
