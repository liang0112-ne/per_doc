"""审批闭环的测试。

覆盖的关键点：

- ``approval_id`` 作为**幂等键**（重复决策不重复执行）
- **深 diff**（编辑后批准能看出改了哪些字段）
- 超时自动拒绝
- 写模式：``auto`` 不拦、``manual`` 拦、``mixed`` 按白名单
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from app.approvals.repository import ApprovalStore
from app.approvals.store import (
    DECISION_APPROVE,
    DECISION_EDIT,
    DECISION_REJECT,
    ApprovalRecord,
    ApprovalStatus,
    diff_args,
    hash_args,
)
from app.approvals.sweeper import ApprovalSweeper
from app.middlewares.write_approval import (
    MODE_AUTO,
    MODE_MANUAL,
    MODE_MIXED,
    WriteApprovalMiddleware,
)
from app.tools.base import SideEffect
from app.tools.registry import ToolRegistry


class FakeStore:
    """内存版 store。"""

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
def approvals(store: FakeStore) -> ApprovalStore:
    """审批仓储。"""
    return ApprovalStore(store)


def _record(approval_id: str = "ap_1", **kwargs: Any) -> ApprovalRecord:
    """造一条审批单。

    Args:
        approval_id: 审批单号。
        **kwargs: 覆盖字段。

    Returns:
        审批单。
    """
    defaults: dict[str, Any] = {
        "approval_id": approval_id,
        "account": "alice",
        "tool": "create_document",
        "args": {"space": "api", "document_name": "测试"},
        "description": "创建文档",
    }
    defaults.update(kwargs)
    return ApprovalRecord(**defaults)


class TestHashAndDiff:
    """参数快照与深 diff。"""

    def test_hash_is_order_independent(self) -> None:
        """键顺序不同但哈希相同。"""
        assert hash_args({"a": 1, "b": 2}) == hash_args({"b": 2, "a": 1})

    def test_hash_differs_on_change(self) -> None:
        """内容变了哈希就变。"""
        assert hash_args({"a": 1}) != hash_args({"a": 2})

    def test_diff_reports_changed_field(self) -> None:
        """差异被逐项列出。"""
        changes = diff_args({"a": 1, "b": 2}, {"a": 1, "b": 3})
        assert changes == [{"field": "b", "before": 2, "after": 3}]

    def test_diff_detects_added_field(self) -> None:
        """新增字段被识别。"""
        changes = diff_args({"a": 1}, {"a": 1, "b": 2})
        assert changes[0]["field"] == "b"
        assert changes[0]["before"] is None

    def test_diff_is_recursive(self) -> None:
        """嵌套字典逐层比较。"""
        changes = diff_args({"cfg": {"x": 1, "y": 2}}, {"cfg": {"x": 1, "y": 9}})
        assert changes == [{"field": "y", "before": 2, "after": 9}]

    def test_diff_empty_when_identical(self) -> None:
        """相同则无差异。"""
        assert diff_args({"a": 1}, {"a": 1}) == []


class TestApprovalStore:
    """审批仓储。"""

    def test_save_and_get(self, approvals: ApprovalStore) -> None:
        """保存后能读回。"""
        approvals.save(_record())
        found = approvals.get("alice", "ap_1")
        assert found is not None
        assert found.tool == "create_document"

    def test_create_is_idempotent(self, approvals: ApprovalStore) -> None:
        """``create`` 遇到同号时不覆盖（防止丢掉已作出的决策）。"""
        approvals.create(_record())
        approvals.create(_record(args={"space": "other"}))
        found = approvals.get("alice", "ap_1")
        assert found is not None
        assert found.args["space"] == "api"

    def test_save_overwrites(self, approvals: ApprovalStore) -> None:
        """``save`` 总是覆盖（决策与状态变更要存得下去）。"""
        approvals.create(_record())
        approvals.save(_record(args={"space": "other"}))
        found = approvals.get("alice", "ap_1")
        assert found is not None
        assert found.args["space"] == "other"

    def test_account_isolation(self, approvals: ApprovalStore) -> None:
        """不同账号看不到对方的审批单。"""
        approvals.save(_record())
        assert approvals.get("bob", "ap_1") is None

    def test_decide_approve(self, approvals: ApprovalStore) -> None:
        """批准后状态变更为已批准。"""
        approvals.save(_record())
        record, changed = approvals.decide("alice", "ap_1", DECISION_APPROVE)
        assert changed is True
        assert record.status is ApprovalStatus.APPROVED

    def test_decide_is_idempotent(self, approvals: ApprovalStore) -> None:
        """重复决策不重复生效。"""
        approvals.save(_record())
        approvals.decide("alice", "ap_1", DECISION_APPROVE)
        record, changed = approvals.decide("alice", "ap_1", DECISION_APPROVE)
        assert changed is False
        assert record.status is ApprovalStatus.APPROVED

    def test_decide_reject(self, approvals: ApprovalStore) -> None:
        """拒绝后状态变更为已拒绝。"""
        approvals.save(_record())
        record, _ = approvals.decide("alice", "ap_1", DECISION_REJECT, message="不想要")
        assert record.status is ApprovalStatus.REJECTED
        assert record.message == "不想要"

    def test_decide_edit_keeps_both_versions(self, approvals: ApprovalStore) -> None:
        """编辑后批准保留原参数与新参数。"""
        approvals.save(_record())
        record, _ = approvals.decide(
            "alice",
            "ap_1",
            DECISION_EDIT,
            args={"space": "api", "document_name": "改名了"},
        )
        assert record.status is ApprovalStatus.APPROVED
        assert record.args["document_name"] == "测试"
        assert record.decided_args is not None
        assert record.decided_args["document_name"] == "改名了"

    def test_unknown_decision_is_rejected(self, approvals: ApprovalStore) -> None:
        """无法识别的决策按拒绝处理。"""
        approvals.save(_record())
        record, _ = approvals.decide("alice", "ap_1", "whatever")
        assert record.status is ApprovalStatus.REJECTED

    def test_mark_executed(self, approvals: ApprovalStore) -> None:
        """落库后标记为已执行。"""
        approvals.save(_record())
        approvals.decide("alice", "ap_1", DECISION_APPROVE)
        record = approvals.mark_executed("alice", "ap_1", {"document_id": 42})
        assert record is not None
        assert record.status is ApprovalStatus.EXECUTED
        assert record.result["document_id"] == 42

    def test_list_pending_only_pending(self, approvals: ApprovalStore) -> None:
        """待审列表只含未决策的。"""
        approvals.save(_record("ap_1"))
        approvals.save(_record("ap_2"))
        approvals.decide("alice", "ap_1", DECISION_APPROVE)
        pending = approvals.list_pending("alice")
        assert [item.approval_id for item in pending] == ["ap_2"]


class TestExpiry:
    """超时。"""

    def test_expired_record_is_marked(self, approvals: ApprovalStore) -> None:
        """超时的审批单被标记为过期。"""
        record = _record()
        record.expires_at = time.time() - 10
        approvals.save(record)
        updated = approvals.expire("alice", "ap_1")
        assert updated is not None
        assert updated.status is ApprovalStatus.EXPIRED

    def test_not_expired_stays_pending(self, approvals: ApprovalStore) -> None:
        """未超时的不会被标记。"""
        record = _record()
        record.expires_at = time.time() + 3600
        approvals.save(record)
        assert approvals.expire("alice", "ap_1") is None

    def test_sweeper_expires_stale(self, approvals: ApprovalStore) -> None:
        """清理器把过期单标为过期。"""
        record = _record()
        record.expires_at = time.time() - 10
        approvals.save(record)

        sweeper = ApprovalSweeper(approvals)
        sweeper.track("alice")
        assert sweeper.sweep_once() == 1

        found = approvals.get("alice", "ap_1")
        assert found is not None
        assert found.status is ApprovalStatus.EXPIRED

    def test_sweeper_keeps_fresh(self, approvals: ApprovalStore) -> None:
        """清理器不动未过期的单。"""
        record = _record()
        record.expires_at = time.time() + 3600
        approvals.save(record)

        sweeper = ApprovalSweeper(approvals)
        sweeper.track("alice")
        assert sweeper.sweep_once() == 0


class TestWriteApprovalMiddleware:
    """写审批中间件。"""

    @pytest.fixture
    def registry(self) -> ToolRegistry:
        """含读写工具的注册表。"""
        from langchain_core.tools import StructuredTool

        def _run(**kwargs: Any) -> str:
            """假工具。"""
            return "ok"

        reg = ToolRegistry()
        reg.register(
            StructuredTool.from_function(func=_run, name="search_chunks"),
            side_effect=SideEffect.READ,
        )
        reg.register(
            StructuredTool.from_function(func=_run, name="create_document"),
            side_effect=SideEffect.WRITE,
        )
        return reg

    def test_auto_mode_skips(self, registry: ToolRegistry) -> None:
        """auto 模式不拦。"""
        middleware = WriteApprovalMiddleware(
            approvals=ApprovalStore(FakeStore()),
            tools_registry=registry,
            write_mode=MODE_AUTO,
        )
        assert middleware.needs_approval("create_document") is False

    def test_manual_mode_blocks_write(self, registry: ToolRegistry) -> None:
        """manual 模式拦写工具。"""
        middleware = WriteApprovalMiddleware(
            approvals=ApprovalStore(FakeStore()),
            tools_registry=registry,
            write_mode=MODE_MANUAL,
        )
        assert middleware.needs_approval("create_document") is True

    def test_manual_mode_allows_read(self, registry: ToolRegistry) -> None:
        """manual 模式放行只读工具。"""
        middleware = WriteApprovalMiddleware(
            approvals=ApprovalStore(FakeStore()),
            tools_registry=registry,
            write_mode=MODE_MANUAL,
        )
        assert middleware.needs_approval("search_chunks") is False

    def test_mixed_mode_whitelist(self, registry: ToolRegistry) -> None:
        """mixed 模式按白名单放行。"""
        middleware = WriteApprovalMiddleware(
            approvals=ApprovalStore(FakeStore()),
            tools_registry=registry,
            write_mode=MODE_MIXED,
            auto_tools=["create_document"],
        )
        assert middleware.needs_approval("create_document") is False

    def test_missing_registry_is_conservative(self) -> None:
        """没有注册表信息时按「需要审批」处理。"""
        middleware = WriteApprovalMiddleware(
            approvals=ApprovalStore(FakeStore()),
            write_mode=MODE_MANUAL,
        )
        assert middleware.needs_approval("anything") is True
