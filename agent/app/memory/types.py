"""记忆条目与配置。

**记忆条目的字段设计**：

- ``key``：**语义记忆的稳定标识**（如 ``preferred_output_format``）。
  同一 key 再写入时**不覆盖旧值**，而是把旧值标记为失效 ——
  这样「用户改口了」的历史仍然可追溯。
- ``importance``：重要度（0~1），参与打分。
- ``hit_count`` / ``last_access_at``：访问频次与时间，参与打分。
- ``expire_at``：过期时间；为空表示不过期。

**为什么不做「只留最新一条」**：用户说「以后都用英文」又改口说「以后都用中文」，
如果直接覆盖，就再也查不出「什么时候改的」。对智能体来说，
「历史版本的偏好」是判断用户意图的重要线索。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

# 记忆类型
SEMANTIC = "semantic"
EPISODIC = "episodic"
PROCEDURAL = "procedural"

# 记忆层
WARM = "warm"
COLD = "cold"


def now_utc() -> datetime:
    """当前 UTC 时间（带时区）。

    Returns:
        带时区的当前时间。
    """
    return datetime.now(UTC)


def to_iso(value: datetime | None) -> str:
    """把时间转成 ISO 字符串。

    Args:
        value: 时间；为空时返回空串。

    Returns:
        ISO 字符串。
    """
    return value.isoformat() if value else ""


def parse_iso(raw: str | None) -> datetime | None:
    """把 ISO 字符串解析成时间。

    Args:
        raw: ISO 字符串。

    Returns:
        时间；解析失败时返回 ``None``。
    """
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


@dataclass
class MemoryItem:
    """一条记忆。

    Attributes:
        id: 记忆标识。
        account: 所属账号。
        layer: 所在层（``warm`` / ``cold``）。
        kind: 记忆类型（``semantic`` / ``episodic`` / ``procedural``）。
        key: 稳定标识（语义记忆用）。
        content: 正文。
        summary: 摘要（进上下文时用这一份，体积小）。
        tags: 标签。
        importance: 重要度（0~1）。
        confidence: 置信度（0~1）。
        hit_count: 命中次数。
        created_at: 创建时间。
        updated_at: 更新时间。
        last_access_at: 最后访问时间。
        expire_at: 过期时间；为空表示不过期。
        invalidated_at: 失效时间；非空表示已被新版本取代。
        source: 来源描述（如 ``{"thread_id": "..."}``）。
    """

    id: str
    account: str
    layer: str = WARM
    kind: str = SEMANTIC
    key: str = ""
    content: str = ""
    summary: str = ""
    tags: list[str] = field(default_factory=list)
    importance: float = 0.5
    confidence: float = 0.7
    hit_count: int = 0
    created_at: datetime = field(default_factory=now_utc)
    updated_at: datetime = field(default_factory=now_utc)
    last_access_at: datetime | None = None
    expire_at: datetime | None = None
    invalidated_at: datetime | None = None
    source: dict[str, Any] = field(default_factory=dict)

    def is_expired(self, now: datetime | None = None) -> bool:
        """是否已过期。

        Args:
            now: 判断时刻；为空时取当前时间。

        Returns:
            是否过期。
        """
        if self.expire_at is None:
            return False
        return (now or now_utc()) >= self.expire_at

    def is_invalidated(self) -> bool:
        """是否已被新版本取代。"""
        return self.invalidated_at is not None

    def is_active(self, now: datetime | None = None) -> bool:
        """是否仍然有效（未过期且未被取代）。

        Args:
            now: 判断时刻。

        Returns:
            是否有效。
        """
        return not self.is_expired(now) and not self.is_invalidated()

    def age_days(self, now: datetime | None = None) -> float:
        """存在了多少天。

        Args:
            now: 判断时刻。

        Returns:
            天数（不小于 0）。
        """
        reference = now or now_utc()
        delta = reference - self.created_at
        return max(0.0, delta.total_seconds() / 86400)

    def searchable_text(self) -> str:
        """参与检索的文本。

        **为什么用摘要而不是正文**：冷层可能有长文本，
        但检索时只需要能匹配上的部分；而摘要通常已经包含了关键词。
        两者拼接让「正文里的细节词」也能命中。

        Returns:
            检索文本。
        """
        parts = [self.summary, self.content, " ".join(self.tags), self.key]
        return "\n".join(part for part in parts if part)

    def to_dict(self) -> dict[str, Any]:
        """转成可 JSON 序列化的字典。

        Returns:
            字典。
        """
        return {
            "id": self.id,
            "account": self.account,
            "layer": self.layer,
            "kind": self.kind,
            "key": self.key,
            "content": self.content,
            "summary": self.summary,
            "tags": list(self.tags),
            "importance": float(self.importance),
            "confidence": float(self.confidence),
            "hit_count": int(self.hit_count),
            "created_at": to_iso(self.created_at),
            "updated_at": to_iso(self.updated_at),
            "last_access_at": to_iso(self.last_access_at),
            "expire_at": to_iso(self.expire_at),
            "invalidated_at": to_iso(self.invalidated_at),
            "source": dict(self.source),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> MemoryItem | None:
        """从字典构造记忆。

        **容错原则**：存储里的脏数据不该让整个记忆层崩溃 ——
        单条解析失败时返回 ``None``，调用方跳过即可。

        Args:
            payload: 字典。

        Returns:
            记忆实例；缺关键字段时返回 ``None``。
        """
        if not isinstance(payload, dict):
            return None
        identifier = str(payload.get("id", ""))
        if not identifier:
            return None
        return cls(
            id=identifier,
            account=str(payload.get("account", "")),
            layer=str(payload.get("layer", WARM)),
            kind=str(payload.get("kind", SEMANTIC)),
            key=str(payload.get("key", "")),
            content=str(payload.get("content", "")),
            summary=str(payload.get("summary", "")),
            tags=[str(item) for item in payload.get("tags", []) or []],
            importance=float(payload.get("importance", 0.5) or 0.0),
            confidence=float(payload.get("confidence", 0.7) or 0.0),
            hit_count=int(payload.get("hit_count", 0) or 0),
            created_at=parse_iso(payload.get("created_at")) or now_utc(),
            updated_at=parse_iso(payload.get("updated_at")) or now_utc(),
            last_access_at=parse_iso(payload.get("last_access_at")),
            expire_at=parse_iso(payload.get("expire_at")),
            invalidated_at=parse_iso(payload.get("invalidated_at")),
            source=dict(payload.get("source", {}) or {}),
        )

    def with_expiry_days(self, days: int | None) -> MemoryItem:
        """设置过期时间（返回自身，便于链式调用）。

        Args:
            days: 保留天数；为空表示不过期。

        Returns:
            自身。
        """
        if days is None or days <= 0:
            self.expire_at = None
        else:
            self.expire_at = now_utc() + timedelta(days=days)
        return self


__all__ = [
    "COLD",
    "EPISODIC",
    "PROCEDURAL",
    "SEMANTIC",
    "WARM",
    "MemoryItem",
    "now_utc",
    "parse_iso",
    "to_iso",
]
