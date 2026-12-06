"""M6：SSE 契约补齐的测试（审批事件 / 路由透出 / 用量）。

**为什么这组测试重要**：M3–M5 期间，``approval_required`` 事件
**从来没有真正发出过** —— 中间件把审批单存了，但没有任何通路
把它推给前端。结果是：前端的审批卡片是**死代码**，
写操作挂起后用户永远看不到卡片。

这类故障的特征是「**每一段单独看都对**」：

```text
中间件：把审批单落库了      ✅
仓储：  能读回审批单        ✅
接口：  GET /approvals 有数据 ✅
前端：  有审批卡片组件      ✅
      —— 但中间那一段「推送」不存在
```

因此这里的测试**必须端到端**：
从「中间件挂起审批」一路走到「SSE 帧里有 approval_required」。

**同一组测试还守住另外两条契约**：

| 契约 | 为什么必须有 |
|---|---|
| 路由判定透出 | 前端要显示「这轮由谁接的、为什么」（方案 §7.2） |
| token 用量采集 | 成本与配额的唯一依据 |
"""

from __future__ import annotations

import json
import time
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from app.approvals.payload import (
    ACTION_LABELS,
    DESTRUCTIVE_ACTIONS,
    build_approval_payload,
    describe_write_action,
)
from app.approvals.store import ApprovalRecord
from app.graph.streaming import (
    EVENT_APPROVAL,
    EVENT_ROUTING,
    EVENT_USAGE,
    StreamTranslator,
)
from app.middlewares.observability import ObservabilityMiddleware, UsageAccumulator
from app.middlewares.write_approval import WriteApprovalMiddleware


class _Value:
    """带 ``value`` 属性的包装（仓储读的是 ``entry.value``）。"""

    def __init__(self, value: dict[str, Any]) -> None:
        self.value = value


class _SearchableStore:
    """假的持久化后端：与真实 store 的契约一致。

    **为什么要包一层 ``_Value``**：``ApprovalStore.get`` 读的是
    ``getattr(raw, "value", None)`` —— 真实 store 返回的是带 ``value``
    属性的条目对象，不是裸字典。假实现必须**照抄这个契约**，
    否则测的是「假 store 的行为」而不是「仓储的行为」。
    """

    def __init__(self) -> None:
        self.items: dict[tuple[str, ...], dict[str, dict[str, Any]]] = {}

    def get(self, namespace: tuple[str, ...], key: str) -> Any:
        value = self.items.get(namespace, {}).get(key)
        return _Value(value) if value is not None else None

    def put(self, namespace: tuple[str, ...], key: str, value: dict[str, Any]) -> None:
        self.items.setdefault(namespace, {})[key] = value

    def search(self, namespace: tuple[str, ...], limit: int = 100) -> list[Any]:
        return [_Value(item) for item in self.items.get(namespace, {}).values()]

    def delete(self, namespace: tuple[str, ...], key: str) -> None:
        self.items.get(namespace, {}).pop(key, None)


class TestApprovalPayload:
    """审批载荷构造。"""

    def test_payload_has_preview_and_label(self) -> None:
        """载荷带人话预览与操作名。"""
        record = ApprovalRecord(
            approval_id="ap_1",
            account="alice",
            tool="create_document",
            args={"document_name": "部署手册", "markdown": "正文"},
        )

        payload = build_approval_payload(record)

        assert payload["request_id"] == "ap_1"
        assert payload["action_label"] == ACTION_LABELS["create_document"]
        assert "部署手册" in payload["preview"]
        assert payload["destructive"] is False

    def test_destructive_actions_are_flagged(self) -> None:
        """破坏性操作被标出来。"""
        record = ApprovalRecord(
            approval_id="ap_2",
            account="alice",
            tool="delete_document",
            args={"document_id": 7},
        )

        payload = build_approval_payload(record)

        assert payload["destructive"] is True
        assert record.tool in DESTRUCTIVE_ACTIONS

    def test_args_are_preserved(self) -> None:
        """原始参数原样保留 —— 用户要能「改参数」。"""
        record = ApprovalRecord(
            approval_id="ap_3",
            account="alice",
            tool="update_document",
            args={"document_id": 7, "markdown": "新正文"},
        )

        payload = build_approval_payload(record)

        assert payload["args"]["markdown"] == "新正文"

    def test_string_document_id_is_accepted(self) -> None:
        """模型把 id 输出成字符串时也能渲染出目标。"""
        record = ApprovalRecord(
            approval_id="ap_4",
            account="alice",
            tool="rename_document",
            args={"document_id": "42", "document_name": "新名"},
        )

        payload = build_approval_payload(record)

        assert "新名" in payload["preview"]

    def test_unknown_tool_has_empty_preview(self) -> None:
        """不认识的工具名不编造描述。"""
        record = ApprovalRecord(
            approval_id="ap_5",
            account="alice",
            tool="some_unknown_tool",
            args={"x": 1},
        )

        payload = build_approval_payload(record)

        assert payload["preview"] == ""
        assert payload["action_label"] == "some_unknown_tool"

    def test_long_markdown_is_clipped(self) -> None:
        """超长正文被裁剪 —— 预览不是全文。"""
        record = ApprovalRecord(
            approval_id="ap_6",
            account="alice",
            tool="append_section",
            args={"document_id": 1, "markdown": "很长" * 500},
        )

        payload = build_approval_payload(record)

        assert len(payload["preview"]) < 400
        assert payload["preview"].endswith("…")

    def test_describe_write_action_handles_missing_name(self) -> None:
        """没有文档名时退回 id。"""
        text = describe_write_action("delete_document", {"document_id": 9})
        assert "id=9" in text


class TestApprovalEventEmission:
    """审批事件真的发出去了。"""

    def _middleware(self) -> WriteApprovalMiddleware:
        """构造一个写审批中间件。"""
        from app.approvals.repository import ApprovalStore

        return WriteApprovalMiddleware(
            approvals=ApprovalStore(_SearchableStore()),
            write_mode="manual",
            account="alice",
            conversation_id="c-1",
        )

    def test_pending_approval_is_written_into_state(self) -> None:
        """挂起后 ``after_agent`` 把审批单写进 state。"""
        from app.approvals.repository import ApprovalStore

        store = _SearchableStore()
        middleware = WriteApprovalMiddleware(
            approvals=ApprovalStore(store),
            write_mode="manual",
            account="alice",
            conversation_id="c-1",
        )

        # 模拟中间件内部的挂起逻辑
        record = ApprovalRecord(
            approval_id="ap_x",
            account="alice",
            conversation_id="c-1",
            tool="create_document",
            args={"document_name": "新文档", "markdown": "正文"},
            expires_at=time.time() + 3600,
        )
        middleware.approvals.create(record)
        middleware._pending.append("ap_x")  # noqa: SLF001

        update = middleware.after_agent({}, None)  # type: ignore[arg-type]

        assert update is not None
        assert len(update["pending_approvals"]) == 1
        assert update["pending_approvals"][0]["request_id"] == "ap_x"

    def test_no_pending_approval_returns_none(self) -> None:
        """没有挂起时不产生状态更新。"""
        middleware = self._middleware()
        assert middleware.after_agent({}, None) is None  # type: ignore[arg-type]

    def test_translator_emits_approval_event(self) -> None:
        """state 里的审批单被翻译成 ``approval_required`` 事件。"""
        translator = StreamTranslator()

        frame = translator._translate_update(  # noqa: SLF001
            {
                "WriteApprovalMiddleware.after_agent": {
                    "pending_approvals": [
                        {
                            "request_id": "ap_1",
                            "tool": "create_document",
                            "args": {"document_name": "文档"},
                            "preview": "新建文档 《文档》",
                        }
                    ]
                }
            }
        )

        assert f"event: {EVENT_APPROVAL}" in frame
        data = json.loads(frame.split("data: ", 1)[1].strip())
        assert data["request_id"] == "ap_1"
        assert data["preview"] == "新建文档 《文档》"

    def test_translator_skips_empty_approvals(self) -> None:
        """空列表不产生事件。"""
        translator = StreamTranslator()
        frame = translator._translate_update(  # noqa: SLF001
            {"WriteApprovalMiddleware.after_agent": {"pending_approvals": []}}
        )
        assert frame == ""

    def test_translator_skips_non_dict_approval(self) -> None:
        """非字典条目被跳过，不产生半截事件。"""
        translator = StreamTranslator()
        frame = translator._translate_update(  # noqa: SLF001
            {"WriteApprovalMiddleware.after_agent": {"pending_approvals": ["坏数据"]}}
        )
        assert frame == ""


class TestRoutingEvent:
    """路由判定透出。"""

    def test_routing_is_written_into_state(self) -> None:
        """``before_agent`` 把路由信息写进 state。"""
        middleware = ObservabilityMiddleware(
            agent_name="kb_qa",
            routing_reason="命中规则：查、找",
        )

        update = middleware.before_agent({}, None)  # type: ignore[arg-type]

        assert update is not None
        assert update["agent_name"] == "kb_qa"
        assert update["routing_reason"] == "命中规则：查、找"

    def test_translator_emits_routing_event(self) -> None:
        """路由信息被翻译成 ``routing`` 事件。"""
        translator = StreamTranslator()

        frame = translator._translate_update(  # noqa: SLF001
            {
                "ObservabilityMiddleware.before_agent": {
                    "agent_name": "doc_curation",
                    "routing_reason": "命中规则：整理",
                }
            }
        )

        assert f"event: {EVENT_ROUTING}" in frame
        data = json.loads(frame.split("data: ", 1)[1].strip())
        assert data["agent"] == "doc_curation"

    def test_no_routing_means_no_event(self) -> None:
        """没有路由信息时不发事件。"""
        translator = StreamTranslator()
        frame = translator._translate_update(  # noqa: SLF001
            {"ObservabilityMiddleware.before_agent": {}}
        )
        assert frame == ""


class TestUsageCollection:
    """token 用量采集。"""

    def test_accumulator_sums_tokens(self) -> None:
        """多次调用的 token 累加。"""
        accumulator = UsageAccumulator()

        accumulator.add({"input_tokens": 100, "output_tokens": 20})
        accumulator.add({"input_tokens": 50, "output_tokens": 10})

        payload = accumulator.to_dict()
        assert payload["input_tokens"] == 150
        assert payload["output_tokens"] == 30
        assert payload["total_tokens"] == 180
        assert payload["calls"] == 2
        assert payload["estimated"] is False

    def test_missing_usage_is_marked_estimated(self) -> None:
        """端点不返回 usage 时标记为估算。"""
        accumulator = UsageAccumulator()

        accumulator.add(None)

        payload = accumulator.to_dict()
        assert payload["estimated"] is True
        assert payload["calls"] == 1

    def test_openai_style_keys_are_accepted(self) -> None:
        """``prompt_tokens`` / ``completion_tokens`` 也能解析。"""
        accumulator = UsageAccumulator()

        accumulator.add({"prompt_tokens": 30, "completion_tokens": 7})

        payload = accumulator.to_dict()
        assert payload["input_tokens"] == 30
        assert payload["output_tokens"] == 7

    def test_middleware_collects_from_messages(self) -> None:
        """中间件从消息里采集用量。"""
        middleware = ObservabilityMiddleware()

        state = {
            "messages": [
                HumanMessage(content="问题"),
                AIMessage(
                    content="回答",
                    usage_metadata={
                        "input_tokens": 12,
                        "output_tokens": 5,
                        "total_tokens": 17,
                    },
                ),
            ]
        }

        middleware.after_model(state, None)  # type: ignore[arg-type]
        update = middleware.after_agent(state, None)  # type: ignore[arg-type]

        assert update is not None
        assert update["usage"]["input_tokens"] == 12
        assert update["usage"]["output_tokens"] == 5

    def test_translator_emits_usage_event(self) -> None:
        """用量被翻译成 ``usage`` 事件。"""
        translator = StreamTranslator()

        frame = translator._translate_update(  # noqa: SLF001
            {
                "ObservabilityMiddleware.after_agent": {
                    "usage": {"input_tokens": 10, "output_tokens": 3, "total_tokens": 13}
                }
            }
        )

        assert f"event: {EVENT_USAGE}" in frame
        data = json.loads(frame.split("data: ", 1)[1].strip())
        assert data["total_tokens"] == 13

    def test_no_usage_means_no_event(self) -> None:
        """没有用量时不发事件。"""
        translator = StreamTranslator()
        frame = translator._translate_update(  # noqa: SLF001
            {"ObservabilityMiddleware.after_agent": {"usage": {}}}
        )
        assert frame == ""
