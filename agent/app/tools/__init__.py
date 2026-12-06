"""工具层：契约、注册表、per_doc 只读工具、联网工具、写工具、装配。

**分工**：

| 模块 | 职责 |
|---|---|
| ``base`` | 副作用标记与描述符 |
| ``registry`` | 运行时注册表（唯一登记入口） |
| ``per_doc_tools`` | 只读工具（检索 / 取正文 / 列库） |
| ``web_tools`` | 联网工具（``web_search`` / ``web_fetch``） |
| ``write_tools`` | 写工具（新建 / 更新 / 追加 / 改名 / 移动 / 删除） |
| ``bootstrap`` | 按请求装配（绑定调用者身份） |
"""

from __future__ import annotations

from app.tools.base import SideEffect, ToolDescriptor, ToolSpec
from app.tools.bootstrap import (
    ToolContext,
    bootstrap_tools,
    build_context_tools,
    build_web_tool_instances,
    build_write_tools_for,
)
from app.tools.registry import ToolEntry, ToolRegistry, registry
from app.tools.web_tools import WebSearchBackend, WebSearchConfig, build_web_tools
from app.tools.write_tools import WRITE_TOOL_NAMES, build_write_tools

__all__ = [
    "SideEffect",
    "ToolContext",
    "ToolDescriptor",
    "ToolEntry",
    "ToolRegistry",
    "ToolSpec",
    "WRITE_TOOL_NAMES",
    "WebSearchBackend",
    "WebSearchConfig",
    "bootstrap_tools",
    "build_context_tools",
    "build_web_tool_instances",
    "build_web_tools",
    "build_write_tools",
    "build_write_tools_for",
    "registry",
]
