"""智能体代理路由（用户侧）。

前端**只与 per_doc 交互**，不直连 agent 服务。理由：

- agent 服务只信任来自 per_doc 的请求（规则 A5），不参与公网鉴权
- 权限判定（写模式裁决、文档可见性）只有 per_doc 一处实现（规则 A10）
- 前端不需要知道 agent 服务的地址与密钥

**接口清单**：
- ``GET  /api/agent/agents``          列出可用智能体
- ``POST /api/agent/chat``            SSE 流式对话
- ``GET  /api/agent/approvals``       列出当前用户的待审批
- ``POST /api/agent/approvals``       提交审批决策
- ``GET  /api/agent/conversations``   列出当前用户的会话
- ``GET  /api/agent/conversations/{id}/messages``  取会话消息历史
- ``DELETE /api/agent/conversations/{id}``          删除会话

**规则 A7：保持薄** —— 本模块只做参数解析、鉴权依赖注入、
调用 ``agent_proxy_service``、组装响应。不含任何业务判断。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.core.deps import current_user_optional
from app.core.exceptions import ValidationError
from app.models.member import Member
from app.schemas.agent_proxy import (
    VALID_DECISIONS,
    VALID_WRITE_MODES,
    AgentApprovalOut,
    AgentApprovalSubmit,
    AgentChatRequest,
    AgentConversationOut,
    AgentMessageOut,
    AgentSummaryOut,
)
from app.services import agent_proxy_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent", tags=["agent"])

# SSE 响应头 —— 与 agent 侧一致，禁用中间代理缓冲
SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


@router.get("/agents", response_model=list[AgentSummaryOut])
def list_agents(_: Member | None = Depends(current_user_optional)) -> list[dict[str, Any]]:
    """列出可用智能体。

    游客也能看 —— 清单本身不含敏感信息，且游客也可能有公开库的问答能力。

    **为什么带 ``capabilities``**：前端切换智能体时要靠它提示
    「这个会改你的文档」。只给名字的话用户只能盲选。
    """
    return agent_proxy_service.list_agents()


@router.post("/chat")
async def chat(
    request: Request,
    payload: AgentChatRequest,
    member: Member | None = Depends(current_user_optional),
) -> StreamingResponse:
    """发起流式对话。

    Args:
        request: 当前请求（保留给未来的审计用途）。
        payload: 对话请求。
        member: 当前登录用户；``None`` 表示游客。

    Returns:
        SSE 响应流。

    Raises:
        ValidationError: 写模式非法。
    """
    write_mode = _normalize_write_mode(payload.write_mode)
    account = member.account if member is not None else "guest"

    # 透传调用者 Cookie：agent 侧要靠它调 per_doc 判定「这个用户能看到哪些库」。
    # 不透传的话，agent 侧的可见库白名单恒为空 → 检索永远无结果。
    cookies = dict(request.cookies)

    async def _stream() -> AsyncIterator[bytes]:
        """透传 agent 服务的 SSE 字节流。"""
        async for chunk in agent_proxy_service.stream_chat(
            conversation_id=payload.conversation_id,
            message=payload.message,
            account=account,
            agent=payload.agent,
            space=payload.space,
            write_mode=write_mode,
            cookies=cookies,
        ):
            yield chunk

    return StreamingResponse(_stream(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/approvals", response_model=list[AgentApprovalOut])
def list_approvals(
    member: Member | None = Depends(current_user_optional),
) -> list[dict[str, object]]:
    """列出当前用户的待审批。"""
    account = member.account if member is not None else "guest"
    return agent_proxy_service.list_approvals(account)


@router.post("/approvals", response_model=list[AgentApprovalOut])
def submit_approvals(
    payload: AgentApprovalSubmit,
    member: Member | None = Depends(current_user_optional),
) -> list[dict[str, object]]:
    """提交审批决策。

    Args:
        payload: 决策请求。
        member: 当前登录用户。

    Returns:
        已决策的审批单列表。

    Raises:
        ValidationError: 决策类型非法。
    """
    account = member.account if member is not None else "guest"
    decisions = [_normalize_decision(item) for item in payload.decisions]

    return agent_proxy_service.submit_approvals(
        conversation_id=payload.conversation_id,
        account=account,
        decisions=decisions,
    )


@router.get("/conversations", response_model=list[AgentConversationOut])
def list_conversations(
    member: Member | None = Depends(current_user_optional),
) -> list[dict[str, object]]:
    """列出当前用户的会话。

    Args:
        member: 当前登录用户；``None`` 表示游客。

    Returns:
        会话列表（新到旧）。
    """
    account = member.account if member is not None else "guest"
    return agent_proxy_service.list_conversations(account)


@router.get("/conversations/{conversation_id}/messages", response_model=list[AgentMessageOut])
def get_conversation_messages(
    conversation_id: str,
    member: Member | None = Depends(current_user_optional),
) -> list[dict[str, object]]:
    """取某个会话的消息历史。

    **为什么不让前端直接传 account**：账号必须由**登录态**决定 ——
    让前端传就等于允许伪造别人的账号看别人的会话。

    Args:
        conversation_id: 会话标识。
        member: 当前登录用户。

    Returns:
        消息列表（旧 → 新）。
    """
    account = member.account if member is not None else "guest"
    return agent_proxy_service.get_conversation_messages(conversation_id, account)


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: str,
    member: Member | None = Depends(current_user_optional),
) -> dict[str, object]:
    """删除某个会话。

    Args:
        conversation_id: 会话标识。
        member: 当前登录用户。

    Returns:
        删除结果。
    """
    account = member.account if member is not None else "guest"
    return agent_proxy_service.delete_conversation(conversation_id, account)


def _normalize_write_mode(value: str | None) -> str | None:
    """校验写模式。

    Args:
        value: 原始取值。

    Returns:
        归一化后的模式；未指定时返回 ``None``。

    Raises:
        ValidationError: 取值非法。
    """
    if value is None:
        return None
    normalized = value.strip().lower()
    if not normalized:
        return None
    if normalized not in VALID_WRITE_MODES:
        raise ValidationError(f"write_mode 只能是 {'/'.join(VALID_WRITE_MODES)} 之一")
    return normalized


def _normalize_decision(item: object) -> dict[str, object]:
    """校验并归一化一条决策。

    Args:
        item: 决策对象。

    Returns:
        归一化后的决策字典。

    Raises:
        ValidationError: 决策类型非法。
    """
    decision = str(getattr(item, "decision", "")).strip().lower()
    if decision not in VALID_DECISIONS:
        raise ValidationError(f"decision 只能是 {'/'.join(VALID_DECISIONS)} 之一")
    return {
        "request_id": getattr(item, "request_id", ""),
        "decision": decision,
        "args": getattr(item, "args", None),
        "message": getattr(item, "message", "") or "",
    }


__all__ = ["router"]
