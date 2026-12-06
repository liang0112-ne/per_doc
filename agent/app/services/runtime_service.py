"""智能体运行时服务：把各模块按请求装配起来。

**它是「装配的总装」**——本身不含业务逻辑，只负责把
「定义 → 工具 → 中间件 → 图」串起来，并管理生命周期。

**为什么按请求装配而不是按进程**：图里绑定了本次请求的上下文
（Cookie、账号、记忆管家）。按进程装配会让「A 用户的上下文
进了 B 用户的对话」——这是权限事故。

**缓存的是什么**：模型档案与配置（版本号驱动），
这些是**跨请求复用**的，且与用户无关。

**依赖方向**：本模块只依赖各模块的**接口**，
不认识具体的存储实现（可插拔底座）。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from app.agents.base import AgentDefinition
from app.agents.registry import AgentRegistry
from app.approvals.repository import ApprovalStore
from app.config.provider import ConfigProvider
from app.core.exceptions import AgentError
from app.graph.builder import AgentRuntime, build_agent
from app.graph.checkpointer import build_thread_id, get_checkpointer
from app.graph.harness_config import build_rubric, detect_task_type, load_harness_config
from app.llm.chat_model import build_with_fallback
from app.memory.config import MemoryConfig
from app.memory.keeper import MemoryKeeper
from app.middlewares import MiddlewareStack
from app.middlewares.context_injection import UserContext
from app.skills.base import SCOPE_COMMON
from app.skills.catalog import OverlaySkill, SkillCatalog
from app.skills.registry import SkillRegistry
from app.skills.user_store import UserSkillProvider
from app.tools.bootstrap import ToolContext, bootstrap_tools
from app.tools.registry import ToolRegistry
from app.tools.web_tools import WebSearchConfig
from app.tools.write_tools import WRITE_TOOL_NAMES

logger = logging.getLogger(__name__)


@dataclass
class RuntimeRequest:
    """一次对话的装配请求。

    Attributes:
        account: 调用者账号。
        conversation_id: 会话标识。
        message: 用户输入。
        cookies: 调用者 Cookie（透传给 per_doc）。
        space: 限定的文档库标识。
        agent: 指定的智能体名；为空时由路由决定。
        write_mode: 单次请求的写模式覆盖。
    """

    account: str = "guest"
    conversation_id: str = ""
    message: str = ""
    cookies: dict[str, str] = field(default_factory=dict)
    space: str | None = None
    agent: str | None = None
    write_mode: str | None = None
    #: 本轮的路由判定（``agent`` / ``reason`` / ``source``）。
    #:
    #: **为什么要带上它**：前端要显示「这轮由哪个智能体接的、为什么」——
    #: 用户显式选了智能体时是「你指定的」，路由判定时是「因为你的问法像在查资料」。
    #: 不透出的话，前端只能靠猜（或者干脆不显示）。
    routing: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentRuntimeService:
    """智能体运行时服务。

    Attributes:
        agents: 智能体注册表。
        tools: 工具注册表。
        skills: 技能注册表。
        config: 配置拉取器。
        store: 持久化后端。
        _harness: Harness 配置。
        _model: 缓存的模型实例。
        _model_version: 模型实例对应的配置版本。
    """

    agents: AgentRegistry
    tools: ToolRegistry
    skills: SkillRegistry
    config: ConfigProvider
    store: Any = None
    user_skills: UserSkillProvider | None = None
    _harness: dict[str, Any] = field(default_factory=dict, init=False)
    _model: Any = field(default=None, init=False)
    _model_version: str = field(default="", init=False)
    _router: Any = field(default=None, init=False)

    def harness_config(self) -> dict[str, Any]:
        """取 Harness 配置（懒加载）。

        Returns:
            配置字典。
        """
        if not self._harness:
            self._harness = load_harness_config()
        return self._harness

    def model(self) -> Any:
        """取模型实例（按配置版本缓存）。

        **为什么按版本缓存**：配置版本变了就重建 ——
        这正是「后台改配置免重启生效」在模型层的落地（规则 A12）。

        Returns:
            ChatModel 实例。

        Raises:
            AgentError: 没有可用模型档案。
        """
        profiles = self.config.profiles()
        if self._model is not None and self._model_version == profiles.version:
            return self._model
        try:
            model = build_with_fallback(profiles)
        except AgentError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise AgentError(f"模型实例构造失败：{type(exc).__name__}") from exc
        self._model = model
        self._model_version = profiles.version
        return model

    def memory_config(self) -> MemoryConfig:
        """取记忆层配置。

        Returns:
            配置实例；拉取失败时用默认值。
        """
        try:
            values = self.config.group("memory")
        except Exception:  # noqa: BLE001 - 配置拉不到就用默认值
            return MemoryConfig()
        return MemoryConfig.from_group(values)

    def agent_config(self) -> dict[str, Any]:
        """取智能体分组配置。

        Returns:
            配置字典；拉取失败时返回空字典。
        """
        try:
            return self.config.group("agent")
        except Exception:  # noqa: BLE001
            return {}

    def web_search_config(self) -> WebSearchConfig:
        """取联网搜索配置。

        **配置拉不到时用默认值而不是报错**：联网不可用不该让
        整个智能体起不来 —— 「文档管理」这条链路上，
        查库内文档并不需要联网。

        Returns:
            联网配置。
        """
        try:
            group = self.config.group("web_search")
        except Exception:  # noqa: BLE001 - 配置拉不到就用默认值
            logger.warning("拉取联网搜索配置失败，使用默认配置")
            return WebSearchConfig()
        return WebSearchConfig.from_group(group)

    def default_profile(self) -> Any:
        """取默认模型档案（``builtin`` 联网后端需要它）。

        Returns:
            模型档案；没有可用档案时返回 ``None``。
        """
        try:
            return self.config.profiles().default()
        except Exception:  # noqa: BLE001 - 档案拉不到就用默认值
            logger.warning("拉取模型档案失败，联网搜索的内置后端将不可用")
            return None

    def _approval_ttl(self) -> int:
        """取审批超时（秒）。

        **为什么不用环境变量**：审批时长是**运营参数**（不是部署参数），
        改一次挂起时长不应该要求重启进程 —— 它走 ``agent`` 配置分组。

        Returns:
            超时秒数；配置非法时用默认值 3600。
        """
        values = self.agent_config()
        try:
            ttl = int(values.get("approval_ttl", 3600))
        except (TypeError, ValueError):
            return 3600
        return max(60, min(ttl, 86400))

    def keeper(self, account: str) -> MemoryKeeper:
        """构造记忆管家。

        Args:
            account: 账号。

        Returns:
            记忆管家。
        """
        return MemoryKeeper(self.store, account, self.memory_config())

    def resolve_definition(self, name: str) -> AgentDefinition | None:
        """按名取智能体定义。

        Args:
            name: 智能体名。

        Returns:
            定义；不存在时返回 ``None``。
        """
        return self.agents.get(name)

    def assemble(
        self,
        definition: AgentDefinition,
        request: RuntimeRequest,
        *,
        write_mode: str | None = None,
    ) -> AgentRuntime:
        """装配一次对话所需的运行实例。

        Args:
            definition: 智能体定义。
            request: 装配请求。
            write_mode: 写模式覆盖。

        Returns:
            运行实例。

        Raises:
            AgentError: 装配失败（无可用模型等）。
        """
        model = self.model()

        # 联网工具只在**定义显式声明**时才挂上 ——
        # 「允许联网」是智能体级的权限声明，不该由配置全局放开。
        web_enabled = definition.web_search
        web_config = self.web_search_config() if web_enabled else WebSearchConfig()
        model_profile = self.default_profile() if web_enabled else None

        tool_context = ToolContext(
            account=request.account,
            cookies=dict(request.cookies),
            space=request.space,
            registry=self.tools,
            web_search=web_config,
            web_enabled=web_enabled,
            model_profile=model_profile,
        )
        tools = bootstrap_tools(tool_context)

        # 写工具只在定义声明了写工具时挂上 —— 只读智能体不该有写能力
        if self._defines_write(definition):
            from app.tools.bootstrap import build_write_tools_for

            tools.extend(build_write_tools_for(tool_context))

        keeper = self.keeper(request.account)
        catalog = self._catalog(request.account, definition)

        # 可见文档库：既是权限边界，也是给模型看的上下文
        spaces = self._visible_spaces(request.cookies)

        user_context = UserContext(
            account=request.account,
            spaces=spaces,
            space=request.space,
            warm_brief=keeper.build_warm_brief(),
        )

        harness = self.harness_config()
        task_type = detect_task_type([], harness)
        rubric = build_rubric(task_type, harness)

        # 写模式：定义里的声明是**默认值**，可被本次请求覆盖。
        # **裁决权仍在 per_doc 侧**（规则 A10）—— agent 只是把
        # 「要不要挂起等人确认」这件事表达出来。
        write_mode = write_mode or definition.write_mode or "manual"

        stack = MiddlewareStack(
            context=user_context,
            keeper=keeper,
            catalog=catalog,
            rubric=rubric,
            require_citation=definition.name == "kb_qa",
            enable_citations=definition.name == "kb_qa",
            harness_config=harness,
            tools_registry=self.tools,
            approvals=ApprovalStore(self.store) if self.store is not None else None,
            write_mode=write_mode if self._defines_write(definition) else "",
            account=request.account,
            conversation_id=request.conversation_id,
            approval_ttl=self._approval_ttl(),
            agent_name=definition.name,
            routing_reason=str(request.routing.get("reason", "")),
        )

        return build_agent(
            definition,
            model,
            tool_registry=self.tools,
            middleware_stack=stack,
            skill_registry=self.skills,
            available_tools=tools,
            checkpointer=get_checkpointer(),
            store=self.store,
        )

    def _catalog(self, account: str, definition: AgentDefinition) -> SkillCatalog:
        """构造本次请求的技能目录（磁盘 Skill + 用户私有 Skill）。

        **可见性收窄**：只暴露「智能体 YAML 声明了」或「公共池」的技能。
        精确收窄到 YAML 声明会让公共池里的通用技能不可见 ——
        而公共池的意义正是「所有智能体都能引用」。

        **为什么用户 Skill 按需拉取而不是常驻**：用户 Skill 是**按账号**的，
        常驻进进程级注册表会让 A 用户的 Skill 出现在 B 用户的会话里。

        Args:
            account: 调用者账号。
            definition: 智能体定义。

        Returns:
            本次请求专属的技能目录。
        """
        overlays: list[OverlaySkill] = []
        if self.user_skills is not None:
            for skill in self.user_skills.load(account):
                overlays.append(
                    OverlaySkill(
                        name=skill.name,
                        description=skill.description,
                        allowed_tools=skill.allowed_tools,
                        body=skill.body,
                    )
                )

        allowed = self._allowed_skill_names(definition)
        return SkillCatalog(self.skills, overlays=overlays, allowed_names=allowed)

    def _allowed_skill_names(self, definition: AgentDefinition) -> list[str]:
        """算出本次请求允许暴露的技能名。

        Args:
            definition: 智能体定义。

        Returns:
            允许的技能名列表。
        """
        names: set[str] = set(definition.skills)
        # 公共池与智能体私有目录里的技能对所有智能体可见
        for manifest in self.skills.manifests():
            if manifest.scope in (SCOPE_COMMON, definition.name):
                names.add(manifest.name)
        return sorted(names)

    def _visible_spaces(self, cookies: dict[str, str]) -> list[dict[str, Any]]:
        """解析调用者可见的文档库。

        **失败时返回空列表** —— 拿不到权限信息就当什么都看不到，
        这是白名单语义。

        Args:
            cookies: 调用者 Cookie。

        Returns:
            可见库列表。
        """
        from app.integrations.per_doc_client import PerDocClient
        from app.retrieval.visibility import resolve_visible_spaces

        try:
            return resolve_visible_spaces(PerDocClient(), cookies)
        except Exception:  # noqa: BLE001 - 拿不到就当什么都看不到
            logger.warning("解析可见文档库失败", exc_info=True)
            return []

    def _defines_write(self, definition: AgentDefinition) -> bool:
        """定义里是否声明了写工具。

        **为什么按「工具名」判定而不是查注册表**：注册表里的副作用标记
        是**装配时**写进去的，而写工具正是**这一步**才装配的 ——
        先查注册表会永远查不到（首次请求时注册表还是空的），
        写工具就永远挂不上。

        因此这里用「**这个工具名是不是写工具**」的静态清单判定。
        清单与 ``app.tools.write_tools`` 一一对应，改动时必须同步。

        **匹配规则与 ``resolve_tools`` 一致**（精确 → 下划线前缀 → 子串）——
        两处口径不同会出现「声明了却判定为只读」的错配：
        YAML 里写 ``document``（模式）时应当能匹配到 ``create_document``。

        Args:
            definition: 智能体定义。

        Returns:
            是否声明了写工具。
        """
        for pattern in definition.tools:
            name = str(pattern or "").strip()
            if not name:
                continue
            if name in WRITE_TOOL_NAMES:
                return True
            if any(tool.startswith(name + "_") for tool in WRITE_TOOL_NAMES):
                return True
            if any(name in tool for tool in WRITE_TOOL_NAMES):
                return True
        return False

    # ============================================================
    # 对话入口
    # ============================================================

    def select_definition(self, request: RuntimeRequest) -> AgentDefinition | None:
        """选定本轮使用的智能体。

        **优先级**：显式指定 > 路由判定 > 回退到唯一那个。
        显式指定是「用户在前端选了某个智能体」——
        那是用户的明确意图，不该被路由覆盖。

        **判定结果会写回 ``request.routing``** —— 前端要显示
        「这轮由谁接的、为什么」（方案 §7.2 的「路由提示」）。

        Args:
            request: 装配请求。

        Returns:
            定义；没有任何可用智能体时返回 ``None``。
        """
        if request.agent:
            definition = self.resolve_definition(request.agent)
            if definition is not None:
                request.routing = {
                    "agent": definition.name,
                    "reason": "你指定的智能体",
                    "source": "explicit",
                }
                return definition
            logger.warning("指定的智能体 %s 不存在，改用路由判定", request.agent)

        decision = self.route(request.message)
        definition = self.resolve_definition(decision.agent)
        if definition is not None:
            logger.info("路由判定：%s（%s）", decision.agent, decision.reason)
            request.routing = {
                "agent": definition.name,
                "reason": decision.reason,
                "source": decision.source,
            }
            return definition

        # 只有一个智能体时直接用它（省掉一次路由）
        all_definitions = self.agents.all()
        if len(all_definitions) == 1:
            request.routing = {
                "agent": all_definitions[0].name,
                "reason": "只有一个可用智能体",
                "source": "fallback",
            }
            return all_definitions[0]
        return None

    def route(self, message: str) -> Any:
        """路由到智能体。

        Args:
            message: 用户输入。

        Returns:
            路由判定。
        """
        from app.routing.router import build_default_router

        if self._router is None:
            self._router = build_default_router()
            try:
                from app.routing.router import build_llm_classifier

                classifier = build_llm_classifier(self.model(), self.agents.names())
                if classifier is not None:
                    self._router.set_classifier(classifier)
            except Exception:  # noqa: BLE001 - 分类器不可用时只用规则层
                logger.info("路由分类器不可用，仅用规则层")

        return self._router.route(message)

    async def prepare(
        self,
        payload: Any,
        *,
        cookies: dict[str, str] | None = None,
    ) -> PreparedRun | None:
        """装配一次对话的运行实例。

        Args:
            payload: 对话请求（``app.api.schemas.ChatRequest``）。
            cookies: 调用者 Cookie。

        Returns:
            准备好的运行实例；没有可用智能体时返回 ``None``。
        """
        request = RuntimeRequest(
            account=getattr(payload, "account", "guest"),
            conversation_id=getattr(payload, "conversation_id", ""),
            message=getattr(payload, "message", ""),
            cookies=dict(cookies or {}),
            space=getattr(payload, "space", None),
            agent=getattr(payload, "agent", None),
            write_mode=getattr(payload, "write_mode", None),
        )
        definition = self.select_definition(request)
        if definition is None:
            return None
        runtime = self.assemble(definition, request, write_mode=request.write_mode)
        return PreparedRun(
            runtime=runtime,
            request=request,
            thread_id=build_thread_id(request.account, request.conversation_id),
        )


@dataclass
class PreparedRun:
    """一次准备好的对话运行。

    Attributes:
        runtime: 装配好的运行实例。
        request: 装配请求。
        thread_id: 图线程标识。
    """

    runtime: AgentRuntime
    request: RuntimeRequest
    thread_id: str

    async def stream(self, thread_id: str, message: str) -> AsyncIterator[Any]:
        """产出图的事件流。

        Args:
            thread_id: 线程标识。
            message: 用户输入。

        Yields:
            流事件。
        """
        config = {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": 50,
        }
        async for chunk in self.runtime.agent.astream(
            {"messages": [{"role": "user", "content": message}]},
            config=config,
            stream_mode=["messages", "updates", "custom"],
        ):
            yield chunk

        # 一轮结束：整合记忆
        try:
            keeper = self.runtime.middleware.keeper if self.runtime.middleware else None
            if keeper is not None:
                keeper.consolidate([], thread_id=thread_id)
        except Exception:  # noqa: BLE001 - 记忆整合失败不影响本轮结果
            logger.warning("记忆整合失败", exc_info=True)


__all__ = ["AgentRuntimeService", "RuntimeRequest"]
