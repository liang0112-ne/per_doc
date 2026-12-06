"""智能体代理层的对外数据契约（面向前端）。

**与 agent 侧契约的关系**：这是**镜像**——字段名必须与
agent 侧的 ``agent/app/api/schemas.py`` 一致，因为代理层是**原样转发**。
两侧任何一边改字段名，另一边都必须同步改，否则请求会在中间层静默丢字段。

**为什么不复用 agent 侧的 Pydantic 模型**：那会让 per_doc 后端
import agent 服务的包 —— 直接违反规则 A1（两侧独立进程、独立依赖）。
跨进程契约只能靠**约定**，不能靠代码共享。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

# 与 agent 侧一致的写模式取值
VALID_WRITE_MODES: tuple[str, ...] = ("auto", "manual", "mixed")

# 与 agent 侧一致的决策取值
VALID_DECISIONS: tuple[str, ...] = ("approve", "edit", "reject")


class AgentChatRequest(BaseModel):
    """对话请求。

    Attributes:
        conversation_id: 会话标识 —— 多轮记忆的锚点。
        message: 用户提问原文。
        agent: 智能体名；为空时由 agent 服务解析。
        space: 限定的文档库标识。
        write_mode: 单次请求的写模式覆盖。
    """

    conversation_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=8000)
    agent: str | None = Field(default=None, max_length=64)
    space: str | None = Field(default=None, max_length=64)
    write_mode: str | None = Field(default=None)


class AgentApprovalDecision(BaseModel):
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


class AgentApprovalSubmit(BaseModel):
    """提交审批决策的请求。

    Attributes:
        conversation_id: 会话标识。
        decisions: 决策列表。
    """

    conversation_id: str = Field(min_length=1, max_length=128)
    decisions: list[AgentApprovalDecision] = Field(min_length=1)


class AgentSummaryOut(BaseModel):
    """智能体清单条目。

    **契约对齐**：字段名与 agent 侧 ``agent/app/api/schemas.py`` 的
    ``AgentSummary`` 一致 —— 代理层是**原样转发**，两侧必须同步改。

    Attributes:
        name: 智能体名。
        description: 面向人的描述（切换入口上展示）。
        version: 版本号。
        capabilities: 能力列表（``read`` / ``write`` / ``web``）。
        write_mode: 写模式默认。
    """

    name: str
    description: str = ""
    version: str = "0.1.0"
    capabilities: list[str] = Field(default_factory=list)
    write_mode: str = "manual"


class AgentConversationOut(BaseModel):
    """会话概要。

    **契约对齐**：字段名与 agent 侧 ``agent/app/graph/conversations.py`` 的
    ``ConversationBrief.to_dict()`` 一致 —— 代理层是**原样转发**，两侧必须同步改。
    """

    conversation_id: str
    title: str = ""
    agent_name: str = ""
    message_count: int = 0
    updated_at: float = 0.0


class AgentMessageOut(BaseModel):
    """会话里的一条消息。

    Attributes:
        role: 角色（``user`` / ``assistant``）。
        content: 文本内容。
    """

    role: str
    content: str = ""


class AgentApprovalOut(BaseModel):
    """审批单展示载荷。

    **契约对齐**：字段名与 agent 侧 ``agent/app/api/schemas.py`` 的
    ``ApprovalOut`` 一致 —— 代理层是**原样转发**，两侧必须同步改。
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
    #: **已记录**的参数差异（逐字段 before/after）；只有「编辑后批准」才有内容。
    diff: list[dict[str, Any]] = Field(default_factory=list)
    #: 用户编辑后的参数；未编辑时为 ``None``。
    decided_args: dict[str, Any] | None = None
    #: 决策类型（``approve`` / ``edit`` / ``reject``）；未决策时为空串。
    decision: str = ""
    #: 发起该审批的会话标识 —— 提交决策时必须带上它。
    conversation_id: str = ""


__all__ = [
    "VALID_DECISIONS",
    "VALID_WRITE_MODES",
    "AgentApprovalDecision",
    "AgentApprovalOut",
    "AgentApprovalSubmit",
    "AgentChatRequest",
    "AgentSummaryOut",
]
