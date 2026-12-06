"""记忆层的配置。

**配置源与其它层不同**：记忆组的配置（字符上限、保留天数、遗忘阈值）
来自 per_doc 数据库的 ``memory`` 分组（规则 A12 的精神：配置随文档库一起管理）。
但**打分参数**（各权重、半衰期）是算法内部常量 ——
它们不是「用户可配的业务参数」，而是「算法的一部分」。
把算法参数暴露成配置项，反而会让「调参」变成「破坏算法」。

因此本模块只声明**业务参数**，打分参数留在 ``scoring.py``。
"""

from __future__ import annotations

from dataclasses import dataclass

# 温层摘要的字符上限 —— 温层每轮都进上下文，必须小
DEFAULT_WARM_CHAR_LIMIT = 4000

# 冷层检索的默认返回条数
DEFAULT_RETRIEVAL_K = 5

# 记忆保留天数（默认 90 天）
DEFAULT_RETENTION_DAYS = 90

# 低于该重要度的记忆在遗忘扫描时被清理
DEFAULT_FORGET_THRESHOLD = 0.2

# 单轮抽取的候选记忆上限
DEFAULT_MAX_EXTRACTIONS = 5

# 情节记忆（一次会话一条）的保留天数 —— 比长期事实短
DEFAULT_EPISODE_RETENTION_DAYS = 30


@dataclass(frozen=True)
class MemoryConfig:
    """记忆层配置。

    Attributes:
        enabled: 是否启用记忆。关闭后读写全部跳过。
        warm_char_limit: 温层摘要进上下文的字符上限。
        retrieval_k: 冷层检索返回条数。
        retention_days: 记忆保留天数。
        forget_threshold: 遗忘阈值（低于此重要度的记忆会被清理）。
        max_extractions: 单轮抽取的候选记忆上限。
        episode_retention_days: 情节记忆保留天数。
    """

    enabled: bool = True
    warm_char_limit: int = DEFAULT_WARM_CHAR_LIMIT
    retrieval_k: int = DEFAULT_RETRIEVAL_K
    retention_days: int = DEFAULT_RETENTION_DAYS
    forget_threshold: float = DEFAULT_FORGET_THRESHOLD
    max_extractions: int = DEFAULT_MAX_EXTRACTIONS
    episode_retention_days: int = DEFAULT_EPISODE_RETENTION_DAYS

    @classmethod
    def from_group(cls, values: dict[str, object]) -> MemoryConfig:
        """从配置分组构造。

        **容错原则**：配置是外部输入，任何字段都可能被写成非法值。
        单个字段非法时退回默认值，而不是让整个记忆层起不来。

        Args:
            values: ``memory`` 分组的配置字典。

        Returns:
            配置实例。
        """
        return cls(
            enabled=_as_bool(values.get("enabled"), True),
            warm_char_limit=_as_int(values.get("warm_char_limit"), DEFAULT_WARM_CHAR_LIMIT),
            retrieval_k=_as_int(values.get("retrieval_k"), DEFAULT_RETRIEVAL_K),
            retention_days=_as_int(values.get("retention_days"), DEFAULT_RETENTION_DAYS),
            forget_threshold=_as_float(values.get("forget_threshold"), DEFAULT_FORGET_THRESHOLD),
            max_extractions=_as_int(values.get("max_extractions"), DEFAULT_MAX_EXTRACTIONS),
            episode_retention_days=_as_int(
                values.get("episode_retention_days"), DEFAULT_EPISODE_RETENTION_DAYS
            ),
        )


DEFAULT_MEMORY_CONFIG = MemoryConfig()


def _as_bool(value: object, default: bool) -> bool:
    """把配置值转成布尔。

    Args:
        value: 配置值。
        default: 默认值。

    Returns:
        布尔结果。
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes", "on"}:
            return True
        if lowered in {"false", "0", "no", "off"}:
            return False
    return default


def _as_int(value: object, default: int) -> int:
    """把配置值转成整数。

    Args:
        value: 配置值。
        default: 默认值。

    Returns:
        整数结果。
    """
    try:
        if isinstance(value, (int, float, str)):
            return int(value)
    except (TypeError, ValueError):
        pass
    return default


def _as_float(value: object, default: float) -> float:
    """把配置值转成浮点数。

    Args:
        value: 配置值。
        default: 默认值。

    Returns:
        浮点结果。
    """
    try:
        if isinstance(value, (int, float, str)):
            return float(value)
    except (TypeError, ValueError):
        pass
    return default


__all__ = [
    "DEFAULT_EPISODE_RETENTION_DAYS",
    "DEFAULT_FORGET_THRESHOLD",
    "DEFAULT_MAX_EXTRACTIONS",
    "DEFAULT_MEMORY_CONFIG",
    "DEFAULT_RETENTION_DAYS",
    "DEFAULT_RETRIEVAL_K",
    "DEFAULT_WARM_CHAR_LIMIT",
    "MemoryConfig",
]
