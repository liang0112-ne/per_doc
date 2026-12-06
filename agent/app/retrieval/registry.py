"""切片策略注册表。

**唯一注册入口**：所有切片器在这里登记，业务代码只通过
:func:`get_chunker` 按名字取实例，不直接 import 具体实现。

**三种自定义方式**（方案 §4.5.3）：

| 方式 | 怎么做 | 适合谁 |
|---|---|---|
| 配置固定长度 / 分隔符 | 管理页改 ``chunk_strategy`` 等参数 | 零代码 |
| 自定义 Chunker 类 | 在本文件注册 | 能力最强 |
| 外部脚本 | 配 ``chunk_strategy: script`` + ``chunk_script_path`` | 不想动 agent 代码的人 |

**未注册的策略名会降级到默认策略**（``structure``），而不是抛错 ——
配置写错不该让整个索引功能瘫掉。
"""

from __future__ import annotations

import inspect
import logging

from app.retrieval.chunker import Chunker
from app.retrieval.chunkers import (
    FixedLengthChunker,
    HeadingChunker,
    SeparatorChunker,
    StructureAwareChunker,
)

logger = logging.getLogger(__name__)

# 默认策略
DEFAULT_STRATEGY = "structure"

# 外部脚本策略的注册名
SCRIPT_STRATEGY = "script"

# 策略名 → 构造工厂
_FACTORIES: dict[str, type] = {
    StructureAwareChunker.name: StructureAwareChunker,
    FixedLengthChunker.name: FixedLengthChunker,
    SeparatorChunker.name: SeparatorChunker,
    HeadingChunker.name: HeadingChunker,
}


def register_chunker(name: str, chunker_cls: type) -> None:
    """注册一个切片器类。

    Args:
        name: 策略名（配置里 ``chunk_strategy`` 的取值）。
        chunker_cls: 切片器类，必须实现 ``Chunker`` 协议。
    """
    _FACTORIES[name] = chunker_cls


def available_strategies() -> list[str]:
    """列出所有已注册的策略名。

    Returns:
        策略名列表（不含外部脚本，它需要额外配置才能用）。
    """
    return sorted(_FACTORIES)


def get_chunker(config: dict[str, object] | None = None) -> Chunker:
    """按配置构造切片器。

    Args:
        config: ``retrieval`` 分组的配置字典。识别的键：

            - ``chunk_strategy``：策略名，默认 ``structure``；
            - ``chunk_size``：切片长度，默认 600；
            - ``chunk_overlap``：重叠长度，默认 100；
            - ``separators``：分隔符列表（``separator`` 策略用）。

    Returns:
        切片器实例；配置非法时返回默认策略的实例。
    """
    config = config or {}
    strategy = str(config.get("chunk_strategy") or DEFAULT_STRATEGY).strip().lower()
    chunk_size = _as_int(config.get("chunk_size"), 600)
    chunk_overlap = _as_int(config.get("chunk_overlap"), 100)

    if strategy == SCRIPT_STRATEGY:
        return _build_script_chunker(config, chunk_size, chunk_overlap)

    factory = _FACTORIES.get(strategy)
    if factory is None:
        logger.warning("未知的切片策略 %s，降级到 %s", strategy, DEFAULT_STRATEGY)
        factory = _FACTORIES[DEFAULT_STRATEGY]
        return _construct(factory, chunk_size, chunk_overlap, separators=None)

    return _construct(factory, chunk_size, chunk_overlap, separators=config.get("separators"))


def _construct(
    factory: type,
    chunk_size: int,
    chunk_overlap: int,
    *,
    separators: object,
) -> Chunker:
    """构造切片器实例，兼容不同的构造签名。

    **为什么要这么啰嗦**：自定义切片器（用户注册的类）可能没有参数，
    也可能只接受 ``chunk_size``。先看签名再传参，兼容所有常见签名。

    **为什么用签名检查而不是「先试全参、再试单参」**：
    试参数法会把**构造函数内部的 TypeError**误判成「签名不匹配」，
    从而用错误的参数重试、掩盖真实错误。签名检查没有这个歧义。

    Args:
        factory: 切片器类。
        chunk_size: 切片长度。
        chunk_overlap: 重叠长度。
        separators: 分隔符列表（仅 ``separator`` 策略用）。

    Returns:
        切片器实例。

    Raises:
        TypeError: 构造失败。
    """
    available: dict[str, object] = {
        "chunk_size": chunk_size,
        "chunk_overlap": chunk_overlap,
        "separators": list(separators) if isinstance(separators, list) else None,
        "min_level": 2,
    }
    try:
        signature = inspect.signature(factory)
    except (TypeError, ValueError):
        signature = None  # type: ignore[assignment]

    if signature is None:
        # 拿不到签名（某些 C 扩展类）：按最宽松的方式试
        try:
            return factory(chunk_size=chunk_size, chunk_overlap=chunk_overlap)  # type: ignore[call-arg]
        except TypeError as exc:
            raise TypeError(f"无法构造切片器 {factory.__name__}：{exc}") from exc

    params = signature.parameters
    accepts_var_kw = any(
        item.kind is inspect.Parameter.VAR_KEYWORD for item in params.values()
    )
    kwargs = {
        name: value
        for name, value in available.items()
        if name in params or accepts_var_kw
    }
    # 关键字参数顺序不影响调用，但保持可读
    kwargs = {name: kwargs[name] for name in available if name in kwargs}

    try:
        return factory(**kwargs)  # type: ignore[call-arg]
    except TypeError as exc:
        raise TypeError(f"无法构造切片器 {factory.__name__}：{exc}") from exc


def _build_script_chunker(
    config: dict[str, object],
    chunk_size: int,
    chunk_overlap: int,
) -> Chunker:
    """构造外部脚本切片器。

    Args:
        config: 检索配置字典。
        chunk_size: 切片长度。
        chunk_overlap: 重叠长度。

    Returns:
        脚本切片器实例；脚本不可用时返回默认策略实例。
    """
    from app.retrieval.script_chunker import ScriptChunker

    script_path = str(config.get("chunk_script_path") or "").strip()
    if not script_path:
        logger.warning("切片策略为 script 但未配置脚本路径，降级到 %s", DEFAULT_STRATEGY)
        return StructureAwareChunker(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    return ScriptChunker(script_path=script_path, timeout=_as_int(config.get("chunk_script_timeout"), 30))


def _as_int(value: object, default: int) -> int:
    """把配置值转成整数，非法时用默认值。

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


__all__ = [
    "DEFAULT_STRATEGY",
    "SCRIPT_STRATEGY",
    "available_strategies",
    "get_chunker",
    "register_chunker",
]
