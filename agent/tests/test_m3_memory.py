"""三层记忆的测试。

覆盖的关键点：

- 命名空间按账号隔离
- 语义记忆的**双时态冲突消解**（新值生效，旧值沉为历史）
- 否定语境**不产生**偏好（「这次不要用饼图」不能被记成偏好）
- 冷层检索：BM25 + 时间衰减，且**零命中直接排除**
- 遗忘扫描不删当前生效的偏好
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.memory import namespaces as ns
from app.memory.config import MemoryConfig
from app.memory.extractor import extract_candidates, summarize_episode
from app.memory.keeper import MemoryKeeper
from app.memory.scoring import bm25, normalize, rank, tokenize
from app.memory.types import COLD, WARM, MemoryItem, now_utc


class FakeStore:
    """内存版 store（够测试用）。

    Attributes:
        data: 命名空间 → {key: value}。
    """

    def __init__(self) -> None:
        """初始化空存储。"""
        self.data: dict[tuple[str, ...], dict[str, dict[str, Any]]] = {}

    def put(self, namespace: tuple[str, ...], key: str, value: dict[str, Any]) -> None:
        """写入一条。"""
        self.data.setdefault(tuple(namespace), {})[key] = value

    def get(self, namespace: tuple[str, ...], key: str) -> Any:
        """按 key 读取。"""
        found = self.data.get(tuple(namespace), {}).get(key)
        if found is None:
            return None
        return type("Item", (), {"value": found})()

    def search(self, namespace: tuple[str, ...], **kwargs: Any) -> list[Any]:
        """列出命名空间下的全部条目。"""
        items = self.data.get(tuple(namespace), {})
        return [type("Item", (), {"value": value})() for value in items.values()]

    def delete(self, namespace: tuple[str, ...], key: str) -> None:
        """删除一条。"""
        self.data.get(tuple(namespace), {}).pop(key, None)


@pytest.fixture
def store() -> FakeStore:
    """内存 store。"""
    return FakeStore()


@pytest.fixture
def keeper(store: FakeStore) -> MemoryKeeper:
    """记忆管家。"""
    return MemoryKeeper(store, "alice", MemoryConfig())


class TestNamespaces:
    """命名空间。"""

    def test_layers_are_separated(self) -> None:
        """温层与冷层是不同命名空间。"""
        assert ns.warm_ns("alice") != ns.cold_ns("alice")

    def test_account_is_in_namespace(self) -> None:
        """账号在命名空间里 —— 天然隔离。"""
        assert ns.warm_ns("alice") != ns.warm_ns("bob")

    def test_guest_detected(self) -> None:
        """游客能被识别。"""
        assert ns.is_guest("") is True
        assert ns.is_guest("guest") is True
        assert ns.is_guest("alice") is False


class TestSemanticMemory:
    """语义记忆的冲突消解。"""

    def test_first_write_creates(self, keeper: MemoryKeeper) -> None:
        """首次写入生成条目。"""
        item = keeper.upsert_semantic("preferred_language", "en")
        assert item is not None
        assert item.key == "preferred_language"
        assert keeper.active_semantic("preferred_language") is not None

    def test_second_write_invalidates_first(self, keeper: MemoryKeeper) -> None:
        """同 key 再写入时旧值沉为历史。"""
        keeper.upsert_semantic("preferred_language", "en")
        keeper.upsert_semantic("preferred_language", "zh")

        active = keeper.active_semantic("preferred_language")
        assert active is not None
        assert active.content == "zh"

        history = keeper.semantic_history("preferred_language")
        assert len(history) == 2
        assert any(item.is_invalidated() for item in history)

    def test_same_content_does_not_create_version(self, keeper: MemoryKeeper) -> None:
        """内容没变时不制造新版本。"""
        keeper.upsert_semantic("preferred_language", "en")
        keeper.upsert_semantic("preferred_language", "en")
        assert len(keeper.semantic_history("preferred_language")) == 1

    def test_account_isolation(self, store: FakeStore) -> None:
        """不同账号的记忆互不可见。"""
        alice = MemoryKeeper(store, "alice")
        bob = MemoryKeeper(store, "bob")
        alice.upsert_semantic("lang", "en")
        assert alice.active_semantic("lang") is not None
        assert bob.active_semantic("lang") is None


class TestExtractor:
    """记忆抽取。"""

    def test_extracts_preference(self) -> None:
        """能抽取偏好。"""
        messages = [HumanMessage(content="以后都用柱状图吧")]
        candidates = extract_candidates(messages)
        keys = {item.key for item in candidates}
        assert "preferred_chart_type" in keys

    def test_negation_is_not_preference(self) -> None:
        """否定语境不产生偏好。"""
        messages = [HumanMessage(content="这次不要用饼图")]
        candidates = extract_candidates(messages)
        assert "preferred_chart_type" not in {item.key for item in candidates}

    def test_temporary_is_not_preference(self) -> None:
        """临时性表达不产生偏好。"""
        messages = [HumanMessage(content="这次临时用饼图")]
        candidates = extract_candidates(messages)
        assert "preferred_chart_type" not in {item.key for item in candidates}

    def test_plain_statement_is_not_preference(self) -> None:
        """普通陈述不产生偏好。"""
        messages = [HumanMessage(content="今天天气不错")]
        assert extract_candidates(messages) == []

    def test_long_key_wins(self) -> None:
        """长关键词优先（「环形图」先于「图」类短词）。"""
        messages = [HumanMessage(content="以后都用环形图")]
        candidates = extract_candidates(messages)
        chart = next(item for item in candidates if item.key == "preferred_chart_type")
        assert chart.content == "donut"

    def test_bar_chart(self) -> None:
        """柱状图识别为 bar。"""
        messages = [HumanMessage(content="以后都用柱状图吧")]
        candidates = extract_candidates(messages)
        chart = next(item for item in candidates if item.key == "preferred_chart_type")
        assert chart.content == "bar"

    def test_summarize_episode(self) -> None:
        """情节摘要能提取目标与工具。"""
        messages = [
            HumanMessage(content="帮我分析一下库存趋势"),
            AIMessage(
                content="已生成库存趋势分析",
                tool_calls=[
                    {"name": "search_chunks", "args": {"query": "库存"}, "id": "call_1"}
                ],
            ),
        ]
        digest = summarize_episode(messages, thread_id="t1")
        assert digest["goal"].startswith("帮我分析")
        assert "search_chunks" in digest["tools"]
        assert digest["task_type"] == "analysis"


class TestScoring:
    """打分。"""

    def test_tokenize_splits_cjk(self) -> None:
        """中文按单字 + 二元组切分。"""
        tokens = tokenize("超时配置")
        assert "超" in tokens
        assert "超时" in tokens

    def test_tokenize_keeps_english(self) -> None:
        """英文按词切分并小写。"""
        assert "timeout" in tokenize("Timeout")

    def test_bm25_ranks_matching_higher(self) -> None:
        """匹配的文档分更高。"""
        docs = [tokenize("超时配置说明"), tokenize("用户登录流程")]
        scores = bm25(tokenize("超时"), docs)
        assert scores[0] > scores[1]

    def test_normalize(self) -> None:
        """归一化到 0~1。"""
        assert normalize([2.0, 4.0]) == [0.5, 1.0]
        assert normalize([]) == []

    def test_zero_match_is_excluded(self) -> None:
        """零命中的候选被排除 —— 先验分不托底。"""
        items = [
            MemoryItem(id="a", account="x", content="完全无关的内容"),
            MemoryItem(id="b", account="x", content="超时配置说明"),
        ]
        ranked = rank("超时", items)
        assert len(ranked) == 1
        assert ranked[0][0].id == "b"

    def test_recency_decays(self) -> None:
        """越旧分越低。"""
        old = MemoryItem(id="a", account="x", content="超时配置")
        old.created_at = now_utc() - timedelta(days=365)
        new = MemoryItem(id="b", account="x", content="超时配置")
        ranked = rank("超时", [old, new])
        assert ranked[0][0].id == "b"


class TestSearch:
    """冷层检索。"""

    def test_search_finds_relevant(self, keeper: MemoryKeeper) -> None:
        """能检索到相关记忆。"""
        keeper.upsert_semantic("timeout_setting", "超时配置是 30 秒", layer=COLD)
        hits = keeper.search("超时")
        assert hits
        assert "30 秒" in hits[0][0].content

    def test_search_updates_hit_count(self, keeper: MemoryKeeper) -> None:
        """命中会累加命中次数。"""
        keeper.upsert_semantic("timeout_setting", "超时配置是 30 秒", layer=COLD)
        keeper.search("超时")
        item = keeper.active_semantic("timeout_setting", layer=COLD)
        assert item is not None
        assert item.hit_count == 1

    def test_empty_query_returns_nothing(self, keeper: MemoryKeeper) -> None:
        """空查询无结果。"""
        keeper.upsert_semantic("a", "内容", layer=COLD)
        assert keeper.search("  ") == []

    def test_expired_memory_not_returned(self, keeper: MemoryKeeper) -> None:
        """过期记忆不参与检索。"""
        item = keeper.upsert_semantic("timeout_setting", "超时配置 30 秒", layer=COLD)
        assert item is not None
        item.expire_at = now_utc() - timedelta(days=1)
        keeper.put(item)
        assert keeper.search("超时") == []


class TestWarmBrief:
    """温层投影。"""

    def test_builds_brief(self, keeper: MemoryKeeper) -> None:
        """能生成温层摘要。"""
        keeper.upsert_semantic("preferred_language", "en")
        brief = keeper.build_warm_brief()
        assert "en" in brief

    def test_respects_char_limit(self, store: FakeStore) -> None:
        """超过字符上限会被截断。"""
        config = MemoryConfig(warm_char_limit=50)
        keeper = MemoryKeeper(store, "alice", config)
        for index in range(30):
            keeper.upsert_semantic(f"key_{index}", f"偏好 {index} " + "x" * 50)
        assert len(keeper.build_warm_brief()) <= 120


class TestForget:
    """遗忘扫描。"""

    def test_keeps_active_preference(self, keeper: MemoryKeeper) -> None:
        """低重要度但生效的偏好不被删。"""
        item = keeper.upsert_semantic("low_value", "不重要但有效")
        assert item is not None
        item.importance = 0.01
        keeper.put(item)
        keeper.forget()
        assert keeper.active_semantic("low_value") is not None

    def test_expired_is_removed(self, keeper: MemoryKeeper) -> None:
        """过期记忆被清理。"""
        item = keeper.upsert_semantic("gone", "过期了")
        assert item is not None
        item.expire_at = now_utc() - timedelta(days=1)
        keeper.put(item)
        stats = keeper.forget()
        assert stats["expired"] == 1

    def test_invalidated_low_value_is_removed(self, keeper: MemoryKeeper) -> None:
        """已失效且低价值的记忆被清理。"""
        keeper.upsert_semantic("k", "第一版")
        keeper.upsert_semantic("k", "第二版")
        for record in keeper.semantic_history("k"):
            if record.is_invalidated():
                record.importance = 0.01
                keeper.put(record)
        stats = keeper.forget()
        assert stats["invalidated"] == 1


class TestConsolidate:
    """整合。"""

    def test_guest_does_not_write(self, store: FakeStore) -> None:
        """游客不写记忆。"""
        keeper = MemoryKeeper(store, "guest", MemoryConfig())
        result = keeper.consolidate([HumanMessage(content="以后都用柱状图")], thread_id="t")
        assert result["extracted"] == []

    def test_user_writes(self, store: FakeStore) -> None:
        """普通用户会写入。"""
        keeper = MemoryKeeper(store, "alice", MemoryConfig())
        result = keeper.consolidate([HumanMessage(content="以后都用柱状图")], thread_id="t")
        assert result["extracted"]

    def test_episode_is_idempotent(self, keeper: MemoryKeeper) -> None:
        """同一 thread 重复归档只更新一条。"""
        keeper.archive_episode("t1", summary="第一次")
        keeper.archive_episode("t1", summary="第二次")
        episodes = keeper.recent_episodes()
        assert len(episodes) == 1
        assert episodes[0].summary == "第二次"


class TestEpisodeArchive:
    """情节归档。"""

    def test_creates_one_entry(self, keeper: MemoryKeeper) -> None:
        """归档产生一条冷层记忆。"""
        keeper.archive_episode("t1", goal="分析库存", summary="分析完成")
        items = keeper.list_items(COLD)
        assert len(items) == 1
        assert items[0].kind == "episodic"

    def test_warm_and_cold_are_separate(self, keeper: MemoryKeeper) -> None:
        """温层与冷层互不干扰。"""
        keeper.upsert_semantic("a", "温层内容")
        keeper.archive_episode("t1", summary="冷层内容")
        assert len(keeper.list_items(WARM)) == 1
        assert len(keeper.list_items(COLD)) == 1
