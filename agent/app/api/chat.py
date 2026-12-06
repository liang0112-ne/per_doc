"""agent 侧的业务路由：智能体清单、对话、审批。

**与 per_doc 侧的契约**：per_doc 的代理层把用户请求**原样转发**给 agent，
因此两侧字段名必须一致 —— per_doc 侧的 ``backend/app/schemas/agent_proxy.py``
是同一份契约的镜像。

**鉴权**：共享密钥（规则 A5）。agent 服务不暴露公网，
只信任来自 per_doc 的请求。

**SSE 的形状**：``event: <名称>`` + ``data: <JSON>`` + 空行。
前端按事件名分发，不解析 JSON 里的类型字段。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.api.schemas import ApprovalSubmit, ChatRequest
from app.core.auth import verify_service_token
from app.core.exceptions import AgentError
from app.graph.checkpointer import build_thread_id
from app.graph.streaming import EVENT_DONE, StreamTranslator, error_frame, sse_event
from app.integrations.per_doc_client import parse_cookie_header

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent", tags=["agent"])

# SSE 响应头 —— 告诉浏览器与中间代理「这是一条事件流，不要缓冲」
SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


@router.get("/agents")
def list_agents(_: str = Depends(verify_service_token)) -> list[dict[str, Any]]:
    """列出可用智能体。

    **为什么带 ``capabilities``**：前端的切换入口要靠它提示
    「这个智能体会改文档」。只给名字的话用户在两个名字之间只能盲选。

    Returns:
        智能体清单（名称 + 描述 + 版本 + 能力）。
    """
    from app.agents.registry import registry

    return registry.summaries()


@router.post("/chat")
async def chat(
    payload: ChatRequest,
    request: Request,
    _: str = Depends(verify_service_token),
) -> StreamingResponse:
    """发起一次对话（SSE 流式）。

    Args:
        payload: 对话请求。
        request: 原始请求（用于读取调用者 Cookie）。
        _: 服务间鉴权。

    Returns:
        SSE 响应。
    """
    cookies = parse_cookie_header(request.headers.get("cookie"))
    thread_id = build_thread_id(payload.account, payload.conversation_id)

    async def generate() -> AsyncIterator[str]:
        """产出 SSE 帧。"""
        from app.services import get_runtime_service

        try:
            service = get_runtime_service()
            prepared = await service.prepare(payload, cookies=cookies)
            if prepared is None:
                yield error_frame(AgentError("没有可用的智能体，请检查后台配置"))
                return

            translator = StreamTranslator()
            async for frame in translator.translate(
                prepared.stream(thread_id, payload.message)
            ):
                yield frame
            yield sse_event(
                EVENT_DONE,
                {"conversation_id": payload.conversation_id, "thread_id": thread_id},
            )
        except Exception as exc:  # noqa: BLE001 - 统一转成错误帧
            yield error_frame(exc)

    return StreamingResponse(generate(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/approvals")
def list_approvals(
    account: str,
    _: str = Depends(verify_service_token),
) -> list[dict[str, Any]]:
    """列出某账号的待审批。

    Args:
        account: 调用者账号。
        _: 服务间鉴权。

    Returns:
        审批单列表。
    """
    from app.approvals.payload import build_approval_payload
    from app.approvals.repository import ApprovalStore
    from app.backends.store_registry import get_store

    store = ApprovalStore(get_store())
    records = store.list_pending(account)
    # **与 SSE 的 approval_required 事件用同一个构造器** ——
    # 两处给前端的东西必须一模一样，否则会出现
    # 「对话里能显示、刷新后显示不出来」的不一致。
    return [build_approval_payload(record) for record in records]


@router.post("/approvals")
def submit_approvals(
    payload: ApprovalSubmit,
    _: str = Depends(verify_service_token),
) -> list[dict[str, Any]]:
    """提交审批决策。

    **幂等**：同一审批单重复提交只生效一次（``changed=False``）。

    **批准后立即执行**：决策一旦批准，就在本次请求内完成落库 ——
    不需要用户再发一轮消息。落库失败时审批单标记为 ``failed``，
    用户能看到明确结果而不是「卡住」。

    Args:
        payload: 决策请求。
        _: 服务间鉴权。

    Returns:
        已处理的审批单列表。
    """
    from app.approvals.payload import build_approval_payload
    from app.approvals.repository import ApprovalStore
    from app.backends.store_registry import get_store
    from app.services import get_runtime_service

    store = ApprovalStore(get_store())
    service = get_runtime_service()
    results: list[dict[str, Any]] = []

    for item in payload.decisions:
        record, changed = store.decide(
            payload.account,
            item.request_id,
            item.decision,
            args=item.args,
            message=item.message,
        )
        entry = build_approval_payload(record)
        entry["changed"] = changed

        if changed and record.decision in ("approve", "edit"):
            entry["result"] = _execute(service, store, payload.account, record)
        results.append(entry)

    return results


def _execute(
    service: Any,
    store: Any,
    account: str,
    record: Any,
) -> dict[str, Any]:
    """执行已批准的写操作。

    **为什么用「执行时的参数」而不是「原始参数」**：用户可能编辑过参数
    （``edit`` 决策），落库必须用编辑后的那份 —— 否则「批准的不是我看到的东西」。

    **为什么 ``space`` 要从参数里取出来单独传**：写工具的参数里
    ``space`` 是**必填**的（文档库标识），而 ``_perform`` 也要求 ``space`` ——
    直接 ``**args`` 展开会导致「重复关键字参数」。
    因此这里把 ``space`` 从参数里摘出来，显式传进去。

    Args:
        service: 运行时服务。
        store: 审批仓储。
        account: 调用者账号。
        record: 审批单。

    Returns:
        执行结果字典。
    """
    args = dict(record.decided_args if record.decided_args is not None else record.args)
    space = str(args.pop("space", "") or "").strip()
    if not space:
        message = "审批单缺少文档库标识，无法落库"
        logger.warning("执行已批准的写操作失败 (id=%s)：%s", record.approval_id, message)
        store.mark_executed(account, record.approval_id, {"error": message}, success=False)
        return {"success": False, "error": message}

    from app.integrations.per_doc_client import PerDocClient
    from app.tools.write_tools import _perform

    client = PerDocClient(with_service_token=True)
    try:
        raw = _perform(client, action=record.tool, account=account, space=space, **args)
    except Exception as exc:  # noqa: BLE001 - 落库失败要留痕
        logger.warning("执行已批准的写操作失败 (id=%s)：%s", record.approval_id, type(exc).__name__)
        store.mark_executed(account, record.approval_id, {"error": "执行失败"}, success=False)
        return {"success": False, "error": "执行失败"}

    import json

    try:
        payload = json.loads(raw)
    except ValueError:
        payload = {"success": False, "error": "执行结果无法解析"}

    store.mark_executed(
        account,
        record.approval_id,
        payload,
        success=bool(payload.get("success")),
    )
    return payload


__all__ = ["SSE_HEADERS", "list_agents", "router"]
