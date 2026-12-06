"""记忆读写门面（MemoryKeeper）：**唯一的写入口**。

**为什么必须是唯一入口**：记忆的写入涉及「读旧值 → 合并 → 写回 → 失效旧版本」。
如果有两个写入方各自实现这套逻辑，就会出现「A 写完把 B 刚写的覆盖掉」，
而且这种 bug 极难排查 —— 数据看起来是对的，只是少了一条。

因此中间件、工具、应用代码**都只通过本类操作记忆**，
规则只有一份实现。

**依赖只有四个方法**：``get`` / ``put`` / ``search`` / ``delete``，
所以既能接 LangGraph 的 ``BaseStore``，也能在测试里接一个纯内存的假 store。
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

from app.memory import namespaces as ns
from app.memory.config import DEFAULT_MEMORY_CONFIG, MemoryConfig
from app.memory.scoring import rank
from app.memory.types import (
    COLD,
    EPISODIC,
    PROCEDURAL,
    SEMANTIC,
    WARM,
    MemoryItem,
    now_utc,
)

logger = logging.getLogger(__name__)


def new_id(prefix: str) -> str:
    """生成记忆标识。

    Args:
        prefix: 前缀（如 ``sem`` / ``ep``）。

    Returns:
        标识串。
    """
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class MemoryKeeper:
    """一位用户的记忆管家。

    Attributes:
        account: 所属账号。
        config: 记忆层配置。
    """

    def __init__(
        self,
        store: Any,
        account: str,
        config: MemoryConfig | None = None,
    ) -> None:
        """初始化记忆管家。

        Args:
            store: 持久化后端（需实现 ``get`` / ``put`` / ``search`` / ``delete``）。
            account: 所属账号。
            config: 记忆层配置；为空时用默认配置。
        """
        self._store = store
        self.account = account or ns.GUEST_ACCOUNT
        self.config = config or DEFAULT_MEMORY_CONFIG

    @property
    def available(self) -> bool:
        """记忆层是否可用（store 存在且功能未关闭）。"""
        return self._store is not None and self.config.enabled

    @property
    def is_guest(self) -> bool:
        """是否游客 —— 游客不写记忆。"""
        return ns.is_guest(self.account)

    def namespace(self, layer: str) -> tuple[str, ...]:
        """取某层的命名空间。

        Args:
            layer: 层（``warm`` / ``cold``）。

        Returns:
            命名空间元组。
        """
        if layer == COLD:
            return ns.cold_ns(self.account)
        return ns.warm_ns(self.account)

    # ============================================================
    # 基础读写
    # ============================================================

    def put(self, item: MemoryItem) -> MemoryItem | None:
        """写入一条记忆。

        Args:
            item: 记忆条目。

        Returns:
            写入的记忆；不可用时返回 ``None``。
        """
        if not self.available or item is None:
            return None
        item.updated_at = now_utc()
        try:
            self._store.put(self.namespace(item.layer), item.id, item.to_dict())
        except Exception:  # noqa: BLE001 - 记忆是辅助能力，写失败不阻断主流程
            logger.warning("写入记忆失败 (id=%s)", item.id, exc_info=True)
            return None
        return item

    def get(self, layer: str, item_id: str) -> MemoryItem | None:
        """按 id 读一条记忆。

        Args:
            layer: 层。
            item_id: 记忆 id。

        Returns:
            记忆；不存在时返回 ``None``。
        """
        if not self.available:
            return None
        try:
            raw = self._store.get(self.namespace(layer), item_id)
        except Exception:  # noqa: BLE001
            return None
        value = getattr(raw, "value", None)
        if not isinstance(value, dict):
            return None
        return MemoryItem.from_dict(value)

    def delete(self, layer: str, item_id: str) -> None:
        """删除一条记忆。

        Args:
            layer: 层。
            item_id: 记忆 id。
        """
        if not self.available:
            return
        try:
            self._store.delete(self.namespace(layer), item_id)
        except Exception:  # noqa: BLE001
            logger.warning("删除记忆失败 (id=%s)", item_id, exc_info=True)

    def list_items(self, layer: str, *, limit: int = 500) -> list[MemoryItem]:
        """列出某层的全部记忆（脏数据自动跳过）。

        Args:
            layer: 层。
            limit: 单次读取上限。

        Returns:
            记忆列表。
        """
        if not self.available:
            return []
        try:
            raw = self._store.search(self.namespace(layer), limit=limit)
        except TypeError:
            try:
                raw = self._store.search(self.namespace(layer))
            except Exception:  # noqa: BLE001
                return []
        except Exception:  # noqa: BLE001
            return []

        items: list[MemoryItem] = []
        for entry in raw or []:
            value = getattr(entry, "value", None)
            if not isinstance(value, dict):
                continue
            item = MemoryItem.from_dict(value)
            if item is not None:
                items.append(item)
        return items

    def all_items(self, *, limit: int = 500) -> list[MemoryItem]:
        """列出全部层的记忆。

        Args:
            limit: 单层读取上限。

        Returns:
            记忆列表。
        """
        items: list[MemoryItem] = []
        for layer in (WARM, COLD):
            items.extend(self.list_items(layer, limit=limit))
        return items

    # ============================================================
    # 语义记忆：写入即冲突消解（双时态）
    # ============================================================

    def upsert_semantic(
        self,
        key: str,
        content: str,
        *,
        layer: str = WARM,
        summary: str = "",
        confidence: float = 0.7,
        importance: float = 0.5,
        tags: Sequence[str] = (),
        source: dict[str, Any] | None = None,
    ) -> MemoryItem | None:
        """写入一条语义记忆。

        **冲突消解（双时态）**：同 key 的旧值**不会被删除**，
        而是被标记 ``invalidated_at`` 沉为历史；新值成为唯一有效版本。
        这样「用户改口了」的历史仍可追溯。

        Args:
            key: 稳定标识。
            content: 正文。
            layer: 所在层。
            summary: 摘要。
            confidence: 置信度。
            importance: 重要度。
            tags: 标签。
            source: 来源描述。

        Returns:
            写入的记忆；不可用或 key 为空时返回 ``None``。
        """
        if not self.available or not key:
            return None

        current = self.active_semantic(key, layer=layer)
        if current is not None and current.content == content:
            # 内容没变：只刷新时间，不制造新版本
            current.confidence = max(current.confidence, confidence)
            return self.put(current)

        if current is not None:
            current.invalidated_at = now_utc()
            self.put(current)

        replacement = MemoryItem(
            id=new_id("sem"),
            account=self.account,
            layer=layer,
            kind=SEMANTIC,
            key=key,
            content=content,
            summary=summary or content,
            tags=list(tags),
            confidence=confidence,
            importance=importance,
            source=dict(source or {}),
        )
        replacement.with_expiry_days(self.config.retention_days)
        return self.put(replacement)

    def active_semantic(self, key: str, *, layer: str = WARM) -> MemoryItem | None:
        """取某个 key 当前有效的那一条。

        Args:
            key: 稳定标识。
            layer: 层。

        Returns:
            记忆；不存在时返回 ``None``。
        """
        candidates = [
            item
            for item in self.list_items(layer)
            if item.key == key and item.is_active()
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda item: item.created_at, reverse=True)
        return candidates[0]

    def semantic_history(self, key: str, *, layer: str = WARM) -> list[MemoryItem]:
        """取某个 key 的全部历史版本。

        Args:
            key: 稳定标识。
            layer: 层。

        Returns:
            记忆列表（新到旧）。
        """
        items = [item for item in self.list_items(layer) if item.key == key]
        items.sort(key=lambda item: item.created_at, reverse=True)
        return items

    # ============================================================
    # 情节记忆：一次会话一条，按 thread_id 幂等
    # ============================================================

    def archive_episode(
        self,
        thread_id: str,
        *,
        goal: str = "",
        summary: str = "",
        tags: Sequence[str] = (),
        tools: Sequence[str] = (),
        source: dict[str, Any] | None = None,
    ) -> MemoryItem | None:
        """归档一段会话为一条情节记忆。

        **幂等**：同一 ``thread_id`` 重复归档只更新同一条记录，
        不会产生重复条目 —— 会话可能被多次「结束」（重试、恢复）。

        Args:
            thread_id: 会话标识。
            goal: 会话目标。
            summary: 会话摘要。
            tags: 标签。
            tools: 用到的工具。
            source: 来源描述。

        Returns:
            记忆；不可用时返回 ``None``。
        """
        if not self.available or not thread_id:
            return None

        item_id = f"ep_{thread_id}"
        existing = self.get(COLD, item_id)
        if existing is not None:
            existing.summary = summary or existing.summary
            existing.content = summary or existing.content
            existing.tags = sorted(set(existing.tags) | set(tags))
            existing.source = dict(source or existing.source)
            existing.with_expiry_days(self.config.episode_retention_days)
            return self.put(existing)

        item = MemoryItem(
            id=item_id,
            account=self.account,
            layer=COLD,
            kind=EPISODIC,
            key=thread_id,
            content=summary or goal or "（无摘要）",
            summary=summary or goal,
            tags=sorted(set(["episode", *tags])),
            confidence=0.8,
            importance=0.4,
            source={**dict(source or {}), "tools": list(tools)[:20]},
        )
        item.with_expiry_days(self.config.episode_retention_days)
        return self.put(item)

    def recent_episodes(self, *, limit: int = 5) -> list[MemoryItem]:
        """取近期的情节记忆。

        Args:
            limit: 返回条数。

        Returns:
            记忆列表（新到旧）。
        """
        items = [item for item in self.list_items(COLD) if item.is_active()]
        items.sort(key=lambda item: item.created_at, reverse=True)
        return items[:limit]

    # ============================================================
    # 程序记忆：怎么做事的规则
    # ============================================================

    def upsert_procedural(
        self,
        key: str,
        content: str,
        *,
        layer: str = COLD,
        summary: str = "",
        confidence: float = 0.6,
        source: dict[str, Any] | None = None,
    ) -> MemoryItem | None:
        """写入一条程序记忆（怎么做事）。

        Args:
            key: 稳定标识。
            content: 正文。
            layer: 所在层。
            summary: 摘要。
            confidence: 置信度。
            source: 来源描述。

        Returns:
            记忆；不可用或 key 为空时返回 ``None``。
        """
        if not self.available or not key:
            return None

        item_id = f"rule_{key}"
        existing = self.get(layer, item_id)
        if existing is not None:
            if existing.content == content:
                existing.confidence = max(existing.confidence, confidence)
                return self.put(existing)
            existing.content = content
            existing.summary = summary or existing.summary
            existing.confidence = confidence
            existing.source = dict(source or existing.source)
            return self.put(existing)

        item = MemoryItem(
            id=item_id,
            account=self.account,
            layer=layer,
            kind=PROCEDURAL,
            key=key,
            content=content,
            summary=summary or content,
            tags=["rule"],
            confidence=confidence,
            importance=0.6,
            source=dict(source or {}),
        )
        item.with_expiry_days(self.config.retention_days)
        return self.put(item)

    # ============================================================
    # 温层投影（给 system_prompt 用）
    # ============================================================

    def build_warm_brief(self) -> str:
        """生成注入 system_prompt 的温层摘要。

        **体积受控**：温层每轮都进上下文，超长会挤占检索结果的预算。
        因此按「重要度 → 新近度」排序后截断到 ``warm_char_limit``。

        Returns:
            摘要文本；无可用记忆时返回空串。
        """
        if not self.available:
            return ""

        candidates = [item for item in self.list_items(WARM) if item.is_active()]
        candidates.sort(key=lambda item: (item.importance, item.created_at), reverse=True)

        lines: list[str] = []
        used = 0
        for item in candidates:
            text = item.summary or item.content
            if not text:
                continue
            line = f"- {text}"
            if used + len(line) > self.config.warm_char_limit:
                break
            lines.append(line)
            used += len(line)

        for episode in self.recent_episodes(limit=3):
            line = f"- 近期任务：{episode.summary}"
            if used + len(line) > self.config.warm_char_limit:
                break
            lines.append(line)
            used += len(line)

        return "\n".join(lines)

    # ============================================================
    # 冷层检索
    # ============================================================

    def search(
        self,
        query: str,
        *,
        k: int | None = None,
        types: Iterable[str] | None = None,
        now: datetime | None = None,
        touch: bool = True,
    ) -> list[tuple[MemoryItem, float]]:
        """冷层按需检索：BM25 + 时间衰减 + 频次 + 置信度。

        Args:
            query: 查询串。
            k: 返回条数；为空时取配置。
            types: 限定的记忆类型；为空表示不限。
            now: 判断时刻。
            touch: 是否累加命中次数。

        Returns:
            ``(记忆, 分数)`` 列表，按分数降序。
        """
        if not self.available or not query or not query.strip():
            return []
        wanted = set(types) if types else {SEMANTIC, EPISODIC, PROCEDURAL}

        candidates = [
            item
            for item in self.list_items(COLD)
            if item.kind in wanted and item.is_active(now)
        ]
        if not candidates:
            return []

        ranked = rank(query, candidates, now=now)
        limit = k or self.config.retrieval_k
        hits = ranked[:limit]

        if touch:
            for item, _ in hits:
                item.hit_count += 1
                item.last_access_at = now_utc()
                self.put(item)
        return hits

    def search_text(self, query: str, *, k: int | None = None) -> str:
        """检索并渲染成可读的文本（给 ``read_memory`` 工具用）。

        Args:
            query: 查询串。
            k: 返回条数。

        Returns:
            渲染后的文本。
        """
        hits = self.search(query, k=k)
        if not hits:
            return "没有找到相关的历史记忆。"
        lines = ["检索到的历史记忆："]
        for index, (item, score) in enumerate(hits, 1):
            stamp = item.created_at.strftime("%Y-%m-%d")
            lines.append(
                f"{index}. [{item.kind}/{stamp}/相关度 {score:.2f}] {item.summary or item.content}"
            )
        return "\n".join(lines)

    # ============================================================
    # 遗忘扫描
    # ============================================================

    def forget(self, *, now: datetime | None = None) -> dict[str, int]:
        """遗忘扫描：清理过期与低价值记忆。

        **关键约束**：当前生效的那条语义记忆**永远不删** ——
        否则「时间戳并列时把新值当成最旧误删」会让用户偏好直接丢失。
        只淘汰已失效的历史版本。

        Args:
            now: 判断时刻。

        Returns:
            各类清理计数。
        """
        stats = {"expired": 0, "invalidated": 0, "low_value": 0}
        if not self.available:
            return stats

        reference = now or now_utc()

        for item in self.all_items():
            if item.is_expired(reference):
                self.delete(item.layer, item.id)
                stats["expired"] += 1
                continue
            if item.is_invalidated():
                # 已被取代的历史版本：低价值时清掉
                if item.importance < self.config.forget_threshold:
                    self.delete(item.layer, item.id)
                    stats["invalidated"] += 1
                continue
            if item.kind == SEMANTIC and item.importance < self.config.forget_threshold:
                # 有效的语义记忆不因重要度低而删 —— 偏好本身就是低重要度的
                continue
            if item.kind == EPISODIC and item.importance < self.config.forget_threshold:
                self.delete(item.layer, item.id)
                stats["low_value"] += 1

        return stats

    # ============================================================
    # 整合
    # ============================================================

    def consolidate(
        self,
        messages: Sequence[Any],
        *,
        thread_id: str = "",
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """一轮会话结束后的整合：抽取 → 归档 → 遗忘。

        **游客不写记忆**：公共账号的对话互相污染会让记忆变成噪声。

        Args:
            messages: 本轮消息。
            thread_id: 会话标识。
            now: 判断时刻。

        Returns:
            整合结果。
        """
        result: dict[str, Any] = {"extracted": [], "episode": None, "forgotten": {}}
        if not self.available or not messages:
            return result
        if self.is_guest:
            return result

        from app.memory.extractor import extract_candidates

        candidates = extract_candidates(messages, self.config)
        written: list[str] = []
        for candidate in candidates:
            item = self.upsert_semantic(
                candidate.key,
                candidate.content,
                layer=candidate.layer,
                summary=candidate.summary,
                confidence=candidate.confidence,
                importance=candidate.importance,
                tags=candidate.tags,
                source={"thread_id": thread_id},
            )
            if item is not None:
                written.append(candidate.key)
        result["extracted"] = written

        from app.memory.extractor import summarize_episode

        digest = summarize_episode(messages, thread_id=thread_id)
        if digest:
            item = self.archive_episode(
                thread_id or digest.get("thread_id", ""),
                goal=digest.get("goal", ""),
                summary=digest.get("summary", ""),
                tags=digest.get("tags", ()),
                tools=digest.get("tools", ()),
                source={"thread_id": thread_id},
            )
            result["episode"] = item.to_dict() if item else None

        result["forgotten"] = self.forget(now=now)
        return result

    # ============================================================
    # 调试视图
    # ============================================================

    def stats(self) -> dict[str, Any]:
        """记忆统计（给调试接口用）。

        Returns:
            统计字典。
        """
        items = self.all_items()
        per_layer: dict[str, int] = {}
        per_kind: dict[str, int] = {}
        for item in items:
            per_layer[item.layer] = per_layer.get(item.layer, 0) + 1
            per_kind[item.kind] = per_kind.get(item.kind, 0) + 1
        return {
            "account": self.account,
            "total": len(items),
            "per_layer": per_layer,
            "per_kind": per_kind,
        }


__all__ = ["MemoryKeeper", "new_id"]
