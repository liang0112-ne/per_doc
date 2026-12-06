"""智能体代理服务（per_doc → agent 的薄代理）。

**规则 A7：代理层必须保持「薄」** —— 不写业务判断、不做消息编排。
本模块只做四件事：

1. **确定调用者身份**（账号 / 游客）
2. **组装请求**并转发给 agent 服务
3. **透传 SSE 流**（不改写事件内容）
4. **翻译错误**（agent 的错误码 → per_doc 的错误响应）

**为什么不直接让前端连 agent**：agent 服务不参与 per_doc 的
session / CSRF 体系，且只信任来自 per_doc 的请求（规则 A5）。
中间这层是安全边界，不是可有可无的跳板。

**为什么身份由 per_doc 决定**：规则 A10 —— 写模式是权限的一部分，
裁决权在 per_doc 侧。agent 服务只能按 per_doc 传下来的模式执行。

**扩展点**：新增 agent 能力时在本模块加方法，
路由层只负责「解析参数 → 调本模块 → 组装响应」。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from app.clients.agent_client import AgentClient

logger = logging.getLogger(__name__)


def _client() -> AgentClient:
    """构造 agent 客户端。"""
    return AgentClient()


def list_agents() -> list[dict[str, Any]]:
    """列出可用智能体。

    Returns:
        智能体清单（含描述与能力）。

    Raises:
        UpstreamError: agent 服务不可用。
    """
    return _client().list_agents()


def list_approvals(account: str) -> list[dict[str, Any]]:
    """列出某账号的待审批。

    Args:
        account: 调用者账号。

    Returns:
        待审批列表。

    Raises:
        UpstreamError: agent 服务不可用。
    """
    return _client().list_approvals(account)


def list_conversations(account: str, limit: int = 50) -> list[dict[str, Any]]:
    """列出某账号的会话。

    **为什么不做缓存**：会话列表要求「刷新后立刻看到最新的」——
    缓存会让用户看不到刚开的会话。列表接口的调用频率不高，
    直接透传即可。

    Args:
        account: 调用者账号。
        limit: 返回条数上限。

    Returns:
        会话列表。

    Raises:
        UpstreamError: agent 服务不可用。
    """
    return _client().list_conversations(account, limit=limit)


def get_conversation_messages(
    conversation_id: str,
    account: str,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """取某个会话的消息历史。

    Args:
        conversation_id: 会话标识。
        account: 调用者账号。
        limit: 返回条数上限。

    Returns:
        消息列表。

    Raises:
        UpstreamError: agent 服务不可用。
    """
    return _client().get_conversation_messages(conversation_id, account, limit=limit)


def delete_conversation(conversation_id: str, account: str) -> dict[str, Any]:
    """删除某个会话。

    Args:
        conversation_id: 会话标识。
        account: 调用者账号。

    Returns:
        删除结果。

    Raises:
        UpstreamError: agent 服务不可用。
    """
    return _client().delete_conversation(conversation_id, account)


def submit_approvals(
    *,
    conversation_id: str,
    account: str,
    decisions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """提交审批决策。

    Args:
        conversation_id: 会话标识。
        account: 调用者账号。
        decisions: 决策列表。

    Returns:
        已决策的审批单列表。

    Raises:
        UpstreamError: agent 服务不可用或拒绝。
    """
    return _client().submit_approvals(
        conversation_id=conversation_id,
        account=account,
        decisions=decisions,
    )


async def stream_chat(
    *,
    conversation_id: str,
    message: str,
    account: str,
    agent: str | None = None,
    space: str | None = None,
    write_mode: str | None = None,
    cookies: dict[str, str] | None = None,
) -> AsyncIterator[bytes]:
    """发起流式对话，透传 SSE 字节流。

    Args:
        conversation_id: 会话标识。
        message: 用户提问。
        account: 调用者账号。
        agent: 智能体名。
        space: 限定的文档库标识。
        write_mode: 单次请求的写模式覆盖。
        cookies: **调用者的 Cookie** —— agent 侧靠它判定可见文档库，
            不透传会让检索恒无结果（白名单恒空）。

    Yields:
        SSE 字节块。

    Raises:
        UpstreamError: agent 服务不可用。
    """
    async for chunk in _client().stream_chat(
        conversation_id=conversation_id,
        message=message,
        account=account,
        agent=agent,
        space=space,
        write_mode=write_mode,
        cookies=cookies,
    ):
        yield chunk


__all__ = [
    "list_agents",
    "list_approvals",
    "stream_chat",
    "submit_approvals",
]
