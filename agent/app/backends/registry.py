"""可插拔后端的注册表（唯一注册入口）。

**规则 B2：业务代码不得出现后端分支判断**（禁止 ``if backend == "mongo"``）。
本模块是这条规则的落点 —— 业务代码只问注册表「给我 sqlite 的实现」，
不关心后端是谁、怎么实现。

**三个底座各用一个注册表**：Store / Sandbox / Observability。
它们形态相同但**类型不同**（Python 无法在运行时约束泛型参数），
所以分成三个模块而不是做成一个泛型注册表 —— 换来的是 mypy 能真正检查到类型。

**注册时机**：模块导入时注册默认实现（``sqlite`` / ``subprocess`` / ``local``）。
新增后端时在对应模块里追加一行注册即可，**主流程零改动**。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Generic, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")


class BackendRegistry(Generic[T]):  # noqa: UP046 - 运行环境为 Python 3.10，PEP 695 语法需 3.12+
    """后端注册表。

    Attributes:
        name: 注册表名（用于日志与错误提示）。
        _factories: 后端名 → 工厂函数。
        _default: 默认后端名。
    """

    def __init__(self, name: str, default: str) -> None:
        """初始化注册表。

        Args:
            name: 注册表名。
            default: 默认后端名。
        """
        self._name = name
        self._default = default
        self._factories: dict[str, Callable[[], T]] = {}

    @property
    def name(self) -> str:
        """注册表名。"""
        return self._name

    @property
    def default_name(self) -> str:
        """默认后端名。"""
        return self._default

    def register(self, name: str, factory: Callable[[], T]) -> None:
        """注册一个后端。

        Args:
            name: 后端名。
            factory: 工厂函数（无参，返回后端实例）。

        Raises:
            ValueError: 后端名已被占用。
        """
        if name in self._factories:
            raise ValueError(f"{self._name} 后端 {name!r} 已注册")
        self._factories[name] = factory

    def names(self) -> list[str]:
        """全部已注册的后端名（已排序）。"""
        return sorted(self._factories)

    def has(self, name: str) -> bool:
        """某个后端是否已注册。

        Args:
            name: 后端名。

        Returns:
            是否已注册。
        """
        return name in self._factories

    def create(self, name: str | None = None) -> T:
        """按名创建后端实例。

        Args:
            name: 后端名；为空时用默认后端。

        Returns:
            后端实例。

        Raises:
            ValueError: 后端未注册。
        """
        target = name or self._default
        factory = self._factories.get(target)
        if factory is None:
            raise ValueError(
                f"{self._name} 后端 {target!r} 未注册（可用：{', '.join(self.names())}）"
            )
        return factory()


__all__ = ["BackendRegistry"]
