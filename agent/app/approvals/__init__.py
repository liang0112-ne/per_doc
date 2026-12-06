"""审批闭环：数据、仓储、挂起与超时清理。

**流程**：

```text
模型调用写工具
   ↓ WriteApprovalMiddleware 拦截
落库审批单（先落库，再挂起 —— 保证「要么有卡片，要么没挂起」）
   ↓
前端收到审批卡片 → 用户决策
   ↓
POST /agent/approvals → 记录决策 → 执行落库 → 标记已执行
```

**幂等保证**：同一审批单重复提交只执行一次
（``decide`` 在终态时返回 ``changed=False``）。
"""

from __future__ import annotations

from app.approvals.diff import build_diff, format_value, label_for
from app.approvals.repository import ApprovalStore
from app.approvals.store import (
    DECISION_APPROVE,
    DECISION_EDIT,
    DECISION_REJECT,
    VALID_DECISIONS,
    ApprovalRecord,
    ApprovalStatus,
    diff_args,
    hash_args,
)
from app.approvals.sweeper import ApprovalSweeper

__all__ = [
    "DECISION_APPROVE",
    "DECISION_EDIT",
    "DECISION_REJECT",
    "VALID_DECISIONS",
    "ApprovalRecord",
    "ApprovalStatus",
    "ApprovalStore",
    "ApprovalSweeper",
    "build_diff",
    "diff_args",
    "format_value",
    "hash_args",
    "label_for",
]
