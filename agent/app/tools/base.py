"""工具契约与副作用标记。

**为什么需要「副作用」标记**：写操作必须能被人看出它会改数据。
模型看到的工具描述是给模型读的，人看到的是前端审批卡片 ——
两边都需要知道「这个工具会不会改东西」。

**为什么枚举而不是布尔** ``is_write``：将来可能出现「读但有副作用」
（如「打开一个草稿」）或「写但可逆」（如「加标签」），
枚举能表达这些中间态，而布尔只能二选一。
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Protocol, runtime_checkable


class SideEffect(StrEnum):
    """工具的副作用级别。

    **为什么用 ``StrEnum`` 而不是 ``(str, Enum)``**：Python 3.11 起
    ``StrEnum`` 的成员**本身就是字符串**（``str(SideEffect.READ) == "read"``），
    不需要额外的 ``__str__`` 覆写 —— 少一层覆写就少一处行为漂移的风险。

    Attributes:
        READ: 只读 —— 不改任何数据。
        WRITE: 写 —— 会改数据，需走审批（规则 A10）。
        EXTERNAL: 外部副作用 —— 会发出网络请求（如联网搜索）。
    """

    READ = "read"
    WRITE = "write"
    EXTERNAL = "external"

    @property
    def needs_approval(self) -> bool:
        """是否需要人工审批。

        只有 ``WRITE`` 需要 —— 读操作与联网搜索不需要人确认
        （联网搜索虽访问外网，但不改动任何本地数据）。
        """
        return self is SideEffect.WRITE


@runtime_checkable
class ToolSpec(Protocol):
    """工具的元信息契约。

    实现方需提供名称、描述与副作用级别 —— 这三样是模型与审批卡片的共同依赖。
    """

    @property
    def name(self) -> str:
        """工具名（模型调用时用的标识）。"""
        ...

    @property
    def description(self) -> str:
        """工具描述 —— **就是给模型看的说明书**。"""
        ...

    @property
    def side_effect(self) -> SideEffect:
        """副作用级别。"""
        ...


class ToolDescriptor:
    """工具描述符：把「工具名 + 描述 + 副作用」打包在一起。

    **为什么单独一个类**：注册表要能列出「哪些工具会写数据」，
    而 LangChain 的 ``BaseTool`` 上没有这个信息。描述符在**注册时**
    附加这份元信息，与工具实现分离 —— 实现怎么改都不影响元信息。

    Attributes:
        name: 工具名。
        description: 工具描述。
        side_effect: 副作用级别。
    """

    def __init__(self, name: str, description: str, side_effect: SideEffect) -> None:
        """初始化描述符。

        Args:
            name: 工具名。
            description: 工具描述。
            side_effect: 副作用级别。
        """
        self.name = name
        self.description = description
        self.side_effect = side_effect

    def to_dict(self) -> dict[str, Any]:
        """转成字典。

        Returns:
            字典。
        """
        return {
            "name": self.name,
            "description": self.description,
            "side_effect": self.side_effect.value,
        }

    def __repr__(self) -> str:
        """可读表示。"""
        return f"ToolDescriptor(name={self.name!r}, side_effect={self.side_effect.value!r})"


__all__ = ["SideEffect", "ToolDescriptor", "ToolSpec"]
