"""M7：审批卡片 diff 视图 / 智能体切换入口 / 向量索引内存上限 的测试。

**为什么这组测试重要**：M7 的三个功能各自对应一个「**看不见的故障**」：

| 功能 | 看不见的故障 |
|---|---|
| 审批 diff | 用户改了参数，系统落库的是**另一份**参数 —— 但界面上看不出差别 |
| 智能体切换 | 用户以为在用 A 智能体，实际路由到了 B —— 而且**没有任何提示** |
| 向量索引上限 | 内存被吃光 → 进程被 OOM Kill —— 但期间一切「正常」 |

三个故障的共同点：**界面上看不出异常**，只能靠契约测试守住。

**为什么 diff 必须在服务端算**：diff 是审批记录的一部分（要落库、
跨进程一致）。前端算的 diff 只活到那一帧，刷新就没了 —— 而且前端
与后端各写一套翻译规则，必然出现「同一张卡片两处显示不一样」。
所以这里测的是**服务端产物**：``build_diff`` 的人话标签、长文本体量、
以及「只有 edit 决策才有 diff」的口径。

**为什么向量上限要用「字节」而不是「条数」**：不同嵌入模型的维度差异
巨大（384 / 768 / 1536），按条数算不出真实占用 —— 那才是问题的根源。
这里用「估算字节数」断言淘汰行为。
"""

from __future__ import annotations

import pytest

from app.agents.base import AgentDefinition
from app.approvals.diff import (
    FIELD_LABELS,
    LONG_TEXT_THRESHOLD,
    build_diff,
    format_value,
    label_for,
)
from app.approvals.payload import build_approval_payload, build_recorded_diff
from app.approvals.store import DECISION_APPROVE, DECISION_EDIT, ApprovalRecord
from app.retrieval.searcher import (
    DEFAULT_MAX_BYTES,
    VectorIndex,
    _vector_bytes,
)


class TestDiffValueFormatting:
    """参数值的人话化。"""

    def test_none_is_missing_not_empty(self) -> None:
        """缺失与显式空值必须分开 —— 这是两件不同的事。

        模型没给 ``document_name`` 与模型给了 ``document_name: ""``
        含义完全不同：前者是「没这个字段」，后者是「这个字段是空的」。
        """
        assert format_value(None) == "（无）"
        assert format_value("") == "（空）"
        assert format_value("   ") == "（空）"

    def test_booleans_are_human_words(self) -> None:
        """布尔值用「是/否」而不是 True/False。"""
        assert format_value(True) == "是"
        assert format_value(False) == "否"

    def test_numbers_keep_their_value(self) -> None:
        """数字原样展示。"""
        assert format_value(42) == "42"
        assert format_value(3.5) == "3.5"

    def test_containers_are_summarized_not_dumped(self) -> None:
        """容器只报体量 —— 审批卡片不是 JSON 查看器。"""
        assert "3 个字段" in format_value({"a": 1, "b": 2, "c": 3})
        assert "2 项" in format_value([1, 2])

    def test_long_text_is_clipped_with_total(self) -> None:
        """超长文本截断但保留总字数 —— 审批人要知道「改动很大」。"""
        text = "字" * (LONG_TEXT_THRESHOLD + 50)
        formatted = format_value(text)
        assert "…" in formatted
        assert f"共 {len(text)} 字" in formatted
        assert len(formatted) < len(text)

    def test_short_text_is_untouched(self) -> None:
        """短文本原样展示。"""
        assert format_value("部署手册") == "部署手册"


class TestDiffLabels:
    """字段名的人话标签。"""

    def test_known_fields_are_translated(self) -> None:
        """登记过的字段有中文标签。"""
        assert label_for("document_name") == "文档名称"
        assert label_for("target_parent_id") == "目标父节点"

    def test_unknown_fields_fall_back_to_raw_name(self) -> None:
        """没登记的字段回落原名 —— 新增写工具不必回来补表。"""
        assert label_for("some_new_field") == "some_new_field"

    def test_label_table_is_not_empty(self) -> None:
        """标签表不能是空的（否则所有字段都显示原始英文名）。"""
        assert FIELD_LABELS
        assert "markdown" in FIELD_LABELS


class TestBuildDiff:
    """字段级差异构造。"""

    def test_identical_args_produce_no_diff(self) -> None:
        """没改就没有 diff。"""
        args = {"document_name": "手册", "document_id": 7}
        assert build_diff(args, dict(args)) == []

    def test_changed_field_is_reported(self) -> None:
        """改了的字段被列出来，前后值都在。"""
        changes = build_diff(
            {"document_name": "旧标题"},
            {"document_name": "新标题"},
        )

        assert len(changes) == 1
        entry = changes[0]
        assert entry["field"] == "document_name"
        assert entry["label"] == "文档名称"
        assert entry["before"] == "旧标题"
        assert entry["after"] == "新标题"

    def test_added_field_is_marked_added(self) -> None:
        """新增字段标记为 ``added``。"""
        changes = build_diff({}, {"document_name": "手册"})

        assert changes[0]["kind"] == "added"
        assert changes[0]["before"] == "（无）"

    def test_removed_field_is_marked_removed(self) -> None:
        """删除字段标记为 ``removed``。"""
        changes = build_diff({"document_name": "手册"}, {})

        assert changes[0]["kind"] == "removed"
        assert changes[0]["after"] == "（无）"

    def test_non_text_change_is_marked_changed(self) -> None:
        """数字等非文本改动标记为 ``changed``。"""
        changes = build_diff({"document_id": 1}, {"document_id": 2})

        assert changes[0]["kind"] == "changed"

    def test_long_text_change_reports_line_delta(self) -> None:
        """长文本改动报「增删几行」而不是逐字对比。

        审批人不需要看 5000 字的逐字对比 —— 他需要知道「正文被大改了」。
        """
        before = "\n".join(f"旧行 {i}" for i in range(30))
        after = "\n".join(f"新行 {i}" for i in range(40))

        changes = build_diff({"markdown": before}, {"markdown": after})

        entry = changes[0]
        assert entry["kind"] == "text"
        assert "delta" in entry
        assert "行" in entry["delta"]

    def test_unchanged_long_text_has_no_delta(self) -> None:
        """只有空白差异的长文本不报行数变化。"""
        text = "\n".join(f"行 {i}" for i in range(30))

        changes = build_diff({"markdown": text}, {"markdown": text + "  "})

        entry = changes[0]
        assert entry["kind"] == "text"
        assert entry.get("delta") == "（仅空白差异）"

    def test_diff_covers_all_changed_fields(self) -> None:
        """多个字段改动时全部列出。"""
        changes = build_diff(
            {"document_name": "旧名", "markdown": "旧正文"},
            {"document_name": "新名", "markdown": "新正文"},
        )

        fields = {item["field"] for item in changes}
        assert fields == {"document_name", "markdown"}


class TestRecordedDiff:
    """「只有 edit 决策才有 diff」的口径。"""

    def _record(self, **kwargs: object) -> ApprovalRecord:
        """构造一条审批单。"""
        return ApprovalRecord(
            approval_id="ap_1",
            account="alice",
            tool="update_document",
            args={"document_name": "旧名", "markdown": "旧正文"},
            **kwargs,  # type: ignore[arg-type]
        )

    def test_approve_has_no_diff(self) -> None:
        """原样批准 = 没有「批准的和我看到的不一样」的风险。"""
        record = self._record(
            decision=DECISION_APPROVE,
            decided_args={"document_name": "旧名", "markdown": "旧正文"},
        )

        assert build_recorded_diff(record) == []

    def test_edit_has_diff(self) -> None:
        """改过参数才有 diff —— 这正是需要让人看清的场景。"""
        record = self._record(
            decision=DECISION_EDIT,
            decided_args={"document_name": "新名", "markdown": "旧正文"},
        )

        diff = build_recorded_diff(record)
        assert len(diff) == 1
        assert diff[0]["field"] == "document_name"
        assert diff[0]["before"] == "旧名"
        assert diff[0]["after"] == "新名"

    def test_edit_without_decided_args_has_no_diff(self) -> None:
        """edit 决策但没有记录参数时不会崩，也不编造 diff。"""
        record = self._record(decision=DECISION_EDIT, decided_args=None)

        assert build_recorded_diff(record) == []


class TestApprovalPayloadContract:
    """审批载荷的字段契约（跨进程，前端依赖）。"""

    def test_payload_includes_diff_fields(self) -> None:
        """载荷带 diff / decided_args / decision —— 前端据此渲染权威 diff。"""
        record = ApprovalRecord(
            approval_id="ap_2",
            account="alice",
            tool="update_document",
            args={"document_name": "旧名"},
            decision=DECISION_EDIT,
            decided_args={"document_name": "新名"},
        )

        payload = build_approval_payload(record)

        assert "diff" in payload
        assert payload["decided_args"] == {"document_name": "新名"}
        assert payload["decision"] == DECISION_EDIT

    def test_pending_approval_has_empty_diff(self) -> None:
        """待审批的单子没有「after」，diff 为空 —— 前端在编辑时实时算。"""
        record = ApprovalRecord(
            approval_id="ap_3",
            account="alice",
            tool="update_document",
            args={"document_name": "旧名"},
        )

        payload = build_approval_payload(record)

        assert payload["diff"] == []
        assert payload["decided_args"] is None
        assert payload["decision"] == ""

    def test_payload_is_json_serializable(self) -> None:
        """载荷必须能直接 JSON 序列化 —— 它要过 SSE 与 HTTP 两条路。"""
        import json

        record = ApprovalRecord(
            approval_id="ap_4",
            account="alice",
            tool="update_document",
            args={"document_name": "旧名"},
            decision=DECISION_EDIT,
            decided_args={"document_name": "新名"},
        )

        payload = build_approval_payload(record)
        assert json.dumps(payload, ensure_ascii=False)


class TestAgentCapabilities:
    """智能体能力声明（前端切换入口的依据）。"""

    def test_read_only_agent_has_no_write_capability(self) -> None:
        """只读智能体不能声明 ``write`` —— 否则用户会被误导。"""
        definition = AgentDefinition(
            name="kb_qa",
            description="知识库问答",
            tools=["search_chunks", "get_document"],
        )

        capabilities = definition.capabilities()
        assert "read" in capabilities
        assert "write" not in capabilities

    def test_agent_with_write_tool_declares_write(self) -> None:
        """带写工具的智能体声明 ``write``。"""
        definition = AgentDefinition(
            name="doc_curation",
            description="文档整理",
            tools=["search_chunks", "create_document"],
        )

        assert "write" in definition.capabilities()

    def test_write_tool_pattern_matches(self) -> None:
        """写工具可以按模式声明 —— 前缀/子串匹配都要认。

        ``document`` 这种模式会命中 ``create_document`` / ``delete_document``。
        """
        definition = AgentDefinition(
            name="curator",
            description="整理",
            tools=["document"],
        )

        assert "write" in definition.capabilities()

    def test_web_capability_requires_web_search_flag(self) -> None:
        """联网能力由 ``web_search`` 开关声明。"""
        offline = AgentDefinition(name="a", description="d", tools=[])
        online = AgentDefinition(name="b", description="d", tools=[], web_search=True)

        assert "web" not in offline.capabilities()
        assert "web" in online.capabilities()

    def test_summary_includes_capabilities_and_write_mode(self) -> None:
        """清单条目带能力与写模式 —— 前端切换器靠它们渲染徽标。"""
        definition = AgentDefinition(
            name="kb_qa",
            description="知识库问答",
            tools=["search_chunks"],
            write_mode="manual",
        )

        summary = definition.to_summary()

        assert summary["name"] == "kb_qa"
        assert summary["description"] == "知识库问答"
        assert "read" in summary["capabilities"]
        assert summary["write_mode"] == "manual"

    def test_capabilities_are_derived_not_configured(self) -> None:
        """能力从 ``tools`` 推导 —— 改了工具忘了改能力声明时不会不一致。

        这是「单一事实来源」：不存在第二处需要人同步维护的列表。
        """
        definition = AgentDefinition(name="x", description="d", tools=[])
        assert "write" not in definition.capabilities()

        definition.tools.append("delete_document")
        assert "write" in definition.capabilities()


class TestDiffParityWithFrontend:
    """**跨端一致性**：前端 diff 与服务端 diff 必须给出同样的结论。

    **为什么这是最要紧的一条**：前端的 diff 是**预览**（用户提交前看到），
    服务端的 diff 是**权威**（落库的那一份）。两边口径不一致时，
    用户会看到「预览说改了 3 项，提交后说改了 5 项」——
    这会让人完全不敢点批准。

    这里的每条断言都**对应**前端 ``scripts/check-agent-diff.ts`` 的同名断言。
    改了一端就要改另一端 —— 这组测试会立刻告诉你漏了哪边。

    **跨端一致性靠「同规则」而不是「共享代码」**：两端不能共享
    同一份实现（规则 A1 —— agent 与 backend 不共享包，前端更不可能
    import Python）。所以只能靠**同规则 + 双端各测一遍**来保证。
    """

    def test_missing_and_empty_are_distinguished(self) -> None:
        """缺失与空值分开 —— 两端都必须这样。"""
        assert format_value(None) == "（无）"
        assert format_value("") == "（空）"

    def test_added_field_kind_matches_frontend(self) -> None:
        """新增字段判为 ``added`` —— 与前端 ``changeKind`` 一致。"""
        assert build_diff({}, {"document_name": "手册"})[0]["kind"] == "added"

    def test_removed_field_kind_matches_frontend(self) -> None:
        """删除字段判为 ``removed``。"""
        assert build_diff({"document_name": "手册"}, {})[0]["kind"] == "removed"

    def test_crlf_difference_is_whitespace_only(self) -> None:
        """Windows 换行与 Unix 换行不该被报成「改了行」。

        两端的切行规则必须一致：Python 的 ``splitlines()`` 与
        JS 的 ``split('\\n')`` 行为不同（前者还会吃掉结尾空行）。
        """
        changes = build_diff(
            {"markdown": "行1\r\n行2\r\n行3"},
            {"markdown": "行1\n行2\n行3"},
        )

        assert changes[0]["delta"] == "（仅空白差异）"

    def test_trailing_space_difference_is_whitespace_only(self) -> None:
        """尾部多一个空格不报行数变化。"""
        text = "\n".join(f"行 {i}" for i in range(30))

        changes = build_diff({"markdown": text}, {"markdown": text + "  "})

        assert changes[0]["delta"] == "（仅空白差异）"

    def test_long_text_delta_format_matches_frontend(self) -> None:
        """长文本 delta 的格式与前端一致（``+N 行`` / ``-N 行``）。"""
        before = "\n".join(f"旧行 {i}" for i in range(30))
        after = "\n".join(f"新行 {i}" for i in range(40))

        changes = build_diff({"markdown": before}, {"markdown": after})

        delta = changes[0]["delta"]
        assert delta.startswith("+")
        assert "行" in delta
        assert delta == "+40 行，-30 行"


class TestVectorIndexMemoryCap:
    """向量索引的内存上限与淘汰。"""

    def test_default_cap_is_256mb(self) -> None:
        """默认上限 256 MB —— 够个人文档库，又不至于吃垮 8 GB 机器。"""
        assert DEFAULT_MAX_BYTES == 256 * 1024 * 1024

    def test_new_index_is_empty(self) -> None:
        """新索引是空的。"""
        index = VectorIndex()
        assert index.size == 0
        assert index.used_bytes == 0
        assert index.dropped == 0
        assert index.is_truncated is False

    def test_adding_vectors_updates_usage(self) -> None:
        """占用随向量数增长。"""
        index = VectorIndex()
        index.add(1, [0.1] * 8)
        index.add(2, [0.2] * 8)

        assert index.size == 2
        assert index.used_bytes == 2 * _vector_bytes(8)

    def test_oldest_vectors_are_evicted_first(self) -> None:
        """超限时淘汰**最旧的**向量。

        最新写入的向量与当前嵌入模型一致性更高；最旧的那批往往对应
        最早索引的文档，正文可能早就变了（索引自愈会重建它们）。
        """
        index = VectorIndex(max_bytes=_vector_bytes(4) * 2)
        for i in range(5):
            index.add(i, [0.1] * 4)

        # 每条 4 维 → 128 字节；上限 256 字节 → 只留 2 条
        assert index.size == 2
        assert index.dropped == 3
        assert index.is_truncated is True

    def test_eviction_keeps_newest_vectors(self) -> None:
        """淘汰后留下的是最新写入的那批。"""
        index = VectorIndex(max_bytes=_vector_bytes(4) * 2)
        for i in range(5):
            index.add(i, [0.1] * 4)

        results = index.search([0.1] * 4, top_k=10)
        found_ids = {chunk_id for chunk_id, _ in results}

        # 3、4 是最新的两条，应该还在
        assert 3 in found_ids
        assert 4 in found_ids
        assert 0 not in found_ids

    def test_no_eviction_when_under_cap(self) -> None:
        """没超限不淘汰。"""
        index = VectorIndex(max_bytes=_vector_bytes(4) * 100)
        for i in range(5):
            index.add(i, [0.1] * 4)

        assert index.size == 5
        assert index.dropped == 0
        assert index.is_truncated is False

    def test_zero_max_bytes_means_unlimited(self) -> None:
        """上限为 0 表示不限制。"""
        index = VectorIndex(max_bytes=0)
        for i in range(50):
            index.add(i, [0.1] * 8)

        assert index.size == 50
        assert index.dropped == 0

    def test_cap_smaller_than_one_vector_clears_index(self) -> None:
        """上限连一条都装不下时清空索引 —— 向量路彻底不通，关键词路兜底。"""
        index = VectorIndex(max_bytes=1)
        index.add(1, [0.1] * 8)

        assert index.size == 0
        assert index.dropped == 1
        assert index.is_truncated is True

    def test_set_max_bytes_shrinks_immediately(self) -> None:
        """调小上限要**立刻**生效 —— 否则「改了配置但内存没降」是空话。"""
        index = VectorIndex(max_bytes=0)
        for i in range(10):
            index.add(i, [0.1] * 4)

        index.set_max_bytes(_vector_bytes(4) * 3)

        assert index.size == 3
        assert index.dropped == 7

    def test_set_max_bytes_to_zero_releases_pressure(self) -> None:
        """调成 0 解除限制 —— 但已有的淘汰计数保留（历史事实）。"""
        index = VectorIndex(max_bytes=_vector_bytes(4))
        for i in range(5):
            index.add(i, [0.1] * 4)

        # 上限只够放 1 条 → 先淘汰 4 条
        assert index.size == 1
        assert index.dropped == 4

        index.set_max_bytes(0)

        assert index.max_bytes == 0
        assert index.dropped == 4

    def test_dimension_mismatch_is_rejected(self) -> None:
        """维度不一致的向量不入索引 —— 混在一起算相似度毫无意义。"""
        index = VectorIndex()
        assert index.add(1, [0.1] * 8) is True
        assert index.add(2, [0.1] * 16) is False
        assert index.size == 1

    def test_empty_vector_is_rejected(self) -> None:
        """空向量不入索引。"""
        index = VectorIndex()
        assert index.add(1, []) is False
        assert index.size == 0

    def test_clear_resets_usage_but_keeps_dropped_history(self) -> None:
        """``clear`` 重置占用但保留淘汰历史 —— 历史事实不该被抹掉。"""
        index = VectorIndex(max_bytes=_vector_bytes(4))
        for i in range(5):
            index.add(i, [0.1] * 4)

        index.clear()

        assert index.size == 0
        assert index.used_bytes == 0
        assert index.dropped == 4

    def test_search_still_works_after_eviction(self) -> None:
        """淘汰后的索引仍能检索 —— 降级是「召回不全」不是「检索失败」。"""
        index = VectorIndex(max_bytes=_vector_bytes(4) * 2)
        for i in range(5):
            index.add(i, [float(i), 0.0, 0.0, 0.0])

        results = index.search([1.0, 0.0, 0.0, 0.0], top_k=5)

        assert results
        assert all(isinstance(score, float) for _, score in results)

    def test_vector_bytes_estimate_scales_with_dim(self) -> None:
        """占用估算随维度线性增长。"""
        assert _vector_bytes(768) == 768 * 32
        assert _vector_bytes(0) == 0


class TestVectorIndexConfigApplication:
    """配置驱动的上限（免重启生效）。"""

    @pytest.mark.parametrize(
        ("mb_value", "expected_bytes"),
        [
            (16, 16 * 1024 * 1024),
            (256, 256 * 1024 * 1024),
            (1, 1024 * 1024),
        ],
    )
    def test_mb_config_maps_to_bytes(self, mb_value: int, expected_bytes: int) -> None:
        """``vector_index_max_mb`` 换算成字节。"""
        from app.retrieval.service import RetrievalService

        service = RetrievalService(config_provider=_FakeConfigProvider({"vector_index_max_mb": mb_value}))
        applied = service.apply_index_limits()

        assert applied == expected_bytes
        assert service.vector_index_max_bytes == expected_bytes

    def test_missing_config_uses_default(self) -> None:
        """配置缺失时用默认值 256 MB。"""
        from app.retrieval.service import RetrievalService

        service = RetrievalService(config_provider=_FakeConfigProvider({}))
        applied = service.apply_index_limits()

        assert applied == DEFAULT_MAX_BYTES

    def test_limits_are_applied_to_the_live_index(self) -> None:
        """配置应用后，索引实例真的换了上限。"""
        from app.retrieval.service import RetrievalService

        service = RetrievalService(config_provider=_FakeConfigProvider({"vector_index_max_mb": 32}))
        service.apply_index_limits()

        assert service.vector_index_max_bytes == 32 * 1024 * 1024

    def test_truncation_flag_is_exposed(self) -> None:
        """截断标志被透出 —— 降级是「静默但可观测」的。"""
        from app.retrieval.service import RetrievalService

        service = RetrievalService(config_provider=_FakeConfigProvider({"vector_index_max_mb": 16}))
        assert service.vector_index_truncated is False


class _FakeConfigProvider:
    """假的配置提供方（只提供检索分组）。

    **为什么照抄 ``ConfigProvider.group`` 的签名**：检索服务只认
    ``group(name, force=)``。假实现若用别的接口名，测的就不是
    「配置能不能生效」而是「假对象能不能被调用」。
    """

    def __init__(self, values: dict[str, object]) -> None:
        self.values = values

    def group(self, name: str, *, force: bool = False) -> dict[str, object]:
        """返回配置分组。

        Args:
            name: 分组名。
            force: 是否强制刷新。

        Returns:
            配置字典。
        """
        if name == "retrieval":
            return dict(self.values)
        return {}

    def version(self, *, force: bool = False) -> str:
        """返回配置版本号。

        Args:
            force: 是否强制刷新。

        Returns:
            版本号。
        """
        return "test"
