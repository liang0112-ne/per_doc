"""智能体运行时注册表（唯一注册入口）。

**与工具注册表同构**：登记与查询集中在一处，不散落在各处。

**注册表管两件事**：

1. **定义清单**：全部智能体的 YAML 定义 —— 给路由层用
2. **装配缓存**：按智能体名缓存已装配好的运行实例

**为什么要缓存装配实例**：装配一次要建工具、建模型客户端、建图 ——
这些都有成本（模型客户端建连接、工具建闭包）。
同一智能体在多次对话间复用实例能省掉这些开销。
但**带上下文的部分（Cookie、账号）不进缓存** ——
那是每次请求重新装配的（见 ``bootstrap.py``）。

**缓存失效**：配置版本变化时清空 —— 因为工具白名单可能随配置变了。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from app.agents.base import AgentDefinition

logger = logging.getLogger(__name__)


@dataclass
class AgentRegistry:
    """智能体运行时注册表。

    Attributes:
        _definitions: 名称 → 定义。
        _instances: 名称 → 已装配的运行实例。
        _config_version: 装配时用的配置版本号。
    """

    _definitions: dict[str, AgentDefinition] = field(default_factory=dict)
    _instances: dict[str, Any] = field(default_factory=dict)
    _config_version: str = ""

    # ---------- 登记 ----------

    def load(self, definitions: list[AgentDefinition]) -> None:
        """登记全部定义。

        **同名覆盖**：后加载的覆盖先加载的。
        这在「目录里有多个文件声明同名智能体」时是明确的错误信号 ——
        加载器会把这种冲突报成 issue。

        Args:
            definitions: 定义列表。
        """
        self._definitions.clear()
        self._instances.clear()
        for definition in definitions:
            self._definitions[definition.name] = definition
        logger.info("已登记 %d 个智能体", len(self._definitions))

    def register(self, definition: AgentDefinition) -> None:
        """登记单个定义（不经磁盘扫描）。

        Args:
            definition: 定义。
        """
        self._definitions[definition.name] = definition
        self._instances.pop(definition.name, None)

    def unregister(self, name: str) -> bool:
        """注销一个智能体。

        Args:
            name: 智能体名。

        Returns:
            是否确实移除了该智能体。
        """
        self._instances.pop(name, None)
        return self._definitions.pop(name, None) is not None

    def clear(self) -> None:
        """清空全部登记内容。"""
        self._definitions.clear()
        self._instances.clear()
        self._config_version = ""

    # ---------- 查询 ----------

    def names(self) -> list[str]:
        """全部智能体名（已排序）。"""
        return sorted(self._definitions)

    def exists(self, name: str) -> bool:
        """智能体是否存在。

        Args:
            name: 智能体名。

        Returns:
            是否存在。
        """
        return name in self._definitions

    def get(self, name: str) -> AgentDefinition | None:
        """按名取定义。

        Args:
            name: 智能体名。

        Returns:
            定义；不存在时返回 ``None``。
        """
        return self._definitions.get(name)

    def all(self) -> list[AgentDefinition]:
        """全部定义（已排序）。

        Returns:
            定义列表。
        """
        return [self._definitions[name] for name in sorted(self._definitions)]

    def summaries(self) -> list[dict[str, Any]]:
        """全部定义的摘要 —— 给 ``/agent/agents`` 接口用。

        Returns:
            摘要字典列表。
        """
        return [definition.to_summary() for definition in self.all()]

    # ---------- 装配缓存 ----------

    @property
    def config_version(self) -> str:
        """当前装配所用的配置版本号。"""
        return self._config_version

    def set_config_version(self, version: str) -> None:
        """设置配置版本号；版本变化时清空装配缓存。

        Args:
            version: 版本号。
        """
        if version != self._config_version:
            self._config_version = version
            self._instances.clear()

    def cache_instance(self, name: str, instance: Any) -> None:
        """缓存已装配的运行实例。

        Args:
            name: 智能体名。
            instance: 运行实例。
        """
        self._instances[name] = instance

    def get_instance(self, name: str) -> Any | None:
        """取已装配的运行实例。

        Args:
            name: 智能体名。

        Returns:
            实例；未装配时返回 ``None``。
        """
        return self._instances.get(name)


# 进程级唯一注册表
registry = AgentRegistry()

__all__ = ["AgentRegistry", "registry"]
