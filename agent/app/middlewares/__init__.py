"""中间件栈：八层装配。

**执行顺序**（借鉴 ERP-AGENT，按 per_doc 的实际需要精简）：

| # | 中间件 | 职责 |
|---|---|---|
| 1 | ``ContextInjectionMiddleware`` | 注入用户上下文（文档库范围、账号） |
| 2 | ``WarmMemoryMiddleware`` | 动态刷新温层记忆摘要 |
| 3 | ``ProgressiveSkillsMiddleware`` | 注入 Skills L1 目录 + 提供运行时工具 |
| 4 | ``CallLimitMiddleware`` | 工具 / 模型调用次数护栏 |
| 5 | ``ReviewMiddleware`` | 评审与返工 |
| 6 | ``CitationMiddleware`` | 引用溯源（捕获检索结果 → 绑定 ``[KB-x]``） |
| 7 | ``ToolSummarizationMiddleware`` | 工具输出摘要化 |
| 8 | ``SandboxHealthMiddleware`` | 沙箱熔断状态 |

**写审批中间件挂在工具调用链上**（``WriteApprovalMiddleware``）——
它不是「第 9 层」，而是**包在所有工具调用外面**的一层：
它必须在工具**真的执行之前**判断，否则写操作已经落库了。

**为什么这个顺序**：

- 1、2、3 在**模型调用前**注入内容 —— 越靠前的层越靠近「提示词」，
  它们的内容越该被模型优先看到；
- 4 在**工具调用前**拦截 —— 必须在工具真的执行前判断，否则超限已经晚了；
- 5 在**模型回答后**评审 —— 必须等回答出来才能评；
- 6 在**一轮结束时**绑定引用 —— 必须排在评审之后，
  因为评审可能触发**返工**，而引用要绑在**最终产出**上；
- 7 在**工具结果返回时**裁剪 —— 位置由框架决定（它是 tool call 的包装器）；
- 8 持有跨调用的状态 —— 不参与拦截，只提供查询。

**为什么「评审」排在「工具摘要化」之前**：两者不冲突
（一个管模型输出，一个管工具输出），但按「先内容后判定」排列更符合阅读顺序。

**导入说明**：``app.graph.harness_config`` 是**函数内导入**的 ——
``app.graph`` 的包初始化会导入 ``app.graph.builder``，而后者依赖本模块。
若在模块顶层导入就会形成循环依赖。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from langchain.agents.middleware import AgentMiddleware

from app.approvals.repository import ApprovalStore
from app.graph.state import HarnessState
from app.memory.keeper import MemoryKeeper
from app.middlewares.call_limits import CallBudget, CallLimitMiddleware
from app.middlewares.citation_trace import CitationMiddleware
from app.middlewares.context_injection import ContextInjectionMiddleware, UserContext
from app.middlewares.observability import ObservabilityMiddleware
from app.middlewares.progressive_skills import ProgressiveSkillsMiddleware
from app.middlewares.review_gate import ReviewMiddleware
from app.middlewares.sandbox_health import SandboxHealthMiddleware
from app.middlewares.tool_summarization import ToolSummarizationMiddleware
from app.middlewares.warm_memory import WarmMemoryMiddleware
from app.middlewares.write_approval import WriteApprovalMiddleware
from app.skills.catalog import SkillCatalog

logger = logging.getLogger(__name__)


@dataclass
class MiddlewareStack:
    """中间件栈：按顺序装配八层 + 写审批。

    Attributes:
        context: 用户上下文。
        keeper: 记忆管家（可为 ``None`` —— 记忆关闭时）。
        catalog: 技能目录（可为 ``None`` —— 无 skill 时）。
        rubric: 评审标准。
        require_citation: 是否强制引用。
        harness_config: Harness 配置。
        tools_registry: 工具注册表（查副作用级别；写审批需要）。
        approvals: 审批仓储（写审批需要）。
        write_mode: 当前写模式（``auto`` / ``manual`` / ``mixed``）。
        auto_write_tools: ``mixed`` 模式下自动放行的写工具名。
        account: 发起者账号（审批单按账号隔离）。
        conversation_id: 会话标识。
        approval_ttl: 审批超时（秒）。
        agent_name: 本轮选定的智能体名（用于透出路由判定）。
        routing_reason: 路由判定理由（用于透出路由判定）。
        _items: 已装配的中间件。
    """

    context: UserContext = field(default_factory=UserContext)
    keeper: MemoryKeeper | None = None
    catalog: SkillCatalog | None = None
    rubric: str = ""
    require_citation: bool = False
    enable_citations: bool = False
    harness_config: dict[str, Any] = field(default_factory=dict)
    tools_registry: Any = None
    approvals: ApprovalStore | None = None
    write_mode: str = ""
    auto_write_tools: list[str] = field(default_factory=list)
    account: str = "guest"
    conversation_id: str = ""
    approval_ttl: int = 3600
    agent_name: str = ""
    routing_reason: str = ""
    _items: list[AgentMiddleware[HarnessState]] = field(default_factory=list, init=False)

    def build(self) -> list[AgentMiddleware[HarnessState]]:
        """装配全部中间件。

        Returns:
            中间件列表（按执行顺序）。
        """
        from app.graph.harness_config import guard_values

        guards = guard_values(self.harness_config)
        review_config = self.harness_config.get("review", {})
        if not isinstance(review_config, dict):
            review_config = {}

        items: list[AgentMiddleware[HarnessState]] = []

        # 引用追踪器由**引用中间件**创建，但**评审中间件也要用**它
        # （判断引用编号是否指向了真实存在的检索结果）。
        # 两边共用同一个实例，才能保证「评审看到的候选数」
        # 与「引用绑定用的候选集」是同一份数据。
        citation_middleware: CitationMiddleware | None = None
        if self.enable_citations:
            citation_middleware = CitationMiddleware(enabled=True)

        items.append(ContextInjectionMiddleware(self.context))

        # 可观测性：路由判定透出 + token 用量采集。
        # 放在最前面 —— 它是**旁路观察**，不该影响任何中间件的行为。
        items.append(
            ObservabilityMiddleware(
                agent_name=self.agent_name,
                routing_reason=self.routing_reason,
            )
        )

        if self.keeper is not None:
            items.append(WarmMemoryMiddleware(self.keeper))

        if self.catalog is not None:
            items.append(ProgressiveSkillsMiddleware(self.catalog))

        items.append(
            CallLimitMiddleware(
                budget=CallBudget(
                    max_tool_calls=guards.get("max_tool_calls", 8),
                    max_model_calls=guards.get("max_model_calls", 12),
                )
            )
        )

        items.append(
            ReviewMiddleware(
                self.rubric,
                min_length=int(review_config.get("min_length", 50)),
                max_iterations=int(review_config.get("max_iterations", 1)),
                require_citation=self.require_citation,
                tracker=citation_middleware.tracker if citation_middleware else None,
            )
        )

        # 引用溯源：必须排在评审**之后**。
        # 评审可能在 after_model 里要求返工，而引用要在**最终产出**上绑定
        # （CitationMiddleware 放在 after_agent 里做这件事）。
        if citation_middleware is not None:
            items.append(citation_middleware)

        items.append(ToolSummarizationMiddleware())
        items.append(SandboxHealthMiddleware())

        # 写审批：包在**所有工具调用**外面。
        # 位置不影响执行（它是 tool call 的包装器），
        # 但它必须在场 —— 否则写操作会直接落库，绕过人工确认（规则 A10）。
        write_middleware = self._build_write_approval()
        if write_middleware is not None:
            items.append(write_middleware)

        self._items = items
        return items

    def _build_write_approval(self) -> WriteApprovalMiddleware | None:
        """构造写审批中间件。

        **什么时候不挂**：没有写模式声明、或者没有审批仓储时。
        缺了审批仓储就挂 = 挂了个拦截器却存不下审批单，
        用户会看到「说要审批但没有卡片」—— 比不挂更糟。

        **为什么 ``auto`` 模式也要挂**：``auto`` 模式下中间件会**直接放行**，
        但模式判定只有一处实现（中间件），不在工具里另开一套。

        Returns:
            中间件实例；不该挂时返回 ``None``。
        """
        if not self.write_mode:
            return None
        if self.approvals is None:
            logger.warning("未提供审批仓储，写审批中间件未挂载")
            return None

        return WriteApprovalMiddleware(
            approvals=self.approvals,
            tools_registry=self.tools_registry,
            write_mode=self.write_mode,
            auto_tools=list(self.auto_write_tools),
            ttl=self.approval_ttl,
            account=self.account,
            conversation_id=self.conversation_id,
        )

    @property
    def items(self) -> list[AgentMiddleware[HarnessState]]:
        """已装配的中间件。"""
        return self._items


__all__ = ["MiddlewareStack"]
