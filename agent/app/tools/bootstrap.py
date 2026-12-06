"""工具装配：把内置工具登记进运行时注册表。

**为什么装配是「按请求」而不是「按进程」**：只读工具需要**透传调用者身份**
（规则 A4），写工具需要**绑定调用者账号**（审计用）。
这些都随请求变化，因此工具实例按请求创建。

**为什么仍要有一个进程级注册表**：注册表的价值在于「**元信息**集中管理」——
工具名、描述、副作用级别。这些是**静态的**，不随请求变化。
因此注册表在进程级维护（工具实现是全局的），而**绑定上下文的部分**
（Cookie、账号）通过**闭包**在按请求装配时注入。

**装配顺序即优先级**：注册顺序决定了同名工具的替换行为，
也决定了管理接口里列出的顺序 —— 因此按「只读 → 联网 → 写」排列，
写工具在后面，避免误覆盖只读工具。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from langchain_core.tools import BaseTool

from app.integrations.per_doc_client import PerDocClient
from app.retrieval.service import RetrievalService
from app.tools.base import SideEffect
from app.tools.per_doc_tools import (
    build_get_document_tool,
    build_list_spaces_tool,
    build_read_chunk_neighbors_tool,
    build_search_tool,
)
from app.tools.registry import ToolRegistry, registry
from app.tools.web_tools import WebSearchConfig, build_web_tools
from app.tools.write_tools import build_write_tools

logger = logging.getLogger(__name__)


def _default_registry() -> ToolRegistry:
    """返回进程级工具注册表单例。

    **为什么用 ``default_factory`` 而不是直接写 ``registry``**：
    Python 3.11 起 ``dataclass`` 会拒绝「可变默认值」——
    直接把模块级单例写进默认值会在导入期抛
    ``ValueError: mutable default ... for field registry``。
    ``default_factory`` 在**实例创建时**才求值，语义不变且跨版本可用。

    Returns:
        进程级工具注册表。
    """
    return registry


@dataclass
class ToolContext:
    """一次请求的工具上下文。

    **为什么要显式传上下文而不是从全局取**：agent 服务是多请求并发的，
    全局变量会被另一个请求覆盖 —— 「A 用户的问题被 B 用户的 Cookie 处理」
    是权限事故。

    Attributes:
        account: 调用者账号。
        cookies: 调用者的 Cookie（透传给 per_doc）。
        space: 限定的文档库标识；为空表示不限制。
        registry: 工具注册表（进程级）。
        retrieval: 检索服务。
        web_search: 联网搜索配置。
        web_enabled: 本次请求是否允许联网。
        model_profile: 模型档案（``builtin`` 联网后端需要它的端点与 Key）。
    """

    account: str = "guest"
    cookies: dict[str, str] = field(default_factory=dict)
    space: str | None = None
    registry: ToolRegistry = field(default_factory=_default_registry)
    retrieval: RetrievalService | None = None
    web_search: WebSearchConfig = field(default_factory=WebSearchConfig)
    web_enabled: bool = False
    model_profile: Any = None


def build_context_tools(context: ToolContext) -> list[BaseTool]:
    """按上下文装配**只读**工具实例。

    **Cookie 传给每个工具**：Cookie 属于**这一次请求**的身份，
    不能绑在客户端实例上（那样会被下一个请求复用时串号）。

    Args:
        context: 工具上下文。

    Returns:
        工具实例列表。
    """
    client = PerDocClient()
    tools: list[BaseTool] = [
        build_search_tool(client, context.retrieval, context.cookies),
        build_read_chunk_neighbors_tool(client, context.retrieval, context.cookies),
        build_get_document_tool(client, context.cookies),
        build_list_spaces_tool(client, context.cookies),
    ]
    return tools


def build_web_tool_instances(context: ToolContext) -> list[BaseTool]:
    """按上下文装配联网工具实例。

    **为什么联网工具要单独一层**：它们有**外部副作用**
    （发出网络请求），与只读工具的副作用级别不同 ——
    注册表里要标成 ``EXTERNAL``，这样审批中间件不会把它们误判成需要审批，
    而管理页也能如实展示「这个工具会访问外网」。

    Args:
        context: 工具上下文。

    Returns:
        工具实例列表（``web_search`` 与 ``web_fetch``）。
    """
    return build_web_tools(context.web_search, context.model_profile)


def bootstrap_tools(context: ToolContext) -> list[BaseTool]:
    """装配并登记本次请求可用的**只读**工具。

    **注册表是进程级的，装配是请求级的**：注册表存「有哪些工具、
    它们的副作用是什么」；本次请求拿到的是「绑定了调用者身份的工具实例」。

    Args:
        context: 工具上下文。

    Returns:
        可交给模型使用的工具实例列表。
    """
    tools = build_context_tools(context)

    # 只读工具先注册：联网与写工具后注册，避免误覆盖同名只读工具
    for tool in tools:
        if not context.registry.exists(tool.name):
            context.registry.register(tool, side_effect=SideEffect.READ)

    if context.web_enabled:
        web_tools = build_web_tool_instances(context)
        for tool in web_tools:
            if not context.registry.exists(tool.name):
                context.registry.register(tool, side_effect=SideEffect.EXTERNAL)
        # **必须返回给模型** —— 只注册不返回的话，
        # 工具在注册表里但模型看不见（等于没挂）。
        tools.extend(web_tools)

    return tools


def build_write_tools_for(context: ToolContext) -> list[BaseTool]:
    """装配写工具（带账号绑定）。

    **写工具走另一个客户端**：内部通道要服务密钥，
    而只读工具靠 Cookie 透传身份。混用会让 per_doc 把 agent 当成特权来源。

    Args:
        context: 工具上下文。

    Returns:
        写工具实例列表。
    """
    client = PerDocClient(with_service_token=True)
    tools = build_write_tools(client, context.account)
    for tool in tools:
        if not context.registry.exists(tool.name):
            context.registry.register(tool, side_effect=SideEffect.WRITE)
    return tools


__all__ = [
    "ToolContext",
    "bootstrap_tools",
    "build_context_tools",
    "build_web_tool_instances",
    "build_write_tools_for",
]
