"""智能体模块：声明式定义、加载器、注册表与装配。

**新增一个智能体 = 加一个 YAML 文件**（规则 B5 / 需求 R2）。
不写任何 Python 代码。
"""

from __future__ import annotations

from app.agents.base import AgentDefinition, DefinitionIssue
from app.agents.bootstrap import AgentLoadError, BootstrapResult, bootstrap_agents
from app.agents.loader import AgentDefinitionLoader, LoadReport
from app.agents.registry import AgentRegistry, registry

__all__ = [
    "AgentDefinition",
    "AgentDefinitionLoader",
    "AgentLoadError",
    "AgentRegistry",
    "BootstrapResult",
    "DefinitionIssue",
    "LoadReport",
    "bootstrap_agents",
    "registry",
]
