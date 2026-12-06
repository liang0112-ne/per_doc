"""引用溯源中间件：捕获检索结果，产出可核对的引用。

**为什么在中间件里做**：引用编号 ``[KB-1]`` 的语义是「第 1 条检索结果」。
这个顺序**只有在检索发生的那一刻才能确定** —— 事后重跑检索可能得到不同顺序，
模型的编号就对不上了。因此必须在工具执行时**当场记录**。

**三层职责**：

| 时机 | 做什么 | 为什么 |
|---|---|---|
| 工具执行后 | 记录检索到的切片 | 编号的语义由检索顺序决定 |
| 模型回答后 | 把 ``[KB-x]`` 绑定到切片 | 模型写的编号只是字符串 |
| 绑定完成后 | 写进 state 的 ``citations`` | 前端要渲染引用列表 |

**为什么用「状态更新」而不是「自定义事件」**（实测结论，RK19）：
LangGraph 在 **Python 3.10 的 async 模式**下用独立的 asyncio Task 跑节点，
``contextvar`` **不跨 Task 传播**。于是：

- ``langgraph.config.get_stream_writer()`` → ``RuntimeError:
  Called get_config outside of a runnable context``
- ``runtime.stream_writer`` → 同样的错

也就是说 ``stream_mode="custom"`` 这条路在 3.10 的 async 下**根本发不出事件**
（LangGraph 官方文档也明确警告了这一点）。
而 ``after_model`` / ``after_agent`` **返回状态增量**这条路是通的 ——
实测状态里的 ``citations`` 会作为 ``updates`` 事件正常流出。

因此引用通过 state 回传，由 ``StreamTranslator`` 翻译成 ``citations`` 事件。
**这条结论是实测出来的，不是推测** —— 见 ``docs/modules/AGENT.md`` 的 RK19。

**幻觉引用的处理**：模型写了 ``[KB-9]`` 但只检索到 2 条 ——
这条引用**不进 state 的 citations**（前端列表里不会显示），
但会被**记进评审结果**，让规则评审能识别「模型在编造引用」。
"""

from __future__ import annotations

import json
import logging
from typing import Any

from langchain.agents.middleware import AgentMiddleware

from app.citations.extractor import build_citations, extract_citation_indices
from app.citations.tracker import CitationTracker
from app.graph.state import HarnessState

logger = logging.getLogger(__name__)

# 会记录检索结果的工具名
#
# **为什么按工具名白名单而不是「所有工具都记」**：只读工具里只有检索类
# 的工具会返回切片。其它工具（列库、读文档）的结果不是「候选切片」，
# 混进来会让引用编号指向不相干的内容。
CITATION_TOOLS = frozenset({"search_chunks", "read_chunk_neighbors"})


class CitationMiddleware(AgentMiddleware[HarnessState]):
    """引用溯源中间件。

    Attributes:
        tracker: 本轮检索结果记录。
        enabled: 是否启用（只读问答类智能体启用）。
    """

    state_schema = HarnessState

    def __init__(self, *, enabled: bool = True) -> None:
        """初始化中间件。

        Args:
            enabled: 是否启用引用溯源。
        """
        self._tracker = CitationTracker()
        self._enabled = enabled
        self.tools = []

    @property
    def name(self) -> str:
        """中间件名。"""
        return "CitationMiddleware"

    @property
    def tracker(self) -> CitationTracker:
        """本轮的检索结果记录。"""
        return self._tracker

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        """工具执行后记录检索结果（同步）。

        Args:
            request: 工具调用请求。
            handler: 下游处理函数。

        Returns:
            工具结果（原样返回，只做旁路记录）。
        """
        result = handler(request)
        return self._record(request, result)

    async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
        """工具执行后记录检索结果（异步）。

        **为什么必须有这个方法**：LangChain 的中间件基类里，
        ``awrap_tool_call`` 默认抛 ``NotImplementedError``。
        本服务跑的是 **async**（``agent.astream``）——
        只实现同步版的话，**每一次工具调用都会崩**，
        引用溯源等于完全不可用。

        Args:
            request: 工具调用请求。
            handler: 下游处理函数（异步）。

        Returns:
            工具结果（原样返回，只做旁路记录）。
        """
        result = await handler(request)
        return self._record(request, result)

    def _record(self, request: Any, result: Any) -> Any:
        """把检索结果记进 tracker。

        **为什么抽出来**：同步与异步两个入口的记录逻辑**必须完全一致** ——
        两份实现迟早会漂移，而漂移的表现是「同步能溯源、异步不能」。

        Args:
            request: 工具调用请求。
            result: 工具结果。

        Returns:
            工具结果（原样返回）。
        """
        if not self._enabled:
            return result

        call = getattr(request, "tool_call", None)
        tool_name = ""
        if isinstance(call, dict):
            tool_name = str(call.get("name", ""))
        if tool_name not in CITATION_TOOLS:
            return result

        chunks = _extract_chunks(result)
        if chunks:
            self._tracker.record(chunks)
        return result

    def after_agent(self, state: HarnessState, runtime: Any) -> dict[str, Any] | None:
        """一轮结束时绑定引用。

        **为什么放在 ``after_agent`` 而不是 ``after_model``**：
        评审环节可能触发**返工**（模型重做回答）。
        在 ``after_model`` 里绑定会拿到「被返工掉的那版回答」的引用编号 ——
        而最终展示给用户的是返工后的版本，编号就对不上了。
        ``after_agent`` 拿到的是**最终产出**。

        Args:
            state: 当前状态。
            runtime: 运行时（未使用，签名对齐框架）。

        Returns:
            状态更新（含引用列表）；没有引用时返回 ``None``。
        """
        if not self._enabled:
            return None

        answer = _last_answer_text(state)
        if not answer:
            return None

        indices = extract_citation_indices(answer)
        if not indices:
            return None

        result = build_citations(answer, self._tracker.items)
        if result.invalid_indices:
            logger.info(
                "检测到 %s 条无效引用（编号超出检索结果范围）：%s",
                len(result.invalid_indices),
                "、".join(str(item) for item in result.invalid_indices),
            )

        if not result.citations:
            return None

        sources = result.to_sources()
        return {
            "citations": sources,
            "review_result": {
                "citation_indices": list(result.used_indices),
                "invalid_citation_indices": list(result.invalid_indices),
                "valid_citation_count": len(result.citations),
            },
        }


def _extract_chunks(result: Any) -> list[dict[str, Any]]:
    """从工具结果里提取切片列表。

    **为什么要容错**：工具结果是 ``ToolMessage``，其 ``content`` 可能是
    字符串（JSON 文本）也可能是列表。两种都要能处理 ——
    工具实现改了格式，这里不该崩。

    Args:
        result: 工具结果。

    Returns:
        切片字典列表；解析不出来时返回空列表。
    """
    content = getattr(result, "content", None)
    payload: Any = None

    if isinstance(content, str):
        try:
            payload = json.loads(content)
        except ValueError:
            return []
    elif isinstance(content, list):
        # 多段内容里找第一段能解析成 JSON 的
        for block in content:
            if isinstance(block, str):
                try:
                    payload = json.loads(block)
                    break
                except ValueError:
                    continue
            if isinstance(block, dict) and "text" in block:
                try:
                    payload = json.loads(str(block["text"]))
                    break
                except ValueError:
                    continue

    if not isinstance(payload, dict):
        return []

    chunks = payload.get("chunks")
    if not isinstance(chunks, list):
        return []
    return [item for item in chunks if isinstance(item, dict)]


def _last_answer_text(state: HarnessState) -> str:
    """取最后一条 AI 消息的文本。

    Args:
        state: 当前状态。

    Returns:
        文本；没有 AI 消息时返回空串。
    """
    messages = state.get("messages") or []
    for message in reversed(messages):
        if getattr(message, "type", "") != "ai":
            continue
        content = getattr(message, "content", "")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for block in content:
                if isinstance(block, dict) and isinstance(block.get("text"), str):
                    parts.append(block["text"])
            return " ".join(parts)
    return ""


__all__ = ["CITATION_TOOLS", "CitationMiddleware"]
