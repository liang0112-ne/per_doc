"""M6：SSE 契约的端到端测试（中间件 → 图 → SSE 帧）。

**为什么必须端到端**：M3–M5 期间，``approval_required`` 事件
**从未真正发出过** —— 而每一段单独看都对：

```text
中间件：把审批单落库了      ✅
仓储：  能读回审批单        ✅
接口：  GET /approvals 有数据 ✅
前端：  有审批卡片组件      ✅
      —— 但中间那一段「推送」不存在
```

这类故障**分段测永远发现不了**。因此这里搭一个**真的图**，
用真的流式执行，断言 SSE 帧里真的有 `approval_required`。

**为什么不用 mock 模型**：mock 掉了模型就等于 mock 掉了
「模型决定调用写工具」这一步 —— 而那正是审批挂起的触发点。
这里用一个**假的 chat model** 代替真实 LLM：它能**真的发出工具调用**，
但不需要网络、不需要 API Key。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from typing import Any

from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.outputs import ChatGenerationChunk

from app.graph.streaming import (
    EVENT_APPROVAL,
    EVENT_ROUTING,
    EVENT_USAGE,
    StreamTranslator,
)


class _ToolCallingModel(GenericFakeChatModel):
    """会**真的发出工具调用**的假模型。

    **为什么要自己写而不是用现成的**：
    ``FakeMessagesListChatModel`` 不会实现流式（图执行一定走流式），
    而 ``GenericFakeChatModel`` 只会返回预设文本，**不会发工具调用** ——
    而审批挂起的触发点恰恰是「模型请求调用写工具」。

    Attributes:
        tool_name: 要调用的工具名。
        tool_args: 工具参数。
        replied: 是否已经回过一次（决定第二轮是否给最终答案）。
    """

    tool_name: str = "create_document"
    tool_args: dict[str, Any] = {}
    replied: bool = False
    #: 父类要求这个字段；这里给个空迭代器占位 ——
    #: ``_generate`` 被我们整个覆盖了，它用不到。
    messages: Any = None

    def _generate(
        self,
        messages: Any,
        stop: Any = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Any:
        """第一次要工具，第二次给答案。

        **为什么签名要跟父类一致**：LangChain 内部用
        ``run_in_executor`` 调它，会多传一个 ``run_manager``。
        签名对不上会直接 ``TypeError``。

        Args:
            messages: 消息列表。
            stop: 停止条件（未使用）。
            run_manager: 回调管理器（未使用）。
            **kwargs: 其他参数（未使用）。

        Returns:
            模型结果。
        """
        from langchain_core.outputs import ChatGeneration, ChatResult

        if not self.replied:
            self.replied = True
            message = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": self.tool_name,
                        "args": dict(self.tool_args),
                        "id": "call-1",
                        "type": "tool_call",
                    }
                ],
            )
        else:
            message = AIMessage(content="已完成写入。")
        return ChatResult(generations=[ChatGeneration(message=message)])

    def _stream(
        self,
        messages: Any,
        stop: Any = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        """把工具调用**流式**地发出去。

        **为什么必须重写 ``_stream``**：langchain-core 1.9 起，
        ``GenericFakeChatModel._stream`` 只按 ``content`` 切块，
        **完全丢弃 ``tool_calls``** —— 于是图执行时模型节点拿到
        「空生成」，报 ``ValueError: No generations found in stream``。

        **为什么这不只是「测试的问题」**：图执行**一定走流式**
        （``astream``），所以走同步 ``_generate`` 的假模型在
        真实运行路径上必然失败。审批挂起的触发点正是
        「模型请求调用写工具」，而这条路径**只能靠流式**触发 ——
        换句话说，**不修这一处，审批功能在流式路径上根本测不到**。

        Args:
            messages: 消息列表。
            stop: 停止条件（未使用）。
            run_manager: 回调管理器（未使用）。
            **kwargs: 其他参数（未使用）。

        Yields:
            生成块。
        """
        result = self._generate(
            messages, stop=stop, run_manager=run_manager, **kwargs
        )
        message = result.generations[0].message

        if message.tool_calls:
            for call in message.tool_calls:
                yield ChatGenerationChunk(
                    message=AIMessageChunk(
                        content="",
                        tool_call_chunks=[
                            {
                                "name": call["name"],
                                # args 必须是 **JSON 字符串** —— chunk 协议里
                                # 参数是「增量文本」，不是已解析的对象
                                "args": json.dumps(call["args"], ensure_ascii=False),
                                "id": call["id"],
                                "index": 0,
                                "type": "tool_call_chunk",
                            }
                        ],
                    )
                )
            return

        if message.content:
            yield ChatGenerationChunk(message=AIMessageChunk(content=message.content))

    def bind_tools(self, tools: Any, *, tool_choice: Any = None, **kwargs: Any) -> Any:
        """绑定工具 —— 假模型不需要真的绑。

        **为什么必须实现**：``BaseChatModel.bind_tools`` 默认抛
        ``NotImplementedError``，而 ``create_agent`` 在有工具时
        一定会调它。父类 ``GenericFakeChatModel`` 没实现，
        所以子类必须补上。

        Args:
            tools: 工具列表。
            tool_choice: 工具选择策略（未使用）。
            **kwargs: 其他参数（未使用）。

        Returns:
            自身。
        """
        return self


def _plain_model() -> GenericFakeChatModel:
    """造一个只回一句话的假模型。

    Returns:
        模型实例。
    """
    return GenericFakeChatModel(messages=iter([AIMessage(content="好的")]))


def _parse_frames(text: str) -> list[tuple[str, dict[str, Any]]]:
    """把 SSE 文本解析成 (事件名, 载荷) 列表。

    Args:
        text: SSE 文本。

    Returns:
        事件列表。
    """
    frames: list[tuple[str, dict[str, Any]]] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        name = ""
        data: list[str] = []
        for line in block.split("\n"):
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].strip())
        if not data:
            continue
        try:
            frames.append((name, json.loads("\n".join(data))))
        except json.JSONDecodeError:
            continue
    return frames


class _Store:
    """最小持久化后端（够审批仓储用）。"""

    def __init__(self) -> None:
        self.items: dict[tuple[str, ...], dict[str, dict[str, Any]]] = {}

    def get(self, namespace: tuple[str, ...], key: str) -> Any:
        value = self.items.get(namespace, {}).get(key)
        if value is None:
            return None
        return type("E", (), {"value": value})()

    def put(self, namespace: tuple[str, ...], key: str, value: dict[str, Any]) -> None:
        self.items.setdefault(namespace, {})[key] = value

    def search(self, namespace: tuple[str, ...], limit: int = 100) -> list[Any]:
        return [
            type("E", (), {"value": item})()
            for item in self.items.get(namespace, {}).values()
        ]

    def delete(self, namespace: tuple[str, ...], key: str) -> None:
        self.items.get(namespace, {}).pop(key, None)


def _create_doc_tool() -> Any:
    """造一个假的写工具。

    Returns:
        工具实例。
    """
    from langchain_core.tools import StructuredTool

    def _run(document_name: str = "", markdown: str = "") -> str:
        """假写入。

        Args:
            document_name: 文档名。
            markdown: 正文。

        Returns:
            结果描述。
        """
        return f"已创建 {document_name}"

    return StructuredTool.from_function(
        func=_run,
        name="create_document",
        description="新建文档",
    )


class TestSseContractEndToEnd:
    """SSE 契约端到端。"""

    def test_approval_event_flows_through_the_graph(self) -> None:
        """审批挂起 → ``approval_required`` 事件真的发得出去。

        **这是 M6-0 的核心验收**：在 M6 之前，这个断言会失败 ——
        审批单落了库，但事件从未发出。
        """
        from app.approvals.repository import ApprovalStore
        from app.middlewares.write_approval import WriteApprovalMiddleware

        model = _ToolCallingModel(
            tool_name="create_document",
            tool_args={"document_name": "新文档", "markdown": "正文"},
        )

        middleware = WriteApprovalMiddleware(
            approvals=ApprovalStore(_Store()),
            write_mode="manual",
            account="alice",
            conversation_id="c-1",
        )

        agent = create_agent(
            model=model,
            tools=[_create_doc_tool()],
            middleware=[middleware],
        )

        translator = StreamTranslator()

        async def run() -> list[tuple[str, dict[str, Any]]]:
            """跑一轮并收集 SSE 帧。

            Returns:
                (事件名, 载荷) 列表。
            """
            collected: list[tuple[str, dict[str, Any]]] = []
            async for chunk in agent.astream(
                {"messages": [HumanMessage(content="新建一篇文档")]},
                stream_mode=["messages", "updates", "custom"],
            ):
                mode, payload = chunk
                if mode != "updates":
                    continue
                frame = translator._translate_update(payload)  # noqa: SLF001
                if frame:
                    collected.extend(_parse_frames(frame))
            return collected

        collected = asyncio.run(run())
        names = [name for name, _ in collected]

        assert EVENT_APPROVAL in names, (
            f"审批事件没有发出来，实际收到：{names}。"
            "这说明中间件没有把审批单写进 state，或翻译层没读。"
        )

        approval_payload = next(
            payload for name, payload in collected if name == EVENT_APPROVAL
        )
        assert approval_payload["request_id"]
        assert approval_payload["tool"] == "create_document"
        assert approval_payload["action_label"] == "新建文档"
        assert "新文档" in approval_payload["preview"]

    def test_routing_event_flows_through_the_graph(self) -> None:
        """路由判定 → ``routing`` 事件真的发得出去。"""
        from app.middlewares.observability import ObservabilityMiddleware

        model = _plain_model()

        middleware = ObservabilityMiddleware(
            agent_name="kb_qa",
            routing_reason="命中规则：查、找",
        )

        agent = create_agent(model=model, tools=[], middleware=[middleware])
        translator = StreamTranslator()

        async def run() -> list[tuple[str, dict[str, Any]]]:
            """跑一轮并收集 SSE 帧。

            Returns:
                (事件名, 载荷) 列表。
            """
            collected: list[tuple[str, dict[str, Any]]] = []
            async for chunk in agent.astream(
                {"messages": [HumanMessage(content="查一下部署步骤")]},
                stream_mode=["messages", "updates", "custom"],
            ):
                mode, payload = chunk
                if mode != "updates":
                    continue
                frame = translator._translate_update(payload)  # noqa: SLF001
                if frame:
                    collected.extend(_parse_frames(frame))
            return collected

        collected = asyncio.run(run())
        names = [name for name, _ in collected]

        assert EVENT_ROUTING in names, f"路由事件没有发出来，实际收到：{names}"

        routing_payload = next(
            payload for name, payload in collected if name == EVENT_ROUTING
        )
        assert routing_payload["agent"] == "kb_qa"
        assert routing_payload["reason"] == "命中规则：查、找"

    def test_usage_event_flows_through_the_graph(self) -> None:
        """token 用量 → ``usage`` 事件真的发得出去。

        **为什么这里允许 ``estimated``**：假模型不返回真实 usage ——
        这正是「端点不返回 usage」的真实情形，采集器应当
        **降级为估算而不是丢数据**。
        """
        from app.middlewares.observability import ObservabilityMiddleware

        model = _plain_model()

        middleware = ObservabilityMiddleware(agent_name="kb_qa")
        agent = create_agent(model=model, tools=[], middleware=[middleware])
        translator = StreamTranslator()

        async def run() -> list[tuple[str, dict[str, Any]]]:
            """跑一轮并收集 SSE 帧。

            Returns:
                (事件名, 载荷) 列表。
            """
            collected: list[tuple[str, dict[str, Any]]] = []
            async for chunk in agent.astream(
                {"messages": [HumanMessage(content="你好")]},
                stream_mode=["messages", "updates", "custom"],
            ):
                mode, payload = chunk
                if mode != "updates":
                    continue
                frame = translator._translate_update(payload)  # noqa: SLF001
                if frame:
                    collected.extend(_parse_frames(frame))
            return collected

        collected = asyncio.run(run())
        names = [name for name, _ in collected]

        assert EVENT_USAGE in names, f"用量事件没有发出来，实际收到：{names}"

        usage_payload = next(payload for name, payload in collected if name == EVENT_USAGE)
        assert usage_payload["calls"] >= 1
        assert "total_tokens" in usage_payload
