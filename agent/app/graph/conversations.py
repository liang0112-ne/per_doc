"""会话列表：从 checkpoint 里还原「有哪些会话」。

**为什么需要**：前端要显示历史会话列表，用户才能回到之前的对话。
而会话的**唯一事实来源**是 checkpoint —— 图每跑一轮就落一个 checkpoint，
里面有完整的消息历史。

**为什么不另建一张表**：另建表要处理「表里的会话和 checkpoint 里的会话
可能不一致」的问题（写表成功但 checkpoint 失败、或反过来）。
直接从 checkpoint 读，**不存在两份真相**。

**线程标识的结构**：``thread_id = f"{account}:{conversation_id}"``
（见 ``app.graph.checkpointer.build_thread_id``）。因此列会话就是
**按账号前缀过滤线程** —— 账号隔离是**物理保证**，不是应用层过滤。

**为什么只取每个线程的最新 checkpoint**：一个会话有很多 checkpoint
（一轮一个），但会话列表要的是**一条记录一个会话**。
``list()`` 按 checkpoint id 倒序返回，所以每个线程第一次出现的就是最新的。

**标题从哪来**：第一条用户消息的前若干字。
这与 ChatGPT / Claude 的做法一致 —— 而且**不需要额外的标题生成调用**
（那是一次额外的模型调用 + 一笔钱）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from app.graph.checkpointer import parse_thread_id

logger = logging.getLogger(__name__)

# 会话标题的最大长度
TITLE_MAX_CHARS = 40


@dataclass
class ConversationBrief:
    """一个会话的概要。

    Attributes:
        conversation_id: 会话标识（前端用它继续对话）。
        title: 会话标题（取首条用户消息的截断）。
        agent_name: 最后一次使用的智能体名。
        message_count: 消息条数。
        updated_at: 最后更新时间戳（秒）。
        thread_id: 图线程标识。
    """

    conversation_id: str
    title: str = ""
    agent_name: str = ""
    message_count: int = 0
    updated_at: float = 0.0
    thread_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        """转成前端契约。

        Returns:
            字典。
        """
        return {
            "conversation_id": self.conversation_id,
            "title": self.title,
            "agent_name": self.agent_name,
            "message_count": self.message_count,
            "updated_at": self.updated_at,
        }


@dataclass
class ConversationIndex:
    """会话索引：一次扫描的结果。

    Attributes:
        conversations: 会话列表（新到旧）。
        _seen: 已见过的线程（用于去重）。
    """

    conversations: list[ConversationBrief] = field(default_factory=list)
    _seen: set[str] = field(default_factory=set)

    def add(self, brief: ConversationBrief) -> None:
        """加入一个会话（已存在则跳过）。

        Args:
            brief: 会话概要。
        """
        if brief.thread_id in self._seen:
            return
        self._seen.add(brief.thread_id)
        self.conversations.append(brief)


def list_conversations(
    account: str,
    *,
    saver: Any = None,
    limit: int = 50,
) -> list[ConversationBrief]:
    """列出某账号的会话。

    **为什么按账号前缀过滤**：线程标识是 ``"{account}:{conversation_id}"``，
    账号是**物理前缀**。过滤前缀等于过滤账号 ——
    即使调用方传了别的账号，也只能拿到自己前缀下的线程。

    Args:
        account: 账号。
        saver: checkpointer；为空时取进程级单例。
        limit: 返回条数上限。

    Returns:
        会话列表（新到旧）；没有可用 saver 时返回空列表。
    """
    if saver is None:
        from app.graph.checkpointer import get_checkpointer

        saver = get_checkpointer()
    if saver is None:
        return []

    prefix = f"{account or 'guest'}:"
    index = ConversationIndex()

    try:
        # ``list`` 按 checkpoint id 倒序返回，因此每个线程第一次出现的就是最新的
        for item in saver.list(None, limit=None):
            thread_id = str(item.config.get("configurable", {}).get("thread_id", ""))
            if not thread_id.startswith(prefix):
                continue
            if thread_id in index._seen:  # noqa: SLF001 - 同类内部使用
                continue

            brief = _build_brief(thread_id, item)
            if brief is not None:
                index.add(brief)
            if len(index.conversations) >= limit:
                break
    except Exception:  # noqa: BLE001 - 列表失败不该让页面白屏
        logger.warning("列出会话失败", exc_info=True)
        return index.conversations

    return index.conversations


def _build_brief(thread_id: str, item: Any) -> ConversationBrief | None:
    """从一个 checkpoint 构造会话概要。

    Args:
        thread_id: 线程标识。
        item: checkpoint 元组。

    Returns:
        会话概要；数据不完整时返回 ``None``。
    """
    _, conversation_id = parse_thread_id(thread_id)
    if not conversation_id:
        return None

    values = _checkpoint_values(item)
    messages = values.get("messages")
    # 没有消息的 checkpoint 不算一个会话 —— 它是「跑了一半的空壳」，
    # 列出来用户点进去只会看到空白。
    if not isinstance(messages, list) or not messages:
        return None

    metadata = item.metadata if isinstance(getattr(item, "metadata", None), dict) else {}

    return ConversationBrief(
        conversation_id=conversation_id,
        title=_derive_title(messages),
        agent_name=str(values.get("agent_name", "") or metadata.get("agent_name", "") or ""),
        message_count=len(messages),
        updated_at=float(metadata.get("ts", 0.0) or 0.0),
        thread_id=thread_id,
    )


def _checkpoint_values(item: Any) -> dict[str, Any]:
    """取 checkpoint 里的状态值。

    **为什么要容错**：checkpoint 的 ``values`` 字段在不同 LangGraph 版本里
    可能被序列化在不同位置。拿不到就返回空字典 —— 少展示一个会话，
    好过展示一个空壳会话。

    Args:
        item: checkpoint 元组。

    Returns:
        状态字典。
    """
    checkpoint = getattr(item, "checkpoint", None)
    if not isinstance(checkpoint, dict):
        return {}
    values = checkpoint.get("channel_values")
    if not isinstance(values, dict):
        return {}
    return values


def _derive_title(messages: list[Any]) -> str:
    """从消息列表里提炼会话标题。

    **为什么取第一条用户消息**：它是「这个会话在聊什么」的最直接体现。

    **为什么不用模型生成标题**：那是一次额外的模型调用。
    个人场景下，首句截断足够辨识。

    Args:
        messages: 消息列表。

    Returns:
        标题；没有用户消息时返回空串。
    """
    for message in messages:
        if getattr(message, "type", "") != "human":
            continue
        content = getattr(message, "content", "")
        if not isinstance(content, str):
            continue
        collapsed = " ".join(content.split())
        if not collapsed:
            continue
        if len(collapsed) > TITLE_MAX_CHARS:
            return collapsed[:TITLE_MAX_CHARS].rstrip() + "…"
        return collapsed
    return ""


__all__ = [
    "TITLE_MAX_CHARS",
    "ConversationBrief",
    "ConversationIndex",
    "list_conversations",
]
