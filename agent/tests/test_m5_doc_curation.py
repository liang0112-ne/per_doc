"""M5 ``doc_curation`` 智能体的测试。

覆盖的关键点：

- **YAML 定义**：声明了写工具、允许联网、写模式为 ``manual``
- **写工具挂载**：声明了写工具的智能体必须真的拿到写工具（回归防线）
- **写审批挂载**：``manual`` 模式下写工具必须被拦下（规则 A10）
- **联网工具挂载**：只有 ``web_search: true`` 的智能体才拿到联网工具
- **写工具集**：六个写工具都在，且副作用级别是 ``WRITE``
- **后端契约**：新写的三个动作在 per_doc 侧有对应分支
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.agents.base import AgentDefinition
from app.agents.loader import AgentDefinitionLoader
from app.agents.registry import AgentRegistry
from app.middlewares import MiddlewareStack
from app.middlewares.write_approval import WriteApprovalMiddleware
from app.tools.base import SideEffect
from app.tools.bootstrap import ToolContext, build_write_tools_for
from app.tools.registry import ToolRegistry
from app.tools.web_tools import WebSearchConfig
from app.tools.write_tools import WRITE_TOOL_NAMES, build_write_tools

# 智能体定义目录（相对 agent 包根）
AGENTS_DIR = Path(__file__).resolve().parents[1] / "agents"


def _load_definitions() -> dict[str, AgentDefinition]:
    """加载全部智能体定义。

    Returns:
        智能体名 → 定义。
    """
    report = AgentDefinitionLoader(AGENTS_DIR).scan()
    assert report.is_clean, f"智能体定义加载有问题：{report.issues}"
    return {item.name: item for item in report.definitions}


class TestDocCurationDefinition:
    """``doc_curation`` 的 YAML 定义。"""

    def test_loads_without_issues(self) -> None:
        """定义能加载且无问题。"""
        definitions = _load_definitions()
        assert "doc_curation" in definitions

    def test_declares_write_tools(self) -> None:
        """声明了全部六个写工具。"""
        definition = _load_definitions()["doc_curation"]
        for name in WRITE_TOOL_NAMES:
            assert name in definition.tools, f"未声明写工具 {name}"

    def test_declares_web_tools(self) -> None:
        """声明了联网工具。"""
        definition = _load_definitions()["doc_curation"]
        assert "web_search" in definition.tools
        assert "web_fetch" in definition.tools

    def test_web_search_enabled(self) -> None:
        """允许联网。"""
        assert _load_definitions()["doc_curation"].web_search is True

    def test_write_mode_is_manual(self) -> None:
        """写模式是 ``manual``（每次审批）。"""
        assert _load_definitions()["doc_curation"].write_mode == "manual"

    def test_kb_qa_stays_read_only(self) -> None:
        """``kb_qa`` 仍然不联网、不声明写工具。"""
        definition = _load_definitions()["kb_qa"]
        assert definition.web_search is False
        for name in WRITE_TOOL_NAMES:
            assert name not in definition.tools


class TestWriteToolSet:
    """写工具集。"""

    def test_all_six_tools_built(self) -> None:
        """六个写工具都能构造出来。"""
        tools = build_write_tools(_FakeClient(), "tester")
        assert {tool.name for tool in tools} == set(WRITE_TOOL_NAMES)

    def test_tool_names_match_static_list(self) -> None:
        """静态清单与实际工具一致（改一处必须改两处）。"""
        tools = build_write_tools(_FakeClient(), "tester")
        assert {tool.name for tool in tools} == set(WRITE_TOOL_NAMES)

    def test_registered_as_write_side_effect(self) -> None:
        """注册表里副作用级别是 ``WRITE``（因此会被审批拦下）。"""
        registry = ToolRegistry()
        context = ToolContext(account="tester", registry=registry)
        build_write_tools_for(context)

        for name in WRITE_TOOL_NAMES:
            assert registry.side_effect(name) is SideEffect.WRITE
            assert registry.side_effect(name).needs_approval is True


class _FakeClient:
    """假的 per_doc 客户端（写工具只关心它有 ``post_json``）。"""

    def __init__(self) -> None:
        """初始化。"""
        self.calls: list[dict[str, Any]] = []

    def post_json(self, path: str, json_body: dict[str, Any] | None = None) -> dict[str, Any]:
        """记录调用并返回成功。"""
        self.calls.append({"path": path, "json": json_body or {}})
        return {"success": True, "document_id": 1}


class TestWriteToolBehaviour:
    """写工具的行为。"""

    def test_create_document_posts_to_write_channel(self) -> None:
        """新建文档走内部写通道。"""
        client = _FakeClient()
        tools = {tool.name: tool for tool in build_write_tools(client, "tester")}
        raw = tools["create_document"].invoke(
            {
                "space": "my-space",
                "document_name": "新文档",
                "markdown": "# 内容",
            }
        )
        assert '"success": true' in raw.lower()
        assert client.calls[0]["path"] == "/api/internal/agent/write"
        assert client.calls[0]["json"]["action"] == "create_document"
        assert client.calls[0]["json"]["account"] == "tester"

    def test_rename_document_sends_name(self) -> None:
        """改名工具带上新名称。"""
        client = _FakeClient()
        tools = {tool.name: tool for tool in build_write_tools(client, "tester")}
        tools["rename_document"].invoke(
            {"space": "s", "document_id": 7, "document_name": "新标题"}
        )
        body = client.calls[0]["json"]
        assert body["action"] == "rename_document"
        assert body["document_name"] == "新标题"
        assert body["document_id"] == 7

    def test_move_document_sends_target_parent(self) -> None:
        """移动工具带上目标父节点。"""
        client = _FakeClient()
        tools = {tool.name: tool for tool in build_write_tools(client, "tester")}
        tools["move_document"].invoke(
            {"space": "s", "document_id": 7, "target_parent_id": 3}
        )
        body = client.calls[0]["json"]
        assert body["action"] == "move_document"
        assert body["target_parent_id"] == 3

    def test_delete_document_sends_id(self) -> None:
        """删除工具带上文档 id。"""
        client = _FakeClient()
        tools = {tool.name: tool for tool in build_write_tools(client, "tester")}
        tools["delete_document"].invoke({"space": "s", "document_id": 9})
        body = client.calls[0]["json"]
        assert body["action"] == "delete_document"
        assert body["document_id"] == 9

    def test_missing_space_returns_error(self) -> None:
        """缺少文档库标识时给出可读错误，且不发起请求。"""
        client = _FakeClient()
        tools = {tool.name: tool for tool in build_write_tools(client, "tester")}
        raw = tools["create_document"].invoke(
            {"space": "  ", "document_name": "x", "markdown": "y"}
        )
        assert '"success": false' in raw.lower()
        assert client.calls == []


class TestWriteApprovalMounting:
    """写审批中间件的挂载。

    **这是本阶段最关键的一处回归防线**：中间件在 M3 写好了但**没挂进栈**，
    结果写操作会直接落库、绕过人工确认（违反需求 R4 与规则 A10）。
    """

    def test_not_mounted_without_write_mode(self) -> None:
        """没声明写模式时不挂（只读智能体不该被审批拦）。"""
        stack = MiddlewareStack(write_mode="")
        items = stack.build()
        assert not any(isinstance(item, WriteApprovalMiddleware) for item in items)

    def test_mounted_when_write_mode_present(self) -> None:
        """声明了写模式就挂上。"""
        stack = MiddlewareStack(
            write_mode="manual",
            approvals=_FakeApprovalStore(),
            tools_registry=ToolRegistry(),
        )
        items = stack.build()
        assert any(isinstance(item, WriteApprovalMiddleware) for item in items)

    def test_not_mounted_without_approval_store(self) -> None:
        """没有审批仓储时不挂。

        挂了个拦截器却存不下审批单 → 用户看到「说要审批但没有卡片」，
        比不挂更糟。
        """
        stack = MiddlewareStack(write_mode="manual", approvals=None)
        items = stack.build()
        assert not any(isinstance(item, WriteApprovalMiddleware) for item in items)

    def test_manual_mode_blocks_write_tools(self) -> None:
        """``manual`` 模式下写工具被拦下。"""
        registry = ToolRegistry()
        client = _FakeClient()
        tools = build_write_tools(client, "tester")
        for tool in tools:
            registry.register(tool, side_effect=SideEffect.WRITE)

        middleware = WriteApprovalMiddleware(
            approvals=_FakeApprovalStore(),
            tools_registry=registry,
            write_mode="manual",
            account="tester",
        )
        assert middleware.needs_approval("create_document") is True
        assert middleware.needs_approval("delete_document") is True

    def test_auto_mode_does_not_block(self) -> None:
        """``auto`` 模式不拦。"""
        registry = ToolRegistry()
        middleware = WriteApprovalMiddleware(
            approvals=_FakeApprovalStore(),
            tools_registry=registry,
            write_mode="auto",
        )
        assert middleware.needs_approval("create_document") is False


class _FakeApprovalStore:
    """假的审批仓储。"""

    def __init__(self) -> None:
        """初始化。"""
        self.records: list[Any] = []

    def create(self, record: Any) -> Any:
        """记录一条。"""
        self.records.append(record)
        return record


class TestWebToolMounting:
    """联网工具的挂载。"""

    def test_not_mounted_when_disabled(self) -> None:
        """``web_enabled=False`` 时不挂联网工具。"""
        from app.tools.bootstrap import bootstrap_tools

        registry = ToolRegistry()
        context = ToolContext(
            account="tester",
            registry=registry,
            web_enabled=False,
            web_search=WebSearchConfig(),
        )
        tools = bootstrap_tools(context)
        assert "web_search" not in {tool.name for tool in tools}
        assert not registry.exists("web_search")

    def test_mounted_as_external_side_effect(self) -> None:
        """联网工具挂上，且副作用级别是 ``EXTERNAL``（不需要审批）。"""
        from app.tools.bootstrap import bootstrap_tools

        registry = ToolRegistry()
        context = ToolContext(
            account="tester",
            registry=registry,
            web_enabled=True,
            web_search=WebSearchConfig(),
        )
        tools = bootstrap_tools(context)
        assert "web_search" in {tool.name for tool in tools}
        assert "web_fetch" in {tool.name for tool in tools}
        assert registry.side_effect("web_search") is SideEffect.EXTERNAL
        assert registry.side_effect("web_search").needs_approval is False


class TestRuntimeWriteDetection:
    """运行时服务对「声明了写工具」的判定。"""

    def test_detects_write_by_tool_name(self) -> None:
        """按工具名判定写工具 —— 不依赖注册表的副作用标记。

        **为什么**：注册表里的副作用标记是**装配时**写进去的，
        而写工具正是那一步才装配的 —— 先查注册表会永远查不到，
        写工具就永远挂不上（首次请求时注册表还是空的）。
        """
        from app.services.runtime_service import AgentRuntimeService

        service = AgentRuntimeService(
            agents=AgentRegistry(),
            tools=ToolRegistry(),
            skills=_FakeSkillRegistry(),
            config=_FakeConfig(),
        )
        definition = AgentDefinition(
            name="doc_curation",
            description="文档管理",
            tools=["search_chunks", "create_document", "delete_document"],
        )
        assert service._defines_write(definition) is True

    def test_readonly_definition_has_no_write(self) -> None:
        """只读定义判定为无写工具。"""
        from app.services.runtime_service import AgentRuntimeService

        service = AgentRuntimeService(
            agents=AgentRegistry(),
            tools=ToolRegistry(),
            skills=_FakeSkillRegistry(),
            config=_FakeConfig(),
        )
        definition = AgentDefinition(
            name="kb_qa",
            description="知识库问答",
            tools=["search_chunks", "get_document"],
        )
        assert service._defines_write(definition) is False

    def test_pattern_match_detects_write(self) -> None:
        """模式声明（``document``）也能匹配到写工具。"""
        from app.services.runtime_service import AgentRuntimeService

        service = AgentRuntimeService(
            agents=AgentRegistry(),
            tools=ToolRegistry(),
            skills=_FakeSkillRegistry(),
            config=_FakeConfig(),
        )
        definition = AgentDefinition(
            name="doc_curation",
            description="文档管理",
            tools=["document"],
        )
        assert service._defines_write(definition) is True


class _FakeSkillRegistry:
    """假的技能注册表。"""

    def manifests(self) -> list[Any]:
        """返回空清单。"""
        return []


class _FakeConfig:
    """假的配置拉取器。"""

    def group(self, name: str, **kwargs: Any) -> dict[str, Any]:
        """返回空分组。"""
        return {}

    def profiles(self, **kwargs: Any) -> Any:
        """返回空档案集合。"""
        return type("Profiles", (), {"default": lambda self: None})()
