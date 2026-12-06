"""审批单的前端展示载荷：唯一构造入口。

**为什么要单独成模块**：审批卡片要在**两个地方**出现：

| 场景 | 载荷来源 |
|---|---|
| 对话过程中挂起 | ``approval_required`` SSE 事件 |
| 刷新页面后回看 | ``GET /agent/approvals`` 接口 |

两处必须给出**完全一样**的结构 —— 否则前端要么写两套渲染逻辑，
要么出现「对话里能显示、刷新后显示不出来」的不一致。
因此把「审批单 → 前端载荷」这段转换收敛到**一个函数**。

**载荷里为什么带 ``preview``**：审批人要看的是「这次到底会改什么」，
而不是一坨 JSON。``preview`` 是**面向人的摘要**（改哪个文档、改成什么），
由 ``describe_write_action`` 从参数里提炼。

**参数原样保留**：``args`` 仍然下发 —— 用户要能「改参数」就必须看到原值，
而且落库时用的就是这份参数（不能只给摘要）。
"""

from __future__ import annotations

from typing import Any

from app.approvals.diff import build_diff
from app.approvals.store import DECISION_EDIT, ApprovalRecord

# 写操作的人话名称 —— 与 ``app.tools.write_tools`` 的工具名一一对应。
#
# **为什么要人话**：审批卡片上写「create_document」没人看得懂；
# 写「新建文档」才知道要批准什么。
ACTION_LABELS: dict[str, str] = {
    "create_document": "新建文档",
    "update_document": "覆盖文档正文",
    "append_section": "追加一节内容",
    "rename_document": "重命名文档",
    "move_document": "移动文档",
    "delete_document": "删除文档",
}

# 破坏性操作 —— 前端要额外醒目提示。
#
# **为什么要单独标出来**：删除与移动会**连带影响别的内容**
#（删除会连同全部后代节点一起删）。审批人一眼就该知道这不是普通写入。
DESTRUCTIVE_ACTIONS: frozenset[str] = frozenset(
    {"delete_document", "move_document"}
)

# 预览文本的最大长度
PREVIEW_MAX_CHARS = 160


def describe_write_action(tool: str, args: dict[str, Any]) -> str:
    """把写操作渲染成一句人话。

    **为什么不直接展示参数**：参数里有 ``space`` / ``parent_id`` 这类
    内部标识，用户不关心；但「要改哪篇文档」他很关心。

    Args:
        tool: 工具名。
        args: 工具参数。

    Returns:
        人话描述；无法识别时返回空串。
    """
    label = ACTION_LABELS.get(tool, "")
    if not label:
        return ""

    name = _first_text(args, "document_name")
    document_id = _first_int(args, "document_id")

    target = ""
    if name:
        target = f"《{_clip(name)}》"
    elif document_id:
        target = f"（id={document_id}）"

    if tool == "create_document":
        return f"{label} {target}".strip()

    if tool == "append_section":
        body = _first_text(args, "markdown")
        if body:
            return f"{label} {target}：{_clip(body)}"
        return f"{label} {target}".strip()

    if tool == "update_document":
        body = _first_text(args, "markdown")
        if body:
            return f"{label} {target}：{_clip(body)}"
        return f"{label} {target}".strip()

    return f"{label} {target}".strip()


def build_approval_payload(record: ApprovalRecord) -> dict[str, Any]:
    """把审批单转成前端展示载荷。

    **契约对齐**：字段名与前端 ``frontend/src/api/types.ts`` 的
    ``AgentApprovalOut`` 一致 —— 跨进程契约，两端必须一致。

    **``diff`` 字段的口径**：只有**用户改过参数**（``edit`` 决策）时才有内容 ——
    它是「模型原本要的」与「实际落库用的」之间的逐字段差异。
    待审批的单子此时还没有「after」，diff 由前端在编辑时**实时**算。

    Args:
        record: 审批单。

    Returns:
        载荷字典。
    """
    args = dict(record.args)
    preview = describe_write_action(record.tool, args)
    return {
        "request_id": record.approval_id,
        "tool": record.tool,
        "args": args,
        "conversation_id": record.conversation_id,
        "description": preview or record.description,
        "preview": preview,
        "action_label": ACTION_LABELS.get(record.tool, record.tool),
        "destructive": record.tool in DESTRUCTIVE_ACTIONS,
        "write_mode": record.write_mode,
        "expires_at": record.expires_at,
        "remaining_seconds": record.remaining_seconds(),
        "diff": build_recorded_diff(record),
        "decided_args": dict(record.decided_args) if record.decided_args else None,
        "decision": record.decision,
    }


def build_recorded_diff(record: ApprovalRecord) -> list[dict[str, Any]]:
    """构造审批单**已记录**的参数差异。

    **只有 ``edit`` 决策才有差异**：``approve`` 是原样落库，
    ``reject`` 根本没落库。只有「用户改了参数」才存在「批准的不是
    我看到的东西」这个风险 —— 也只有这种情况需要展示 diff。

    Args:
        record: 审批单。

    Returns:
        差异列表；不适用时返回空列表。
    """
    if record.decision != DECISION_EDIT or not record.decided_args:
        return []
    return build_diff(dict(record.args), dict(record.decided_args))


def _first_text(args: dict[str, Any], key: str) -> str:
    """取第一个非空字符串字段。

    Args:
        args: 参数字典。
        key: 字段名。

    Returns:
        文本；没有或不是字符串时返回空串。
    """
    value = args.get(key)
    if not isinstance(value, str):
        return ""
    return value.strip()


def _first_int(args: dict[str, Any], key: str) -> int:
    """取第一个可转成整数的字段。

    **为什么要容错转 int**：模型给的参数可能是字符串 ``"123"``
    （有些模型会这么输出）。直接丢掉会让预览变成「（无目标）」。

    Args:
        args: 参数字典。
        key: 字段名。

    Returns:
        整数；没有或无法转换时返回 0。
    """
    value = args.get(key)
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return 0
    return 0


def _clip(text: str, limit: int = PREVIEW_MAX_CHARS) -> str:
    """裁剪长文本。

    Args:
        text: 原文。
        limit: 最大长度。

    Returns:
        裁剪后的文本。
    """
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[:limit].rstrip() + "…"


__all__ = [
    "ACTION_LABELS",
    "DESTRUCTIVE_ACTIONS",
    "build_approval_payload",
    "build_recorded_diff",
    "describe_write_action",
]
