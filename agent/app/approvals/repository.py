"""审批单仓储：读写与状态流转。

**为什么仓储与存储分离**：``store.py`` 定义**数据与纯函数**（哈希、深 diff），
本模块定义**状态流转规则**。分开的理由是状态流转有分支、有终态判定 ——
混进数据类会让「什么是数据」和「什么能改变它」纠缠不清。

**幂等保证**：``save`` 用「先查后写」避免重复创建同号审批单；
``decide`` 在状态已是终态时**拒绝再次决策**并返回原记录 ——
这是幂等的关键：重复提交同一个决策不报错、也不重复执行。
"""

from __future__ import annotations

import logging
import time
from typing import Any

from app.approvals.store import (
    DECISION_APPROVE,
    DECISION_EDIT,
    DECISION_REJECT,
    ApprovalRecord,
    ApprovalStatus,
)
from app.memory import namespaces as ns

logger = logging.getLogger(__name__)


class ApprovalStore:
    """审批单仓储。

    Attributes:
        store: 持久化后端。
    """

    def __init__(self, store: Any) -> None:
        """初始化仓储。

        Args:
            store: 持久化后端（需实现 ``get`` / ``put`` / ``search`` / ``delete``）。
        """
        self._store = store

    def namespace(self, account: str) -> tuple[str, ...]:
        """取某账号的审批命名空间。

        Args:
            account: 账号。

        Returns:
            命名空间元组。
        """
        return ns.approvals_ns(account)

    # ---------- 读写 ----------

    def get(self, account: str, approval_id: str) -> ApprovalRecord | None:
        """按号取审批单。

        Args:
            account: 账号。
            approval_id: 审批单号。

        Returns:
            审批单；不存在时返回 ``None``。
        """
        if not approval_id:
            return None
        try:
            raw = self._store.get(self.namespace(account), approval_id)
        except Exception:  # noqa: BLE001
            logger.warning("读取审批单失败 (id=%s)", approval_id, exc_info=True)
            return None
        value = getattr(raw, "value", None)
        if not isinstance(value, dict):
            return None
        return ApprovalRecord.from_dict(value)

    def create(self, record: ApprovalRecord) -> ApprovalRecord:
        """创建审批单（**同号已存在时不覆盖**）。

        **为什么「创建」与「更新」要分开**：挂起审批时用 ``create`` ——
        同号已存在说明这个审批已经存在了，覆盖它会丢掉已作出的决策，
        让「用户已经拒绝了但又被重新挂起」。

        而决策与执行结果需要**覆盖**已有记录，用 ``save``（upsert）。

        Args:
            record: 审批单。

        Returns:
            实际存在的审批单（已存在时返回原记录）。
        """
        existing = self.get(record.account, record.approval_id)
        if existing is not None:
            return existing
        try:
            self._store.put(
                self.namespace(record.account),
                record.approval_id,
                record.to_dict(),
            )
        except Exception:  # noqa: BLE001
            logger.warning("保存审批单失败 (id=%s)", record.approval_id, exc_info=True)
        return record

    def save(self, record: ApprovalRecord) -> ApprovalRecord:
        """更新审批单（**总是覆盖**）。

        **为什么需要覆盖**：决策、过期标记、执行结果都是在已有记录上
        修改状态 —— 不覆盖的话这些变更永远存不下去。

        Args:
            record: 审批单。

        Returns:
            传入的审批单。
        """
        try:
            self._store.put(
                self.namespace(record.account),
                record.approval_id,
                record.to_dict(),
            )
        except Exception:  # noqa: BLE001
            logger.warning("更新审批单失败 (id=%s)", record.approval_id, exc_info=True)
        return record

    def list_pending(self, account: str, *, limit: int = 100) -> list[ApprovalRecord]:
        """列出待决策的审批单。

        Args:
            account: 账号。
            limit: 返回条数上限。

        Returns:
            审批单列表（新到旧）。
        """
        try:
            raw = self._store.search(self.namespace(account), limit=limit)
        except TypeError:
            try:
                raw = self._store.search(self.namespace(account))
            except Exception:  # noqa: BLE001
                return []
        except Exception:  # noqa: BLE001
            return []

        records: list[ApprovalRecord] = []
        for entry in raw or []:
            value = getattr(entry, "value", None)
            if not isinstance(value, dict):
                continue
            record = ApprovalRecord.from_dict(value)
            if record is not None and record.status is ApprovalStatus.PENDING:
                records.append(record)
        records.sort(key=lambda item: item.created_at, reverse=True)
        return records

    def list_all(self, account: str, *, limit: int = 200) -> list[ApprovalRecord]:
        """列出该账号的全部审批单（含已决策的）。

        Args:
            account: 账号。
            limit: 返回条数上限。

        Returns:
            审批单列表（新到旧）。
        """
        try:
            raw = self._store.search(self.namespace(account), limit=limit)
        except TypeError:
            try:
                raw = self._store.search(self.namespace(account))
            except Exception:  # noqa: BLE001
                return []
        except Exception:  # noqa: BLE001
            return []

        records: list[ApprovalRecord] = []
        for entry in raw or []:
            value = getattr(entry, "value", None)
            if not isinstance(value, dict):
                continue
            record = ApprovalRecord.from_dict(value)
            if record is not None:
                records.append(record)
        records.sort(key=lambda item: item.created_at, reverse=True)
        return records

    def delete(self, account: str, approval_id: str) -> None:
        """删除审批单。

        Args:
            account: 账号。
            approval_id: 审批单号。
        """
        try:
            self._store.delete(self.namespace(account), approval_id)
        except Exception:  # noqa: BLE001
            logger.warning("删除审批单失败 (id=%s)", approval_id, exc_info=True)

    # ---------- 状态流转 ----------

    def decide(
        self,
        account: str,
        approval_id: str,
        decision: str,
        *,
        args: dict[str, Any] | None = None,
        message: str = "",
    ) -> tuple[ApprovalRecord, bool]:
        """记录一次决策。

        **幂等**：已是终态时**返回原记录且 ``changed=False``** ——
        重复提交同一决策不报错、不重复执行。

        Args:
            account: 账号。
            approval_id: 审批单号。
            decision: 决策类型（``approve`` / ``edit`` / ``reject``）。
            args: 用户编辑后的参数（仅 ``edit`` 需要）。
            message: 驳回理由。

        Returns:
            ``(审批单, 是否发生状态变化)``。
        """
        record = self.get(account, approval_id)
        if record is None:
            return ApprovalRecord(approval_id=approval_id, account=account), False
        if record.status.is_final:
            return record, False

        normalized = str(decision or "").strip().lower()
        record.decision = normalized
        record.decided_at = time.time()
        record.message = message or ""

        if normalized == DECISION_REJECT:
            record.status = ApprovalStatus.REJECTED
        elif normalized in (DECISION_APPROVE, DECISION_EDIT):
            record.status = ApprovalStatus.APPROVED
            if normalized == DECISION_EDIT and args is not None:
                record.decided_args = dict(args)
        else:
            record.status = ApprovalStatus.REJECTED
            record.message = record.message or "无法识别的决策，已按拒绝处理"

        self.save(record)
        return record, True
    def mark_executed(
        self,
        account: str,
        approval_id: str,
        result: dict[str, Any],
        *,
        success: bool = True,
    ) -> ApprovalRecord | None:
        """标记审批单已执行。

        Args:
            account: 账号。
            approval_id: 审批单号。
            result: 执行结果。
            success: 是否成功。

        Returns:
            更新后的审批单；找不到时返回 ``None``。
        """
        record = self.get(account, approval_id)
        if record is None:
            return None
        record.status = ApprovalStatus.EXECUTED if success else ApprovalStatus.FAILED
        record.result = dict(result)
        self.save(record)
        return record

    def expire(self, account: str, approval_id: str) -> ApprovalRecord | None:
        """把超时未决的审批单标记为过期。

        Args:
            account: 账号。
            approval_id: 审批单号。

        Returns:
            更新后的审批单；找不到或已终态时返回 ``None``。
        """
        record = self.get(account, approval_id)
        if record is None or record.status.is_final:
            return None
        if not record.is_expired():
            return None
        record.status = ApprovalStatus.EXPIRED
        record.message = record.message or "审批超时，已自动拒绝"
        record.decided_at = time.time()
        self.save(record)
        return record


__all__ = ["ApprovalStore"]
