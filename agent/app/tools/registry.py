"""工具运行时注册表（唯一注册入口）。

**与工具注册表同构的工程习惯**：登记与查询集中在一处，不散落在各处。

**注册表管三件事**：

1. **工具清单**：全部工具名与描述 —— 给模型看
2. **副作用映射**：哪些工具会写数据 —— 给审批与前端看
3. **命名空间隔离**：不同智能体可只挂一部分工具

**为什么工具描述是「说明书」而不是「一句话」**：模型会用错工具，
而「用错」的表现往往不是报错，而是**调用了一个语义相近但用途不同的工具**
（比如用户要「读文档全文」，模型调了「读切片」）。
因此描述里要写清楚「什么时候用我」与「什么时候别用我」。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from langchain_core.tools import BaseTool

from app.tools.base import SideEffect, ToolDescriptor

logger = logging.getLogger(__name__)


@dataclass
class ToolEntry:
    """一个已注册的工具。

    Attributes:
        tool: LangChain 工具实例。
        descriptor: 元信息（描述与副作用）。
    """

    tool: BaseTool
    descriptor: ToolDescriptor

    @property
    def name(self) -> str:
        """工具名。"""
        return self.descriptor.name

    @property
    def side_effect(self) -> SideEffect:
        """副作用级别。"""
        return self.descriptor.side_effect


@dataclass
class ToolRegistry:
    """工具运行时注册表。

    Attributes:
        _entries: 工具名 → 条目。
    """

    _entries: dict[str, ToolEntry] = field(default_factory=dict)

    # ---------- 登记 ----------

    def register(
        self,
        tool: BaseTool,
        *,
        side_effect: SideEffect = SideEffect.READ,
        description: str | None = None,
    ) -> ToolDescriptor:
        """登记一个工具。

        Args:
            tool: LangChain 工具实例。
            side_effect: 副作用级别。
            description: 覆盖工具自带的描述；为空时用工具自身的。

        Returns:
            登记后的描述符。

        Raises:
            ValueError: 工具名已被占用。
        """
        name = tool.name
        if name in self._entries:
            raise ValueError(f"工具 {name!r} 已注册")
        text = description if description is not None else (tool.description or "")
        descriptor = ToolDescriptor(name=name, description=text, side_effect=side_effect)
        self._entries[name] = ToolEntry(tool=tool, descriptor=descriptor)
        return descriptor

    def register_many(
        self,
        tools: list[BaseTool],
        *,
        side_effect: SideEffect = SideEffect.READ,
    ) -> list[ToolDescriptor]:
        """批量登记工具。

        Args:
            tools: 工具列表。
            side_effect: 副作用级别。

        Returns:
            描述符列表。
        """
        return [self.register(tool, side_effect=side_effect) for tool in tools]

    def unregister(self, name: str) -> bool:
        """注销一个工具。

        Args:
            name: 工具名。

        Returns:
            是否确实移除了该工具。
        """
        return self._entries.pop(name, None) is not None

    def clear(self) -> None:
        """清空全部登记内容。"""
        self._entries.clear()

    # ---------- 查询 ----------

    def names(self) -> list[str]:
        """全部工具名（已排序）。"""
        return sorted(self._entries)

    def exists(self, name: str) -> bool:
        """工具是否存在。

        Args:
            name: 工具名。

        Returns:
            是否存在。
        """
        return name in self._entries

    def get(self, name: str) -> BaseTool | None:
        """按名取工具实例。

        Args:
            name: 工具名。

        Returns:
            工具实例；不存在时返回 ``None``。
        """
        entry = self._entries.get(name)
        return entry.tool if entry is not None else None

    def descriptor(self, name: str) -> ToolDescriptor | None:
        """按名取描述符。

        Args:
            name: 工具名。

        Returns:
            描述符；不存在时返回 ``None``。
        """
        entry = self._entries.get(name)
        return entry.descriptor if entry is not None else None

    def descriptors(self) -> list[ToolDescriptor]:
        """全部描述符（已排序）。

        Returns:
            描述符列表。
        """
        return [self._entries[name].descriptor for name in sorted(self._entries)]

    def side_effect(self, name: str) -> SideEffect:
        """取某工具的副作用级别。

        Args:
            name: 工具名。

        Returns:
            副作用级别；工具不存在时返回 ``READ``（最保守的可读级别）。
        """
        entry = self._entries.get(name)
        return entry.side_effect if entry is not None else SideEffect.READ

    def write_tool_names(self) -> list[str]:
        """全部写工具名（已排序）。

        Returns:
            工具名列表。
        """
        return sorted(
            name for name, entry in self._entries.items() if entry.side_effect.needs_approval
        )

    def summary(self) -> list[dict[str, str]]:
        """工具摘要 —— 给管理接口 / 调试用。

        Returns:
            摘要字典列表。
        """
        return [descriptor.to_dict() for descriptor in self.descriptors()]

    # ---------- 装配 ----------

    def resolve(
        self,
        allowed: list[str] | None = None,
    ) -> list[BaseTool]:
        """按名字列表装配工具实例。

        Args:
            allowed: 允许的工具名；为空表示全部。

        Returns:
            工具实例列表（按名字排序，保证装配顺序稳定）。
        """
        if allowed is None:
            return [self._entries[name].tool for name in sorted(self._entries)]
        wanted = set(allowed)
        return [self._entries[name].tool for name in sorted(self._entries) if name in wanted]

    def resolve_by_pattern(self, patterns: list[str]) -> list[BaseTool]:
        """按模式装配工具。

        **匹配规则**（借鉴 ERP-AGENT，但收紧了边界）：

        1. 精确匹配优先；
        2. 分组前缀匹配（``order`` → ``order_create``）；
        3. 子串匹配兜底。

        第 2 步用下划线作边界而不是裸前缀 ——
        否则 ``order`` 会命中 ``reorder_item`` 这类意外包含该片段的工具，
        让智能体拿到不该有的写权限。

        Args:
            patterns: 模式列表。

        Returns:
            工具实例列表。
        """
        matched: list[BaseTool] = []
        for pattern in patterns:
            name = str(pattern or "").strip()
            if not name:
                continue
            hits = [entry.tool for entry in self._entries.values() if entry.name == name]
            if not hits:
                hits = [
                    entry.tool
                    for entry in self._entries.values()
                    if entry.name.startswith(name + "_")
                ]
            if not hits:
                hits = [
                    entry.tool
                    for entry in self._entries.values()
                    if name in entry.name
                ]
            for tool in hits:
                if tool not in matched:
                    matched.append(tool)
        return matched


# 进程级唯一注册表
registry = ToolRegistry()


__all__ = ["ToolEntry", "ToolRegistry", "registry"]
