"""三层记忆：命名空间、条目、配置、抽取、打分与读写门面。

**三层结构**：

| 层 | 内容 | 存储 | 进上下文的时机 |
|---|---|---|---|
| HOT | 当前会话状态 | LangGraph checkpointer | 每轮都在 |
| WARM | 偏好画像、近期摘要 | store（温层命名空间） | 每轮动态刷新注入 |
| COLD | 长期事实、过往结论 | store（冷层命名空间） | 按需检索（``read_memory`` 工具触发） |

**唯一写入口**：``MemoryKeeper``。所有写入都经它，
避免「读改写合并」「冲突消解」「遗忘」这些规则散落成多份实现。
"""

from __future__ import annotations

from app.memory import namespaces
from app.memory.config import DEFAULT_MEMORY_CONFIG, MemoryConfig
from app.memory.keeper import MemoryKeeper, new_id
from app.memory.types import (
    COLD,
    EPISODIC,
    PROCEDURAL,
    SEMANTIC,
    WARM,
    MemoryItem,
)

__all__ = [
    "COLD",
    "DEFAULT_MEMORY_CONFIG",
    "EPISODIC",
    "PROCEDURAL",
    "SEMANTIC",
    "WARM",
    "MemoryConfig",
    "MemoryItem",
    "MemoryKeeper",
    "namespaces",
    "new_id",
]
