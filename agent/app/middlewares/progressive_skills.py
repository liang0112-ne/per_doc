"""渐进式 Skills 中间件：注入 L1 目录，暴露三个运行时工具。

**它做两件事**：

1. **注入 L1 目录**（``name`` + ``description``）到系统提示词 ——
   常驻，但每个 skill 只占一行。
2. **提供三个运行时工具**（``list_skills`` / ``read_skill`` / ``read_skill_resource``）——
   让模型**按需**拉取正文与资源。

**为什么工具由中间件提供而不是全局注册**：工具需要绑定「当前可用的技能集」。
每个请求的技能集可能不同（不同智能体、不同用户的私有 skill），
因此工具在**装配时**创建并注入，而不是进程级注册。

**工具注入到哪**：LangChain v1 的中间件通过 ``tools`` 属性向 agent 贡献工具。
"""

from __future__ import annotations

import logging
from typing import Any

from langchain.agents.middleware import AgentMiddleware, Runtime
from langchain_core.messages import SystemMessage

from app.graph.state import HarnessState
from app.skills.catalog import SkillCatalog

logger = logging.getLogger(__name__)

# 系统提示词里的目录占位符
SLOT = "<!-- LIVE_SKILL_CATALOG -->"


class ProgressiveSkillsMiddleware(AgentMiddleware[HarnessState]):
    """渐进式 Skills 中间件。

    **为什么要泛型化**：``AgentMiddleware`` 的钩子签名是
    ``before_agent(self, state: StateT, ...)``。不写成
    ``AgentMiddleware[HarnessState]`` 的话，mypy 会发现参数类型
    与基类的 ``AgentState[Any]`` 不兼容（违反里氏替换原则）。

    Attributes:
        catalog: 技能目录。
    """

    state_schema = HarnessState

    def __init__(self, catalog: SkillCatalog) -> None:
        """初始化中间件。

        Args:
            catalog: 技能目录。
        """
        self.catalog = catalog
        self.tools = catalog.tools()

    @property
    def name(self) -> str:
        """中间件名。"""
        return "ProgressiveSkillsMiddleware"

    def before_agent(self, state: HarnessState, runtime: Runtime) -> dict[str, Any] | None:
        """把目录写入状态，供提示词组装使用。

        Args:
            state: 当前状态。
            runtime: 运行时。

        Returns:
            状态更新；无 skill 时返回 ``None``。
        """
        index = self.catalog.index()
        if not index:
            return None
        return {"skills_block": index}

    def refresh(self, request: Any) -> Any:
        """把目录塞进系统提示词的占位符。

        **为什么用占位符而不是直接追加**：系统提示词是**智能体 YAML 声明的**，
        里面可能已经预留了 ``<!-- LIVE_SKILL_CATALOG -->`` 占位符。
        用占位符能让 YAML 决定目录插在提示词的哪个位置 ——
        「先讲规则，再讲有哪些技能可用」比反过来更有效。

        Args:
            request: 模型请求。

        Returns:
            覆盖后的请求。
        """
        text = self.catalog.index()
        blocks = list(request.system_message.content_blocks) if request.system_message else []
        found = False
        for index, block in enumerate(blocks):
            if block.get("type") == "text" and SLOT in block.get("text", ""):
                blocks[index] = {**block, "text": block["text"].replace(SLOT, text)}
                found = True
        if not found:
            blocks.append({"type": "text", "text": text})
        return request.override(system_message=SystemMessage(content=blocks))

    def wrap_model_call(self, request: Any, handler: Any) -> Any:
        """在每次模型调用前刷新目录（同步）。

        Args:
            request: 模型请求。
            handler: 下游处理函数。

        Returns:
            模型响应。
        """
        return handler(self.refresh(request))

    async def awrap_model_call(self, request: Any, handler: Any) -> Any:
        """在每次模型调用前刷新目录（异步）。

        **为什么必须有这个方法**：LangChain 的中间件基类里，
        ``awrap_model_call`` 默认抛 ``NotImplementedError``。
        本服务跑的是 **async**（``agent.astream``）——
        只实现同步版的话，**每一次模型调用都会崩**。

        Args:
            request: 模型请求。
            handler: 下游处理函数（异步）。

        Returns:
            模型响应。
        """
        return await handler(self.refresh(request))


__all__ = ["SLOT", "ProgressiveSkillsMiddleware"]
