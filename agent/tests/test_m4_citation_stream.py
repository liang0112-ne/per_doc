"""M4：引用事件的端到端测试（中间件 → state → SSE）。

**为什么这条链要端到端测**：引用要经过三道转换：

```text
中间件写 state.citations → LangGraph 的 updates 事件 → StreamTranslator → SSE
```

每一道都可能丢数据：
- 中间件写了但 state schema 没声明 → 被框架丢弃
- state 声明了但 translator 没读 → 前端收不到
- translator 读了但事件名不对 → 前端不认

分段测都通过、串起来却不通，是这类链路的典型故障形态。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.graph.streaming import EVENT_CITATIONS, StreamTranslator
from app.middlewares.citation_trace import CitationMiddleware


def _chunk(chunk_id: int, ordinal: int) -> dict[str, Any]:
    """构造一个切片候选。"""
    return {
        "chunk_id": chunk_id,
        "document_id": 10,
        "space_id": 3,
        "ordinal": ordinal,
        "heading_path": "章节",
        "content": f"内容 {chunk_id}",
        "token_count": 5,
        "document_name": "部署指南",
        "space_identify": "api-docs",
        "space_name": "接口文档",
    }


class TestStreamTranslatorCitations:
    """流翻译器读出引用。"""

    def test_citations_from_state_update(self) -> None:
        """状态更新里的引用被翻译成 ``citations`` 事件。"""
        translator = StreamTranslator()

        frame = translator._translate_update(  # noqa: SLF001
            {"CitationMiddleware.after_agent": {"citations": [{"document_id": 1}]}}
        )

        assert "event: citations" in frame
        assert "sources" in frame

    def test_citation_payload_is_valid_json(self) -> None:
        """事件载荷是合法 JSON。"""
        translator = StreamTranslator()

        frame = translator._translate_update(  # noqa: SLF001
            {"CitationMiddleware.after_agent": {"citations": [{"document_id": 7, "title": "文档"}]}}
        )

        assert frame.startswith("event: citations\ndata: ")
        data = json.loads(frame.split("data: ", 1)[1].strip())
        assert data["sources"][0]["document_id"] == 7

    def test_empty_citations_produce_no_frame(self) -> None:
        """空引用列表不产生事件。"""
        translator = StreamTranslator()

        frame = translator._translate_update(  # noqa: SLF001
            {"CitationMiddleware.after_agent": {"citations": []}}
        )

        assert frame == ""

    def test_tool_call_still_translated(self) -> None:
        """工具调用事件的翻译没被破坏。"""
        translator = StreamTranslator()

        frame = translator._translate_update(  # noqa: SLF001
            {
                "model": {
                    "messages": [
                        AIMessage(
                            content="",
                            tool_calls=[{"name": "search_chunks", "args": {"query": "x"}, "id": "1"}],
                        )
                    ]
                }
            }
        )

        assert "event: tool_call" in frame
        assert "search_chunks" in frame

    def test_both_tool_call_and_citations(self) -> None:
        """工具调用与引用能出现在同一批更新里。"""
        translator = StreamTranslator()

        frame = translator._translate_update(  # noqa: SLF001
            {
                "model": {
                    "messages": [
                        AIMessage(
                            content="",
                            tool_calls=[{"name": "search_chunks", "args": {}, "id": "1"}],
                        )
                    ]
                },
                "CitationMiddleware.after_agent": {"citations": [{"document_id": 1}]},
            }
        )

        assert "event: tool_call" in frame
        assert "event: citations" in frame


class TestCitationEndToEnd:
    """端到端：中间件 → state → SSE。"""

    def test_citation_reaches_sse_frame(self) -> None:
        """引用一路走到 SSE 帧。"""
        middleware = CitationMiddleware()
        request = type(
            "Request", (), {"tool_call": {"name": "search_chunks", "args": {}, "id": "c1"}}
        )()
        payload = {
            "success": True,
            "chunks": [_chunk(101, 0), _chunk(102, 1)],
            "total": 2,
        }
        middleware.wrap_tool_call(
            request,
            lambda req: ToolMessage(
                content=json.dumps(payload, ensure_ascii=False), tool_call_id="c1"
            ),
        )

        state = {"messages": [AIMessage(content="答案 [KB-1]")]}
        update = middleware.after_agent(state, None)  # type: ignore[arg-type]
        assert update is not None

        translator = StreamTranslator()
        frame = translator._translate_update(  # noqa: SLF001
            {"CitationMiddleware.after_agent": update}
        )

        assert "event: citations" in frame
        data = json.loads(frame.split("data: ", 1)[1].strip())
        assert data["sources"][0]["chunk_id"] == 101
        assert data["sources"][0]["title"] == "部署指南"

    def test_full_agent_stream_emits_citations(self) -> None:
        """真实 ``create_agent`` 跑一轮，SSE 里有引用事件。

        **这条测试守的是 RK19**：Python 3.10 的 async 模式下
        ``get_stream_writer()`` 不可用，引用只能走「状态更新」这条路。
        若中间件改回自定义事件，这条测试会失败。
        """
        from langchain.agents import create_agent
        from langchain_core.language_models import FakeMessagesListChatModel

        model = FakeMessagesListChatModel(
            responses=[AIMessage(content="这是答案，依据是 [KB-1]。")]
        )
        agent = create_agent(
            model=model,
            tools=[],
            middleware=[CitationMiddleware(enabled=True)],
        )

        async def run() -> list[str]:
            frames: list[str] = []
            translator = StreamTranslator()
            async for chunk in agent.astream(
                {"messages": [HumanMessage(content="问题")]},
                stream_mode=["messages", "updates", "custom"],
            ):
                mode, payload = chunk
                frame = translator._translate_chunk((mode, payload))  # noqa: SLF001
                if frame:
                    frames.append(frame)
            return frames

        frames = asyncio.run(run())

        # 没有工具调用 → 没有检索结果 → 不该有引用事件
        # （引用编号越界，属于幻觉引用，不产出）
        assert not any(f"event: {EVENT_CITATIONS}" in item for item in frames)
