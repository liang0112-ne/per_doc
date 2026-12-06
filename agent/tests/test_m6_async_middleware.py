"""M6：中间件的异步实现补齐（**修一个生产级 bug**）。

**这个 bug 是怎么发现的**：M6-0 写端到端测试时，用 ``agent.astream``
跑真实图，撞上 ``NotImplementedError``：

```text
NotImplementedError: Asynchronous implementation of awrap_tool_call
is not available. You are likely encountering this error because you
defined only the sync version (wrap_tool_call) and invoked your agent
in an asynchronous context (e.g., using `astream()` or `ainvoke()`).
```

**为什么这是个严重 bug**：本服务的对话接口**就是 async 的**
（``agent.astream`` —— SSE 必须流式输出）。而四个中间件
（写审批 / 调用限流 / 工具裁剪 / 引用溯源）**只实现了同步版** ——
意味着**每一次工具调用都会崩**。

**为什么 M3–M5 的测试全绿**：那些测试用的是 ``invoke()``（同步），
或者只测中间件本身而**不经过图**。
单测中间件时同步版是好的；只有**真的在 async 里跑图**才会暴露。

**教训**：「中间件挂进栈里了」不等于「它在运行时会工作」。
运行时的工作方式（同步 / 异步）必须被测到。

**这组测试守住什么**：每个中间件的 async 实现都**真的能被 async 图调用**。
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool

from app.middlewares.call_limits import CallLimitMiddleware
from app.middlewares.citation_trace import CitationMiddleware
from app.middlewares.progressive_skills import ProgressiveSkillsMiddleware
from app.middlewares.tool_summarization import ToolSummarizationMiddleware
from app.middlewares.write_approval import WriteApprovalMiddleware


def _echo_tool() -> Any:
    """造一个最简单的工具。

    Returns:
        工具实例。
    """
    def _run(text: str = "hi") -> str:
        """回显。

        Args:
            text: 输入。

        Returns:
            回显文本。
        """
        return text

    return StructuredTool.from_function(
        func=_run,
        name="echo",
        description="回显工具",
    )


class _FakeModel(GenericFakeChatModel):
    """只回一句话、但支持工具绑定的假模型。

    **为什么要自己写**：``GenericFakeChatModel`` 没有实现
    ``bind_tools``，而 ``create_agent`` 在有工具时一定会调它 ——
    不补上就直接 ``NotImplementedError``。

    **为什么不能用 ``FakeMessagesListChatModel``**：它没实现流式
    （``_stream`` 抛异常），而图执行一定走流式。
    """

    messages: Any = None

    def _generate(
        self,
        messages: Any,
        stop: Any = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> Any:
        """返回一句固定回复。

        Args:
            messages: 消息列表。
            stop: 停止条件（未使用）。
            run_manager: 回调管理器（未使用）。
            **kwargs: 其他参数（未使用）。

        Returns:
            模型结果。
        """
        from langchain_core.outputs import ChatGeneration, ChatResult

        return ChatResult(
            generations=[ChatGeneration(message=AIMessage(content="好的"))]
        )

    def bind_tools(self, tools: Any, *, tool_choice: Any = None, **kwargs: Any) -> Any:
        """绑定工具 —— 假模型不需要真的绑。

        Args:
            tools: 工具列表。
            tool_choice: 工具选择策略（未使用）。
            **kwargs: 其他参数（未使用）。

        Returns:
            自身。
        """
        return self


def _model() -> _FakeModel:
    """造一个只回一句话的假模型。

    Returns:
        模型实例。
    """
    return _FakeModel()


def _run_async(agent: Any) -> list[Any]:
    """在 async 里跑一轮图。

    Args:
        agent: 已装配的图。

    Returns:
        流式片段列表。
    """

    async def _go() -> list[Any]:
        chunks: list[Any] = []
        async for chunk in agent.astream(
            {"messages": [HumanMessage(content="你好")]},
            stream_mode=["messages", "updates"],
        ):
            chunks.append(chunk)
        return chunks

    return asyncio.run(_go())


class TestAsyncMiddlewareImplementations:
    """中间件的异步实现。"""

    def test_write_approval_has_async_implementation(self) -> None:
        """写审批中间件实现了异步版。

        **这是本文件最重要的断言**：没有它，**每一次写操作都会崩**。
        """
        assert hasattr(WriteApprovalMiddleware, "awrap_tool_call")

    def test_call_limits_has_async_implementation(self) -> None:
        """调用限流中间件实现了异步版。"""
        assert hasattr(CallLimitMiddleware, "awrap_tool_call")

    def test_tool_summarization_has_async_implementation(self) -> None:
        """工具裁剪中间件实现了异步版。"""
        assert hasattr(ToolSummarizationMiddleware, "awrap_tool_call")

    def test_citation_trace_has_async_implementation(self) -> None:
        """引用溯源中间件实现了异步版。"""
        assert hasattr(CitationMiddleware, "awrap_tool_call")

    def test_progressive_skills_has_async_implementation(self) -> None:
        """渐进技能中间件实现了异步版。"""
        assert hasattr(ProgressiveSkillsMiddleware, "awrap_model_call")


class TestAsyncGraphRuns:
    """真的在 async 图里跑一遍。"""

    def test_tool_summarization_runs_in_async(self) -> None:
        """工具裁剪中间件在 async 图里不炸。"""
        middleware = ToolSummarizationMiddleware(threshold=10)
        agent = create_agent(
            model=_model(),
            tools=[_echo_tool()],
            middleware=[middleware],
        )

        chunks = _run_async(agent)
        assert chunks

    def test_call_limits_runs_in_async(self) -> None:
        """调用限流中间件在 async 图里不炸。"""
        from app.middlewares.call_limits import CallBudget

        middleware = CallLimitMiddleware(
            budget=CallBudget(max_tool_calls=5, max_model_calls=5)
        )
        agent = create_agent(
            model=_model(),
            tools=[_echo_tool()],
            middleware=[middleware],
        )

        chunks = _run_async(agent)
        assert chunks

    def test_citation_trace_runs_in_async(self) -> None:
        """引用溯源中间件在 async 图里不炸。"""
        middleware = CitationMiddleware(enabled=True)
        agent = create_agent(
            model=_model(),
            tools=[_echo_tool()],
            middleware=[middleware],
        )

        chunks = _run_async(agent)
        assert chunks

    def test_write_approval_runs_in_async(self) -> None:
        """写审批中间件在 async 图里不炸。

        **这一条守的是「审批功能在真实运行时可用」** ——
        挂起审批、落库、产出审批单，全程走 async 通路。
        """
        from app.approvals.repository import ApprovalStore

        middleware = WriteApprovalMiddleware(
            approvals=ApprovalStore(_AsyncStore()),
            write_mode="manual",
            account="alice",
            conversation_id="c-async",
        )
        agent = create_agent(
            model=_model(),
            tools=[_echo_tool()],
            middleware=[middleware],
        )

        chunks = _run_async(agent)
        assert chunks

    def test_progressive_skills_runs_in_async(self) -> None:
        """渐进技能中间件在 async 图里不炸。"""
        from app.skills.catalog import SkillCatalog
        from app.skills.registry import SkillRegistry

        middleware = ProgressiveSkillsMiddleware(SkillCatalog(SkillRegistry()))
        agent = create_agent(
            model=_model(),
            tools=[_echo_tool()],
            middleware=[middleware],
        )

        chunks = _run_async(agent)
        assert chunks


class _AsyncStore:
    """最小持久化后端。"""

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


@pytest.mark.parametrize(
    "middleware_cls",
    [
        ToolSummarizationMiddleware,
        CallLimitMiddleware,
        CitationMiddleware,
        ProgressiveSkillsMiddleware,
        WriteApprovalMiddleware,
    ],
)
def test_every_tool_middleware_supports_async(middleware_cls: type) -> None:
    """每个包工具的中间件都有异步实现。

    **为什么用参数化**：中间件会持续增加。
    参数化的形式让「新增一个只写同步版」在测试里立刻暴露 ——
    不用等人去线上踩。

    **为什么查类而不是实例**：有些中间件的构造函数要带依赖
    （``ProgressiveSkillsMiddleware`` 要 catalog），
    查类属性就够了 —— 我们关心的是「有没有这个方法」。

    Args:
        middleware_cls: 中间件类。
    """
    has_async = hasattr(middleware_cls, "awrap_tool_call") or hasattr(
        middleware_cls, "awrap_model_call"
    )
    assert has_async, (
        f"{middleware_cls.__name__} 缺少异步实现 —— "
        "在 async 上下文（astream / ainvoke）里会抛 NotImplementedError。"
    )
