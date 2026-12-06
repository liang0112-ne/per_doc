"""审批单的数据结构与存储。

**审批要解决什么**：写操作会改数据，而模型可能改错。
审批让**人在落库前看一眼**。

**三个关键设计**（借鉴 ERP-AGENT）：

1. **``approval_id`` 是幂等键**：同一审批重复提交只执行一次。
   理由：前端可能重试、网络可能重复送达，
   而写操作**不可重入**（重复落库会写两遍）。

2. **参数快照 + 深 diff**：用户「编辑后批准」时，
   前端要展示 before/after 的差异，而不是静默替换。
   静默替换会让用户「批准的不是我看到的东西」。

3. **TTL 自动过期**：挂起太久的审批自动拒绝。
   理由：审批队列堆积会让文档库里出现「待确认」的僵尸状态。

**存储为什么用 LangGraph 的 store**：审批单需要**跨进程重启存活**
（用户可能明天才来批准），而且要按账号隔离。
store 的命名空间正好提供隔离（``("approvals", account)``）。
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

logger = logging.getLogger(__name__)

# 决策取值
DECISION_APPROVE = "approve"
DECISION_EDIT = "edit"
DECISION_REJECT = "reject"

VALID_DECISIONS: tuple[str, ...] = (DECISION_APPROVE, DECISION_EDIT, DECISION_REJECT)


class ApprovalStatus(StrEnum):
    """审批状态。

    **为什么用 ``StrEnum``**：成员本身就是字符串，
    ``str(ApprovalStatus.PENDING) == "pending"`` —— 不需要额外的 ``__str__`` 覆写。

    Attributes:
        PENDING: 待决策。
        APPROVED: 已批准（可含编辑后的参数）。
        REJECTED: 已拒绝。
        EXPIRED: 超时自动拒绝。
        EXECUTED: 已执行落库。
        FAILED: 落库失败。
    """

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    EXECUTED = "executed"
    FAILED = "failed"

    @property
    def is_final(self) -> bool:
        """是否已是终态（不再需要决策）。"""
        return self is not ApprovalStatus.PENDING


@dataclass
class ApprovalRecord:
    """一条审批单。

    Attributes:
        approval_id: 审批单号（幂等键）。
        account: 发起者账号。
        conversation_id: 会话标识。
        thread_id: 图线程标识。
        tool: 工具名。
        args: 参数快照（模型原始请求）。
        description: 面向人的说明。
        write_mode: 发起时的写模式。
        status: 当前状态。
        created_at: 创建时间戳。
        expires_at: 过期时间戳。
        decided_at: 决策时间戳。
        decision: 决策类型。
        decided_args: 用户编辑后的参数。
        message: 驳回理由或失败原因。
        result: 落库结果。
    """

    approval_id: str
    account: str
    conversation_id: str = ""
    thread_id: str = ""
    tool: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    description: str = ""
    write_mode: str = "manual"
    status: ApprovalStatus = ApprovalStatus.PENDING
    created_at: float = field(default_factory=time.time)
    expires_at: float = 0.0
    decided_at: float = 0.0
    decision: str = ""
    decided_args: dict[str, Any] | None = None
    message: str = ""
    result: dict[str, Any] = field(default_factory=dict)

    def is_expired(self, now: float | None = None) -> bool:
        """是否已过期。

        Args:
            now: 判断时刻；为空时取当前时间。

        Returns:
            是否过期。
        """
        if self.expires_at <= 0:
            return False
        return (now or time.time()) >= self.expires_at

    def remaining_seconds(self, now: float | None = None) -> int:
        """剩余秒数。

        Args:
            now: 判断时刻。

        Returns:
            剩余秒数；已过期时为 0。
        """
        if self.expires_at <= 0:
            return 0
        remaining = self.expires_at - (now or time.time())
        return max(0, int(remaining))

    def args_hash(self) -> str:
        """参数快照的哈希（用于深 diff 与幂等校验）。

        Returns:
            十六进制摘要。
        """
        return hash_args(self.args)

    def to_dict(self) -> dict[str, Any]:
        """转成可 JSON 序列化的字典。

        Returns:
            字典。
        """
        return {
            "approval_id": self.approval_id,
            "account": self.account,
            "conversation_id": self.conversation_id,
            "thread_id": self.thread_id,
            "tool": self.tool,
            "args": dict(self.args),
            "args_hash": self.args_hash(),
            "description": self.description,
            "write_mode": self.write_mode,
            "status": self.status.value,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "decided_at": self.decided_at,
            "decision": self.decision,
            "decided_args": self.decided_args,
            "message": self.message,
            "result": dict(self.result),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ApprovalRecord | None:
        """从字典构造审批单。

        Args:
            payload: 字典。

        Returns:
            审批单；缺关键字段时返回 ``None``。
        """
        if not isinstance(payload, dict):
            return None
        approval_id = str(payload.get("approval_id", ""))
        if not approval_id:
            return None
        try:
            status = ApprovalStatus(str(payload.get("status", "pending")))
        except ValueError:
            status = ApprovalStatus.PENDING
        return cls(
            approval_id=approval_id,
            account=str(payload.get("account", "")),
            conversation_id=str(payload.get("conversation_id", "")),
            thread_id=str(payload.get("thread_id", "")),
            tool=str(payload.get("tool", "")),
            args=dict(payload.get("args", {}) or {}),
            description=str(payload.get("description", "")),
            write_mode=str(payload.get("write_mode", "manual")),
            status=status,
            created_at=float(payload.get("created_at", 0.0) or 0.0),
            expires_at=float(payload.get("expires_at", 0.0) or 0.0),
            decided_at=float(payload.get("decided_at", 0.0) or 0.0),
            decision=str(payload.get("decision", "")),
            decided_args=payload.get("decided_args"),
            message=str(payload.get("message", "")),
            result=dict(payload.get("result", {}) or {}),
        )


def hash_args(args: dict[str, Any]) -> str:
    """计算参数快照的哈希。

    **为什么要排序后再序列化**：同样的参数，键的顺序不同，
    序列化结果就不同 —— 哈希会不同，深 diff 会误判成「参数变了」。

    Args:
        args: 参数字典。

    Returns:
        十六进制摘要。
    """
    payload = json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def diff_args(
    before: dict[str, Any],
    after: dict[str, Any],
) -> list[dict[str, Any]]:
    """深比较两组参数，返回差异明细。

    **为什么要深 diff 而不是整体替换**：用户「编辑后批准」时，
    整体替换会让用户「批准的不是我看到的东西」。
    逐项展示差异，用户能看清到底改了什么。

    Args:
        before: 原参数。
        after: 修改后的参数。

    Returns:
        差异列表；每项含 ``field`` / ``before`` / ``after``。
    """
    changes: list[dict[str, Any]] = []

    for key in sorted(set(before) | set(after)):
        old = before.get(key)
        new = after.get(key)
        if old == new:
            continue
        if isinstance(old, dict) and isinstance(new, dict):
            changes.extend(diff_args(old, new))
            continue
        changes.append({"field": key, "before": old, "after": new})

    return changes


__all__ = [
    "DECISION_APPROVE",
    "DECISION_EDIT",
    "DECISION_REJECT",
    "VALID_DECISIONS",
    "ApprovalRecord",
    "ApprovalStatus",
    "diff_args",
    "hash_args",
]
