"""agent 侧的业务接口契约（请求 / 响应）。

**与 per_doc 侧契约的关系**：per_doc 的代理层会把用户的请求**原样转发**给 agent，
因此两侧的字段名必须一致 —— per_doc 侧的 ``backend/app/schemas/agent_proxy.py``
是同一份契约的镜像。改动本文件时必须同步改那一份。

**为什么不复用 per_doc 侧的 Pydantic 模型**：那会让 per_doc 后端
import agent 服务的包 —— 直接违反规则 A1（两侧独立进程、独立依赖）。
跨进程契约只能靠**约定**，不能靠代码共享。

**为什么 ``account`` 由 per_doc 决定**：规则 A10 —— 写模式是权限的一部分，
裁决权在 per_doc 侧。agent 侧只按传下来的账号执行，不自己判断「你是谁」。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

# 与 per_doc 侧一致的写模式取值
VALID_WRITE_MODES: tuple[str, ...] = ("auto", "manual", "mixed")

# 与 per_doc 侧一致的决策取值
VALID_DECISIONS: tuple[str, ...] = ("approve", "edit", "reject")


class ChatRequest(BaseModel):
    """一次对话请求。

    Attributes:
        conversation_id: 会话标识 —— 多轮记忆的锚点。
        message: 用户提问原文。
        agent: 智能体名；为空时由路由层判定。
        account: 调用者账号 —— 会话隔离用（账号 + conversation_id 组成 thread）。
        space: 限定的文档库标识。
        write_mode: 单次请求的写模式覆盖；为空表示不覆盖。
    """

    conversation_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=8000)
    agent: str | None = Field(default=None, max_length=64)
    account: str = Field(default="guest", min_length=1, max_length=64)
    space: str | None = Field(default=None, max_length=64)
    write_mode: str | None = Field(default=None, max_length=16)


class AgentSummary(BaseModel):
    """智能体清单条目。

    **契约对齐**：与前端 ``frontend/src/api/types.ts`` 的
    ``AgentSummaryOut`` 一致。

    Attributes:
        name: 智能体名。
        description: 面向人的描述（切换入口上展示）。
        version: 版本号。
        capabilities: 能力列表（``read`` / ``write`` / ``web``）——
            前端据此提示「这个智能体会改文档」。
        write_mode: 写模式默认（``auto`` / ``manual`` / ``mixed``）。
    """

    name: str
    description: str = ""
    version: str = "0.1.0"
    capabilities: list[str] = Field(default_factory=list)
    write_mode: str = "manual"


class ApprovalDecision(BaseModel):
    """一条审批决策。

    Attributes:
        request_id: 审批单号。
        decision: 决策类型。
        args: 修改后的参数；仅 ``edit`` 需要。
        message: 驳回理由。
    """

    request_id: str = Field(min_length=1, max_length=64)
    decision: str = Field(min_length=1, max_length=16)
    args: dict[str, Any] | None = None
    message: str = Field(default="", max_length=500)


class ApprovalSubmit(BaseModel):
    """提交审批决策的请求。

    Attributes:
        conversation_id: 会话标识。
        account: 调用者账号。
        decisions: 决策列表。
    """

    conversation_id: str = Field(min_length=1, max_length=128)
    account: str = Field(default="guest", min_length=1, max_length=64)
    decisions: list[ApprovalDecision] = Field(min_length=1)


class ApprovalOut(BaseModel):
    """审批单展示载荷。

    **契约对齐**：字段名与前端 ``frontend/src/api/types.ts`` 的
    ``AgentApprovalOut`` 一致 —— 跨进程契约，两端必须一致。

    Attributes:
        request_id: 审批单号。
        tool: 工具名。
        args: 参数快照。
        description: 面向人的说明。
        preview: 面向人的操作摘要（改哪个文档、改成什么）。
        action_label: 操作的人话名称（如「新建文档」）。
        destructive: 是否是破坏性操作（前端要额外醒目提示）。
        write_mode: 写模式。
        expires_at: 过期时间戳。
        remaining_seconds: 剩余秒数。
        changed: 本次提交是否真的改变了状态（幂等判定用）。
        diff: **已记录**的参数差异（逐字段 before/after）——
            只有「编辑后批准」才有内容。
        decided_args: 用户编辑后的参数；未编辑时为 ``None``。
        decision: 决策类型（``approve`` / ``edit`` / ``reject``）；未决策时为空串。
        conversation_id: 发起该审批的会话标识 —— 提交决策时必须带上它，
            否则 per_doc 侧的会话关联会断掉。
    """

    request_id: str
    tool: str = ""
    args: dict[str, Any] = Field(default_factory=dict)
    description: str = ""
    preview: str = ""
    action_label: str = ""
    destructive: bool = False
    write_mode: str = ""
    expires_at: float = 0.0
    remaining_seconds: int = 0
    changed: bool = True
    result: dict[str, Any] | None = None
    diff: list[dict[str, Any]] = Field(default_factory=list)
    decided_args: dict[str, Any] | None = None
    decision: str = ""
    conversation_id: str = ""


__all__ = [
    "VALID_DECISIONS",
    "VALID_WRITE_MODES",
    "AgentSummary",
    "ApprovalDecision",
    "ApprovalOut",
    "ApprovalSubmit",
    "ChatRequest",
]
