"""流式输出：把图的流翻译成业务事件。

**为什么要翻译**：LangGraph 的 ``astream`` 产出的是**框架内部事件**
（``updates`` / ``messages`` / ``custom`` 等），
前端不该依赖这些 —— 框架一升级前端就崩。

翻译成**业务事件**（``token`` / ``tool_call`` / ``citations`` / ``done``）后，
前端只依赖业务语义，框架换掉也不影响。

**事件清单**（与 per_doc 侧契约一致）：

| 事件 | 载荷 | 前端处理 |
|---|---|---|
| ``token`` | ``{"text": str}`` | 追加到当前气泡 |
| ``citations`` | ``{"sources": [...]}`` | 渲染引用列表 |
| ``tool_call`` | ``{"name", "args"}`` | 展示「正在检索…」 |
| ``tool_result`` | ``{"name", "summary"}`` | 可选 |
| ``approval_required`` | ``{"request_id", "tool", "args", "preview"}`` | 渲染审批卡片 |
| ``usage`` | ``{"input_tokens", ...}`` | 可选 |
| ``done`` | ``{"conversation_id"}`` | 结束流 |
| ``error`` | ``{"code", "message"}`` | 统一错误提示 |

**「只发增量」的坑**：LangGraph 的 ``messages`` 流模式可能重复发整条消息。
因此这里按「已发送文本长度」做**增量裁剪** ——
否则前端会看到内容被追加两遍。
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

logger = logging.getLogger(__name__)

# 事件名
#
# **为什么 ``EVENT_TOKEN`` 不是密码**：它只是 SSE 的事件名（``event: token``），
# 不是任何凭据。ruff 的 S105 规则按变量名猜测用途，这里显式豁免。
EVENT_TOKEN = "token"  # noqa: S105 - SSE 事件名，非凭据
EVENT_CITATIONS = "citations"
EVENT_TOOL_CALL = "tool_call"
EVENT_TOOL_RESULT = "tool_result"
EVENT_APPROVAL = "approval_required"
EVENT_USAGE = "usage"
EVENT_ROUTING = "routing"
EVENT_DONE = "done"
EVENT_ERROR = "error"


def sse_event(event: str, data: dict[str, Any]) -> str:
    """渲染一个 SSE 帧。

    Args:
        event: 事件名。
        data: 载荷。

    Returns:
        SSE 帧文本。
    """
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def error_frame(exc: Exception) -> str:
    """把异常渲染成 SSE 错误帧。

    **不返回堆栈**：堆栈含内部路径与代码结构（规则：异常堆栈不返回客户端）。

    Args:
        exc: 异常。

    Returns:
        SSE 帧文本。
    """
    from app.core.exceptions import AgentError

    if isinstance(exc, AgentError):
        payload = {"code": exc.code, "message": exc.message}
    else:
        logger.exception("智能体执行失败")
        payload = {"code": 5000, "message": "智能体执行失败"}
    return sse_event(EVENT_ERROR, payload)


class StreamTranslator:
    """把图的流翻译成业务事件。

    **为什么是「有状态的」类而不是纯函数**：增量裁剪需要记住
    「这个消息已经发过多少字符」，而这个状态是**按消息**的。

    Attributes:
        _sent: 消息 id → 已发送字符数。
    """

    def __init__(self) -> None:
        """初始化翻译器。"""
        self._sent: dict[str, int] = {}

    async def translate(self, stream: AsyncIterator[Any]) -> AsyncIterator[str]:
        """翻译一条事件流。

        Args:
            stream: 图的流。

        Yields:
            SSE 帧文本。
        """
        try:
            async for chunk in stream:
                frame = self._translate_chunk(chunk)
                if frame:
                    yield frame
        except Exception as exc:  # noqa: BLE001 - 统一转成错误帧
            yield error_frame(exc)

    def _translate_chunk(self, chunk: Any) -> str:
        """翻译一个流事件。

        Args:
            chunk: 流事件。

        Returns:
            SSE 帧文本；无内容时返回空串。
        """
        mode = ""
        payload: Any = None
        if isinstance(chunk, tuple) and len(chunk) == 2:
            mode, payload = chunk
        elif isinstance(chunk, dict):
            mode = str(chunk.get("mode", "") or chunk.get("event", ""))
            payload = chunk.get("data")
        else:
            return ""

        if mode in ("messages", "messages-tuple"):
            return self._translate_message(payload)
        if mode in ("updates", "update"):
            return self._translate_update(payload)
        if mode == "custom":
            return self._translate_custom(payload)
        return ""

    def _translate_message(self, payload: Any) -> str:
        """翻译消息事件。

        Args:
            payload: 消息或消息元组。

        Returns:
            SSE 帧文本。
        """
        message = payload
        metadata: Any = None
        if isinstance(payload, tuple) and len(payload) == 2:
            message, metadata = payload

        if isinstance(message, dict):
            chunk = message.get("chunk")
            if isinstance(chunk, dict):
                content = chunk.get("content")
                if isinstance(content, str) and content:
                    return sse_event(EVENT_TOKEN, {"text": content})
            return ""

        message_id = str(getattr(message, "id", "") or "")
        content = getattr(message, "content", "")
        if not isinstance(content, str) or not content:
            return ""

        # **流式分片的类型是 ``"AIMessageChunk"``，不是 ``"ai"``** ——
        # 只有完整消息才是 ``"ai"``。只认 ``"ai"`` 会把**每一个增量都丢掉**，
        # 前端只看到工具调用、看不到正文。
        if getattr(message, "type", "") not in ("ai", "AIMessageChunk"):
            return ""

        # 分片的 content 是**增量**（不是累计值），直接发；
        # 完整消息的 content 是**累计值**，要按已发长度裁剪。
        if getattr(message, "type", "") == "AIMessageChunk":
            return sse_event(EVENT_TOKEN, {"text": content})

        sent = self._sent.get(message_id, 0)
        if len(content) <= sent:
            return ""
        delta = content[sent:]
        self._sent[message_id] = len(content)
        return sse_event(EVENT_TOKEN, {"text": delta})

    def _translate_update(self, payload: Any) -> str:
        """翻译状态更新事件（工具调用与引用）。

        **引用为什么走这里而不是自定义事件**：LangGraph 在 **Python 3.10
        的 async 模式**下用独立 asyncio Task 跑节点，``contextvar``
        **不跨 Task 传播** —— ``get_stream_writer()`` 与
        ``runtime.stream_writer`` 都抛 ``RuntimeError``。
        也就是说 ``stream_mode="custom"`` 这条路在 3.10 的 async 下**发不出事件**。

        实测结论见 ``docs/modules/AGENT.md`` 的 RK19。
        可行的路径是「中间件返回状态增量」→ 这里从 ``updates`` 里读出来。

        Args:
            payload: 更新负载。

        Returns:
            SSE 帧文本。
        """
        if not isinstance(payload, dict):
            return ""

        frames: list[str] = []
        for node_update in payload.values():
            if not isinstance(node_update, dict):
                continue
            for message in node_update.get("messages", []) or []:
                calls = getattr(message, "tool_calls", None)
                if not isinstance(calls, list):
                    continue
                for call in calls:
                    if not isinstance(call, dict):
                        continue
                    frames.append(
                        sse_event(
                            EVENT_TOOL_CALL,
                            {
                                "name": str(call.get("name", "")),
                                "args": call.get("args", {}),
                            },
                        )
                    )

            # 引用列表：中间件把结果写进 state 的 citations 字段
            citations = node_update.get("citations")
            if isinstance(citations, list) and citations:
                frames.append(sse_event(EVENT_CITATIONS, {"sources": citations}))

            # 挂起的审批单：写审批中间件把结果写进 state 的 pending_approvals 字段
            approvals = node_update.get("pending_approvals")
            if isinstance(approvals, list) and approvals:
                for approval in approvals:
                    if isinstance(approval, dict):
                        frames.append(sse_event(EVENT_APPROVAL, approval))

            # token 用量：可观测性中间件把结果写进 state 的 usage 字段
            usage = node_update.get("usage")
            if isinstance(usage, dict) and usage:
                frames.append(sse_event(EVENT_USAGE, usage))

            # 路由判定：让前端知道「这轮是谁接的、为什么」
            routing = node_update.get("routing_reason")
            agent_name = node_update.get("agent_name")
            if routing or agent_name:
                frames.append(
                    sse_event(
                        EVENT_ROUTING,
                        {
                            "agent": str(agent_name or ""),
                            "reason": str(routing or ""),
                        },
                    )
                )

        return "".join(frames)

    def _translate_custom(self, payload: Any) -> str:
        """翻译自定义事件。

        Args:
            payload: 自定义负载。

        Returns:
            SSE 帧文本。
        """
        if not isinstance(payload, dict):
            return ""
        kind = str(payload.get("type", ""))
        if kind == "citations":
            return sse_event(EVENT_CITATIONS, {"sources": payload.get("sources", [])})
        if kind == "approval":
            return sse_event(EVENT_APPROVAL, payload)
        if kind == "usage":
            return sse_event(EVENT_USAGE, payload)
        return ""


__all__ = [
    "EVENT_APPROVAL",
    "EVENT_CITATIONS",
    "EVENT_DONE",
    "EVENT_ERROR",
    "EVENT_ROUTING",
    "EVENT_TOKEN",
    "EVENT_TOOL_CALL",
    "EVENT_TOOL_RESULT",
    "EVENT_USAGE",
    "StreamTranslator",
    "error_frame",
    "sse_event",
]
