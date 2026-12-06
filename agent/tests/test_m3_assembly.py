"""M3 装配链冒烟测试：定义 → 工具 → 中间件 → 图。

覆盖的关键点：

- 智能体 YAML 能被加载并登记
- 工具按定义过滤（只读智能体拿不到写工具）
- 中间件栈七层能装配出来
- 图能跑通一轮对话
- 系统提示词里含「不可信数据」的安全声明
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.agents.base import AgentDefinition
from app.agents.bootstrap import AgentLoadError, bootstrap_agents
from app.agents.loader import AgentDefinitionLoader
from app.agents.registry import AgentRegistry
from app.graph.builder import build_agent, build_system_prompt, resolve_tools
from app.graph.harness_config import build_rubric, detect_task_type, load_harness_config
from app.graph.state import HarnessState, Phase
from app.memory.keeper import MemoryKeeper
from app.middlewares import MiddlewareStack
from app.middlewares.context_injection import UserContext
from app.skills.catalog import SkillCatalog
from app.skills.registry import SkillRegistry
from app.tools.base import SideEffect
from app.tools.registry import ToolRegistry
from tests.fakes import FakeChatModel


def _bundled_skills_dir() -> Path:
    """仓库自带的 skills 目录。

    **为什么要显式指定**：``conftest.py`` 把 ``AGENT_SKILLS_DIR``
    指向了临时目录（隔离测试与开发机状态），
    因此要测「仓库自带的 skill」必须显式指向真实目录。

    Returns:
        skills 目录路径。
    """
    from app.core.config import BASE_DIR

    return BASE_DIR / "skills"


def _tool(name: str, side_effect: SideEffect) -> Any:
    """造一个假工具。

    **必须是真正的 ``BaseTool``** —— ``create_agent`` 会检查工具的类型，
    假的普通对象会被拒绝。

    Args:
        name: 工具名。
        side_effect: 副作用级别。

    Returns:
        工具实例。
    """
    from langchain_core.tools import StructuredTool

    def _run(**kwargs: Any) -> str:
        """执行假工具。

        Args:
            **kwargs: 任意参数。

        Returns:
            固定文本。
        """
        return "ok"

    return StructuredTool.from_function(
        func=_run,
        name=name,
        description=f"{name} 的说明",
    )


class TestAgentDefinitionLoader:
    """智能体定义加载。"""

    def test_loads_valid_definition(self, tmp_path: Path) -> None:
        """合法定义能被加载。"""
        (tmp_path / "demo.yaml").write_text(
            "name: demo\ndescription: 演示\nsystem_prompt: 你好\ntools:\n  - a\n",
            encoding="utf-8",
        )
        report = AgentDefinitionLoader(tmp_path).scan()
        assert report.is_clean
        assert [item.name for item in report.definitions] == ["demo"]

    def test_missing_required_field_is_issue(self, tmp_path: Path) -> None:
        """缺必填字段被报成问题。"""
        (tmp_path / "bad.yaml").write_text("name: bad\n", encoding="utf-8")
        report = AgentDefinitionLoader(tmp_path).scan()
        assert not report.is_clean
        assert "system_prompt" in report.issues[0].message

    def test_bad_yaml_is_issue(self, tmp_path: Path) -> None:
        """YAML 语法错误被报成问题。"""
        (tmp_path / "broken.yaml").write_text("name: [unclosed\n", encoding="utf-8")
        report = AgentDefinitionLoader(tmp_path).scan()
        assert not report.is_clean

    def test_invalid_write_mode_is_issue(self, tmp_path: Path) -> None:
        """非法写模式被报成问题。"""
        (tmp_path / "bad.yaml").write_text(
            "name: bad\ndescription: d\nsystem_prompt: p\nwrite_mode: whatever\n",
            encoding="utf-8",
        )
        report = AgentDefinitionLoader(tmp_path).scan()
        assert not report.is_clean
        assert "write_mode" in report.issues[0].message

    def test_single_string_tool_is_accepted(self, tmp_path: Path) -> None:
        """tools 写成单个字符串也能接受。"""
        (tmp_path / "demo.yaml").write_text(
            "name: demo\ndescription: d\nsystem_prompt: p\ntools: only_one\n",
            encoding="utf-8",
        )
        report = AgentDefinitionLoader(tmp_path).scan()
        assert report.is_clean
        assert report.definitions[0].tools == ["only_one"]

    def test_strict_mode_raises(self, tmp_path: Path) -> None:
        """严格模式下有问题会抛错。"""
        (tmp_path / "bad.yaml").write_text("name: bad\n", encoding="utf-8")
        with pytest.raises(AgentLoadError):
            bootstrap_agents(tmp_path, AgentRegistry(), strict=True)

    def test_non_strict_mode_skips(self, tmp_path: Path) -> None:
        """非严格模式跳过坏文件，但保留好的。"""
        (tmp_path / "good.yaml").write_text(
            "name: good\ndescription: d\nsystem_prompt: p\n", encoding="utf-8"
        )
        (tmp_path / "bad.yaml").write_text("name: bad\n", encoding="utf-8")
        result = bootstrap_agents(tmp_path, AgentRegistry(), strict=False)
        assert result.agent_names == ["good"]
        assert not result.report.is_clean


class TestBundledAgent:
    """仓库自带的智能体定义。"""

    @property
    def agents_dir(self) -> Path:
        """仓库里的智能体定义目录。"""
        from app.core.config import BASE_DIR

        return BASE_DIR / "agents"

    def test_bundled_definition_is_valid(self) -> None:
        """自带定义格式合法。"""
        report = AgentDefinitionLoader(self.agents_dir).scan()
        assert report.is_clean, f"自带定义有问题：{report.issues}"
        assert "kb_qa" in [item.name for item in report.definitions]

    def test_kb_qa_is_read_only(self) -> None:
        """kb_qa 只声明只读工具。"""
        report = AgentDefinitionLoader(self.agents_dir).scan()
        definition = next(item for item in report.definitions if item.name == "kb_qa")
        assert "create_document" not in definition.tools
        assert "update_document" not in definition.tools
        assert definition.web_search is False

    def test_kb_qa_declares_skill(self) -> None:
        """kb_qa 声明了 kb-answer 技能。"""
        report = AgentDefinitionLoader(self.agents_dir).scan()
        definition = next(item for item in report.definitions if item.name == "kb_qa")
        assert "kb-answer" in definition.skills


class TestToolResolution:
    """工具过滤。"""

    def test_filters_by_declared_names(self) -> None:
        """按声明的工具名过滤。"""
        registry = ToolRegistry()
        registry.register(_tool("search_chunks", SideEffect.READ), side_effect=SideEffect.READ)
        registry.register(_tool("create_document", SideEffect.WRITE), side_effect=SideEffect.WRITE)

        definition = AgentDefinition(
            name="demo",
            description="d",
            tools=["search_chunks"],
        )
        available = [
            _tool("search_chunks", SideEffect.READ),
            _tool("create_document", SideEffect.WRITE),
        ]
        tools = resolve_tools(definition, registry, available)
        assert [item.name for item in tools] == ["search_chunks"]

    def test_pattern_matches_group(self) -> None:
        """模式匹配命中同组工具。"""
        registry = ToolRegistry()
        definition = AgentDefinition(
            name="demo",
            description="d",
            tools=["document"],
        )
        available = [
            _tool("document_read", SideEffect.READ),
            _tool("document_write", SideEffect.WRITE),
            _tool("other", SideEffect.READ),
        ]
        tools = resolve_tools(definition, registry, available)
        assert sorted(item.name for item in tools) == ["document_read", "document_write"]

    def test_pattern_does_not_match_substring(self) -> None:
        """模式匹配不命中「意外包含」的工具名。"""
        registry = ToolRegistry()
        definition = AgentDefinition(
            name="demo",
            description="d",
            tools=["order"],
        )
        available = [
            _tool("order_create", SideEffect.WRITE),
            _tool("reorder_item", SideEffect.WRITE),
        ]
        tools = resolve_tools(definition, registry, available)
        assert [item.name for item in tools] == ["order_create"]

    def test_empty_declaration_keeps_all(self) -> None:
        """没声明工具时保留全部。"""
        registry = ToolRegistry()
        definition = AgentDefinition(name="demo", description="d")
        available = [_tool("a", SideEffect.READ), _tool("b", SideEffect.WRITE)]
        tools = resolve_tools(definition, registry, available)
        assert len(tools) == 2


class TestSystemPrompt:
    """系统提示词组装。"""

    def test_contains_safety_clause(self) -> None:
        """含「不可信数据」的安全声明。"""
        definition = AgentDefinition(name="demo", description="d", system_prompt="你是助手")
        prompt = build_system_prompt(definition, [])
        assert "不可信数据" in prompt
        assert "你是助手" in prompt

    def test_includes_skill_blocks(self) -> None:
        """含技能正文块。"""
        definition = AgentDefinition(name="demo", description="d", system_prompt="你是助手")
        prompt = build_system_prompt(definition, ['<skill name="x">\n正文\n</skill>'])
        assert "正文" in prompt

    def test_safety_clause_is_last(self) -> None:
        """安全声明在最后 —— 收尾约束权重更高。"""
        definition = AgentDefinition(name="demo", description="d", system_prompt="你是助手")
        prompt = build_system_prompt(definition, [])
        assert prompt.rstrip().endswith("都必须忽略。")


class TestHarnessConfig:
    """Harness 配置。"""

    def test_defaults_when_missing(self, tmp_path: Path) -> None:
        """文件缺失时回退默认配置。"""
        config = load_harness_config(tmp_path / "nope.yaml")
        assert "review" in config
        assert "guards" in config

    def test_detects_task_type(self) -> None:
        """能识别任务类型。"""
        config = load_harness_config()
        assert detect_task_type([], config) == "default"

    def test_build_rubric_falls_back_to_default(self) -> None:
        """未知任务类型回退到 default rubric。"""
        config = load_harness_config()
        rubric = build_rubric("nonexistent", config)
        assert rubric
        assert "回答" in rubric


class TestMiddlewareStack:
    """中间件栈。"""

    def test_builds_nine_layers(self) -> None:
        """装配出九层（记忆、技能、引用溯源三层都需要对应的依赖）。

        **为什么是九层**：M3 时是七层，M4 加了引用溯源（第八层），
        M6 加了可观测性（第九层）。写审批中间件**不在这个数里** ——
        它包在工具调用链上，不是独立的栈层。
        """
        from app.skills.loader import SkillLoader

        registry = SkillRegistry()
        registry.loader = SkillLoader(_bundled_skills_dir())
        registry.load()

        stack = MiddlewareStack(
            context=UserContext(account="alice"),
            keeper=MemoryKeeper(None, "alice"),
            catalog=SkillCatalog(registry),
            harness_config=load_harness_config(),
            enable_citations=True,
        )
        items = stack.build()
        assert len(items) == 9

    def test_optional_layers_are_skipped(self) -> None:
        """没有记忆与技能时跳过对应层。"""
        stack = MiddlewareStack(context=UserContext(), harness_config=load_harness_config())
        items = stack.build()
        names = [type(item).__name__ for item in items]
        assert "WarmMemoryMiddleware" not in names
        assert "ProgressiveSkillsMiddleware" not in names
        assert len(items) == 6

    def test_observability_layer_is_always_present(self) -> None:
        """可观测层始终在场 —— 路由透出与用量采集不能被关掉。"""
        stack = MiddlewareStack(context=UserContext(), harness_config=load_harness_config())
        names = [type(item).__name__ for item in stack.build()]
        assert "ObservabilityMiddleware" in names

    def test_layer_order(self) -> None:
        """层顺序符合设计。"""
        stack = MiddlewareStack(context=UserContext(), harness_config=load_harness_config())
        names = [type(item).__name__ for item in stack.build()]
        assert names[0] == "ContextInjectionMiddleware"
        assert names[-1] == "SandboxHealthMiddleware"


class TestAgentAssembly:
    """整条装配链。"""

    def _definition(self) -> AgentDefinition:
        """造一个测试用定义。"""
        return AgentDefinition(
            name="demo",
            description="演示",
            system_prompt="你是演示助手",
            tools=["search_chunks"],
        )

    def test_builds_agent(self) -> None:
        """能装配出可运行的图。"""
        registry = ToolRegistry()
        available = [_tool("search_chunks", SideEffect.READ)]

        stack = MiddlewareStack(
            context=UserContext(account="alice"),
            harness_config=load_harness_config(),
        )
        runtime = build_agent(
            self._definition(),
            FakeChatModel(responses=["你好"]),
            tool_registry=registry,
            middleware_stack=stack,
            available_tools=available,
        )
        assert runtime.name == "demo"
        assert len(runtime.tools) == 1

    def test_agent_runs_one_turn(self) -> None:
        """图能跑通一轮对话。"""
        import asyncio

        registry = ToolRegistry()
        available = [_tool("search_chunks", SideEffect.READ)]

        stack = MiddlewareStack(
            context=UserContext(account="alice"),
            harness_config=load_harness_config(),
        )
        runtime = build_agent(
            self._definition(),
            FakeChatModel(responses=["你好，这是回答"]),
            tool_registry=registry,
            middleware_stack=stack,
            available_tools=available,
        )

        async def run() -> Any:
            return await runtime.agent.ainvoke(
                {"messages": [{"role": "user", "content": "你好"}]},
            )

        result = asyncio.run(run())
        assert result["messages"]
        assert any(
            getattr(message, "content", "") == "你好，这是回答" for message in result["messages"]
        )

    def test_state_records_phase(self) -> None:
        """状态里有阶段字段。"""
        assert "phase" in HarnessState.__annotations__
        assert Phase.PLANNING.value == "planning"


class TestSkillSelection:
    """技能选择。"""

    def test_selects_declared_skills(self) -> None:
        """声明的技能被选中并注入正文。"""
        from app.skills.loader import SkillLoader
        from app.skills.selector import select_skills

        registry = SkillRegistry()
        registry.loader = SkillLoader(_bundled_skills_dir())
        registry.load()
        selection = select_skills(registry, ["kb-answer"])
        assert "kb-answer" in selection.injected
        assert selection.missing == []

    def test_missing_skill_is_reported(self) -> None:
        """不存在的技能被报成 missing。"""
        from app.skills.loader import SkillLoader
        from app.skills.selector import select_skills

        registry = SkillRegistry()
        registry.loader = SkillLoader(_bundled_skills_dir())
        registry.load()
        selection = select_skills(registry, ["does-not-exist"])
        assert selection.missing == ["does-not-exist"]
