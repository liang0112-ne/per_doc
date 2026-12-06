"""本地追踪后端：把追踪写成 JSONL 文件。

**为什么用 JSONL 而不是数据库**：追踪数据是**派生数据** ——
删了不影响任何业务功能；而且它的写入频率远高于业务数据。
JSONL 追加写既快又不需要迁移，日后要用别的工具分析时直接读文件即可。

**为什么不在 agent 进程内做统计聚合**：统计口径（分组、去重、保留期）
会随需求变，写成 SQL 或固定结构都要跟着改；先落原始事件，
需要什么视图再离线聚合 —— 这与「索引是派生数据」是同一条思路。

**失败即忽略**：写盘失败（磁盘满、权限）只记一条警告日志，
绝不让对话失败 —— 追踪是辅助能力，不是业务依赖。
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

from app.observability.base import Span

logger = logging.getLogger(__name__)

# 单条记录的属性值长度上限 —— 防止把整篇检索结果塞进追踪文件
MAX_ATTRIBUTE_CHARS = 2000


class LocalTrace:
    """本地 JSONL 追踪后端。

    Attributes:
        path: 输出文件路径。
        max_bytes: 文件大小上限（字节）；超过后停止写入。
    """

    def __init__(self, path: Path | str, *, max_bytes: int = 32 * 1024 * 1024) -> None:
        """初始化追踪后端。

        Args:
            path: 输出文件路径；父目录不存在时会被创建。
            max_bytes: 文件大小上限（字节）；超过后停止写入以免撑爆磁盘。
        """
        self._path = Path(path)
        self._max_bytes = max_bytes
        self._lock = threading.Lock()
        self._disabled = False

    @property
    def name(self) -> str:
        """后端名。"""
        return "local"

    @property
    def path(self) -> Path:
        """输出文件路径。"""
        return self._path

    @property
    def disabled(self) -> bool:
        """是否已因超出上限而停止写入。"""
        return self._disabled

    def record(self, span: Span) -> None:
        """追加一条追踪记录。

        Args:
            span: 追踪记录。
        """
        if self._disabled:
            return
        try:
            line = json.dumps(span.to_dict(), ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            # 属性里有不可序列化的对象：丢属性而不是丢整条记录
            line = json.dumps(
                {"name": span.name, "error": "属性不可序列化"},
                ensure_ascii=False,
            )
        with self._lock:
            self._append(line)

    def _append(self, line: str) -> None:
        """追加一行（加锁保护，避免并发写交错）。"""
        try:
            if self._path.exists() and self._path.stat().st_size >= self._max_bytes:
                self._disabled = True
                logger.warning("追踪文件已达上限 %s 字节，停止写入", self._max_bytes)
                return
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            logger.warning("写入追踪文件失败，已忽略", exc_info=True)


def clip_attributes(attributes: dict[str, Any]) -> dict[str, Any]:
    """裁剪属性值的长度。

    **为什么需要**：追踪属性常带自由文本（检索结果摘要、模型输出片段）。
    不裁剪的话，一条长结果就能把文件撑大到上限。

    Args:
        attributes: 原始属性。

    Returns:
        裁剪后的属性字典。
    """
    result: dict[str, Any] = {}
    for key, value in attributes.items():
        if isinstance(value, str) and len(value) > MAX_ATTRIBUTE_CHARS:
            result[key] = value[:MAX_ATTRIBUTE_CHARS] + "…"
        else:
            result[key] = value
    return result


__all__ = ["LocalTrace", "clip_attributes"]
