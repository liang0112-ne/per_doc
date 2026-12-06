"""会话相关的业务路由：列表、历史消息、删除。

**为什么需要**：前端要显示历史会话列表，刷新后也要能恢复对话内容。
agent 侧是**会话的唯一事实来源**（checkpoint 在这里），
所以这三个接口都在 agent 侧实现，per_doc 只做代理。

**接口清单**：

- ``GET  /agent/conversations`` —— 列出当前账号的会话
- ``GET  /agent/conversations/{id}/messages`` —— 取某个会话的消息历史
- ``DELETE /agent/conversations/{id}`` —— 删除某个会话

**鉴权**：共享密钥（规则 A5）；账号由 per_doc 侧透传，
agent 侧**不自己判断「你是谁」**（规则 A10 的同一条原则 ——
身份判定只有一处实现）。

**删除为什么放在 agent 侧**：checkpoint 在 agent 的 SQLite 里，
per_doc 侧删不了 —— 要删就得走这里。
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Query

from app.core.auth import verify_service_token
from app.graph.checkpointer import build_thread_id, get_checkpointer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent/conversations", tags=["agent"])

# 单次返回的最大消息条数
MAX_MESSAGES = 500


@router.get("")
def list_conversations(
    account: str = Query(default="guest"),
    limit: int = Query(default=50, ge=1, le=200),
    _: str = Depends(verify_service_token),
) -> list[dict[str, Any]]:
    """列出某账号的会话。

    Args:
        account: 调用者账号。
        limit: 返回条数上限。
        _: 服务间鉴权。

    Returns:
        会话列表（新到旧）。
    """
    from app.graph.conversations import list_conversations as _list

    return [item.to_dict() for item in _list(account, limit=limit)]


@router.get("/{conversation_id}/messages")
def get_messages(
    conversation_id: str,
    account: str = Query(default="guest"),
    limit: int = Query(default=MAX_MESSAGES, ge=1, le=MAX_MESSAGES),
    _: str = Depends(verify_service_token),
) -> list[dict[str, Any]]:
    """取某个会话的消息历史。

    **为什么只给「可展示的消息」**：checkpoint 里还有工具调用、内部状态、
    审批挂起等结构。直接透传会让前端自己去解析图状态 ——
    前端不该知道图内部长什么样。

    Args:
        conversation_id: 会话标识。
        account: 调用者账号。
        limit: 返回条数上限（从最近的消息往前取）。
        _: 服务间鉴权。

    Returns:
        消息列表（旧 → 新）。
    """
    saver = get_checkpointer()
    if saver is None:
        return []

    thread_id = build_thread_id(account, conversation_id)
    try:
        # 取最新的一批 checkpoint（倒序），再翻正
        items = list(saver.list({"configurable": {"thread_id": thread_id}}, limit=1))
    except Exception:  # noqa: BLE001 - 读取失败返回空而不是报错
        logger.warning("读取会话历史失败 (thread=%s)", thread_id, exc_info=True)
        return []

    if not items:
        return []

    messages = _extract_messages(items[0])
    if limit < len(messages):
        messages = messages[-limit:]
    return messages


@router.delete("/{conversation_id}")
def delete_conversation(
    conversation_id: str,
    account: str = Query(default="guest"),
    _: str = Depends(verify_service_token),
) -> dict[str, Any]:
    """删除某个会话。

    **为什么允许删**：会话是**派生数据**（可从对话重新产生），
    留着只会让列表越积越长。用户有权清理自己的会话。

    **为什么幂等**：会话不存在时也返回成功 ——
    用户点两次删除不该看到报错。

    Args:
        conversation_id: 会话标识。
        account: 调用者账号。
        _: 服务间鉴权。

    Returns:
        ``{"success": True, "removed": bool}``。
    """
    saver = get_checkpointer()
    if saver is None:
        return {"success": True, "removed": False}

    thread_id = build_thread_id(account, conversation_id)
    removed = False
    try:
        existing = list(saver.list({"configurable": {"thread_id": thread_id}}, limit=1))
        if existing:
            saver.delete_thread(thread_id)
            removed = True
    except Exception:  # noqa: BLE001 - 删除失败不该让页面白屏
        logger.warning("删除会话失败 (thread=%s)", thread_id, exc_info=True)
        return {"success": False, "removed": False}

    logger.info("会话已删除 (thread=%s)", thread_id)
    return {"success": True, "removed": removed}


def _extract_messages(item: Any) -> list[dict[str, Any]]:
    """从 checkpoint 里抽出**可展示**的消息。

    **为什么过滤掉工具消息**：工具调用是智能体与工具之间的交互，
    用户不关心「模型调用了 search_chunks」。展示它们只会让对话流
    被内部细节淹没。

    **为什么保留工具调用摘要**：``tool_call`` 事件里已经带了工具名，
    前端可以单独渲染成「正在检索…」。

    Args:
        item: checkpoint 元组。

    Returns:
        消息列表（旧 → 新）。
    """
    checkpoint = getattr(item, "checkpoint", None)
    if not isinstance(checkpoint, dict):
        return []
    values = checkpoint.get("channel_values")
    if not isinstance(values, dict):
        return []
    messages = values.get("messages")
    if not isinstance(messages, list):
        return []

    result: list[dict[str, Any]] = []
    for message in messages:
        role = getattr(message, "type", "")
        if role == "human":
            result.append({"role": "user", "content": _text_of(message)})
        elif role == "ai":
            result.append({"role": "assistant", "content": _text_of(message)})
    return result


def _text_of(message: Any) -> str:
    """取消息的文本内容。

    **为什么要处理 list 形态**：多模态消息的 content 是内容块列表
    （``[{"type": "text", "text": "..."}]``）。只处理字符串会漏掉这类。

    Args:
        message: 消息对象。

    Returns:
        文本内容；不是文本时返回空串。
    """
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
            elif isinstance(block, str):
                parts.append(block)
        return "".join(parts)
    return ""


__all__ = ["MAX_MESSAGES", "router"]
