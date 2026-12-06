"""M6：会话列表与历史消息的测试。

**为什么这块要有测试**：会话列表是**从 checkpoint 反推**出来的 ——
checkpoint 里存的是「图状态」，不是「会话列表」。
这个转换环节有几处容易出错：

- **线程前缀**：``account:conversation_id`` —— 前缀过滤错了就会串号
  （A 看到 B 的会话），这是**权限事故**。
- **去重**：一个会话有多个 checkpoint，不去重会列出同一个会话好几次。
- **标题**：从消息里取，取错会显示成空白或工具名。

**权限为什么在这里测而不是只测路由**：路由层已经保证了
「只查自己的账号」，但**前缀过滤**是第二道防线 ——
如果哪天有人把前缀改成别的东西，测试要立刻发现。
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.graph.checkpointer import build_thread_id, parse_thread_id
from app.graph.conversations import (
    TITLE_MAX_CHARS,
    ConversationIndex,
    list_conversations,
)


class _FakeTuple:
    """假的 checkpoint 元组。"""

    def __init__(
        self,
        thread_id: str,
        messages: list[Any],
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.config = {"configurable": {"thread_id": thread_id}}
        self.checkpoint = {"channel_values": {"messages": messages}}
        self.metadata = metadata or {"ts": 1700000000.0}


class _FakeSaver:
    """假的 checkpointer。"""

    def __init__(self, items: list[_FakeTuple]) -> None:
        self.items = items
        self.deleted: list[str] = []

    def list(self, config: Any = None, limit: int | None = None) -> Any:
        """按线程过滤后返回（倒序，模拟真实实现的顺序）。"""
        items = self.items
        if config is not None:
            thread_id = config["configurable"]["thread_id"]
            items = [item for item in items if item.config["configurable"]["thread_id"] == thread_id]
        if limit is not None:
            items = items[:limit]
        return iter(items)

    def delete_thread(self, thread_id: str) -> None:
        self.deleted.append(thread_id)
        self.items = [
            item for item in self.items if item.config["configurable"]["thread_id"] != thread_id
        ]


class TestThreadId:
    """线程标识。"""

    def test_thread_id_is_account_prefixed(self) -> None:
        """线程标识带账号前缀。"""
        assert build_thread_id("alice", "c-1") == "alice:c-1"

    def test_guest_account(self) -> None:
        """空账号归一到 guest。"""
        assert build_thread_id("", "c-1") == "guest:c-1"

    def test_parse_roundtrip(self) -> None:
        """构造与拆解互逆。"""
        account, conversation_id = parse_thread_id(build_thread_id("bob", "c-9"))
        assert account == "bob"
        assert conversation_id == "c-9"

    def test_parse_malformed_defaults_to_guest(self) -> None:
        """格式不符时账号退回 guest、会话为空。

        **为什么这么严**：``partition`` 在没找到冒号时会把整串当第一段 ——
        于是 ``"no-colon"`` 会变成「账号=no-colon」，越权到别人的线程。
        """
        account, conversation_id = parse_thread_id("no-colon")
        assert account == "guest"
        assert conversation_id == ""

    def test_parse_empty_side_is_rejected(self) -> None:
        """冒号任一侧为空都判为格式不符。"""
        assert parse_thread_id("alice:") == ("guest", "")
        assert parse_thread_id(":c-1") == ("guest", "")


class TestListConversations:
    """会话列表。"""

    def _saver(self) -> _FakeSaver:
        """造一个有两个账号的假 saver。"""
        return _FakeSaver(
            [
                _FakeTuple(
                    "alice:c-1",
                    [
                        HumanMessage(content="怎么部署这个服务？"),
                        AIMessage(content="先看部署文档"),
                    ],
                ),
                _FakeTuple(
                    "alice:c-2",
                    [HumanMessage(content="另一个会话")],
                ),
                _FakeTuple(
                    "bob:c-1",
                    [HumanMessage(content="Bob 的私密会话")],
                ),
            ]
        )

    def test_only_lists_own_conversations(self) -> None:
        """只列出自己账号下的会话 —— **权限隔离的第一道防线**。"""
        result = list_conversations("alice", saver=self._saver())

        assert len(result) == 2
        assert all(item.conversation_id in {"c-1", "c-2"} for item in result)
        # Bob 的会话内容不该出现在 Alice 的列表里
        assert all("Bob" not in item.title for item in result)

    def test_guest_sees_nothing_from_accounts(self) -> None:
        """游客看不到登录账号的会话。"""
        result = list_conversations("guest", saver=self._saver())
        assert result == []

    def test_title_comes_from_first_user_message(self) -> None:
        """标题取首条用户消息。"""
        result = list_conversations("alice", saver=self._saver())
        titles = [item.title for item in result]
        assert "怎么部署这个服务？" in titles

    def test_long_title_is_clipped(self) -> None:
        """超长首句被截断。"""
        saver = _FakeSaver(
            [
                _FakeTuple(
                    "alice:c-long",
                    [HumanMessage(content="很长的问题" * 100)],
                )
            ]
        )
        result = list_conversations("alice", saver=saver)
        assert len(result[0].title) <= TITLE_MAX_CHARS + 1
        assert result[0].title.endswith("…")

    def test_duplicate_checkpoints_become_one_entry(self) -> None:
        """同一线程的多个 checkpoint 只列一次。"""
        saver = _FakeSaver(
            [
                _FakeTuple("alice:c-1", [HumanMessage(content="第一轮")]),
                _FakeTuple("alice:c-1", [HumanMessage(content="第二轮")]),
            ]
        )
        result = list_conversations("alice", saver=saver)
        assert len(result) == 1

    def test_limit_is_respected(self) -> None:
        """返回条数受上限约束。"""
        result = list_conversations("alice", saver=self._saver(), limit=1)
        assert len(result) == 1

    def test_no_messages_gives_no_entry(self) -> None:
        """没有消息的 checkpoint 不产生空壳会话。"""
        saver = _FakeSaver([_FakeTuple("alice:c-empty", [])])
        result = list_conversations("alice", saver=saver)
        assert result == []

    def test_tool_messages_do_not_become_title(self) -> None:
        """工具消息不做标题 —— 用户看到的是自己的问题。"""
        saver = _FakeSaver(
            [
                _FakeTuple(
                    "alice:c-1",
                    [
                        ToolMessage(content="检索结果", tool_call_id="call-1"),
                        HumanMessage(content="真正的问题"),
                    ],
                )
            ]
        )
        result = list_conversations("alice", saver=saver)
        assert result[0].title == "真正的问题"

    def test_saver_failure_returns_partial(self) -> None:
        """读取失败时返回已收集的部分，不抛异常。"""

        class _BrokenSaver:
            def list(self, config: Any = None, limit: int | None = None) -> Any:
                raise RuntimeError("数据库炸了")

        assert list_conversations("alice", saver=_BrokenSaver()) == []

    def test_none_saver_returns_empty(self) -> None:
        """没有 checkpointer 时返回空列表。"""
        assert list_conversations("alice", saver=None) == []


class TestConversationIndex:
    """会话索引去重。"""

    def test_add_is_idempotent(self) -> None:
        """同一线程只入一次。"""
        from app.graph.conversations import ConversationBrief

        index = ConversationIndex()
        index.add(ConversationBrief(conversation_id="c-1", thread_id="alice:c-1"))
        index.add(ConversationBrief(conversation_id="c-1", thread_id="alice:c-1"))

        assert len(index.conversations) == 1

    def test_to_dict_shape(self) -> None:
        """摘要的字典形状符合前端契约。"""
        from app.graph.conversations import ConversationBrief

        brief = ConversationBrief(
            conversation_id="c-1",
            title="标题",
            agent_name="kb_qa",
            message_count=4,
            updated_at=1700000000.0,
            thread_id="alice:c-1",
        )

        assert brief.to_dict() == {
            "conversation_id": "c-1",
            "title": "标题",
            "agent_name": "kb_qa",
            "message_count": 4,
            "updated_at": 1700000000.0,
        }
