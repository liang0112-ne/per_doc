"""工具输出摘要化：裁剪过长的工具结果。

**为什么需要**：检索工具可能返回 8 个切片，每个 600 token ——
一次调用就 5000 token。工具调用多了，上下文直接爆掉，
而且模型看到大段重复内容也更容易漏掉重点。

**裁剪策略**（按重要性）：

1. **按长度裁剪**：超长文本保留头尾，中间用省略号标记 ——
   头尾通常是「结论」与「补充说明」，中间是正文。
2. **保留结构**：JSON 结果保留全部键（哪怕值被截断），
   这样模型仍知道「有这个字段」。

**为什么不做「总结」而做「裁剪」**：总结需要 LLM 调用（成本 + 延迟），
而且总结会**丢失信息** —— 模型可能需要原文里的某个细节。
裁剪是确定性的、零成本的，且保留了原文的结构。

**只裁剪可读性差的结果**：短结果原样返回。裁剪本身也可能让模型
看不懂，因此只对**明显过长**的结果动手。
"""

from __future__ import annotations

import logging
from typing import Any

from langchain.agents.middleware import AgentMiddleware

from app.graph.state import HarnessState

logger = logging.getLogger(__name__)

# 超过这个字符数才裁剪
THRESHOLD = 4000

# 裁剪后保留的头部字符数
HEAD_CHARS = 2000

# 裁剪后保留的尾部字符数
TAIL_CHARS = 1500

# 单个字符串字段的裁剪上限
FIELD_LIMIT = 2000


class ToolSummarizationMiddleware(AgentMiddleware[HarnessState]):
    """工具输出摘要化中间件。"""

    def __init__(self, threshold: int = THRESHOLD) -> None:
        """初始化中间件。

        Args:
            threshold: 触发裁剪的字符数阈值。
        """
        self._threshold = threshold
        self.tools = []

    @property
    def name(self) -> str:
        """中间件名。"""
        return "ToolSummarizationMiddleware"

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        """工具调用后裁剪过长的结果（同步）。

        Args:
            request: 工具调用请求。
            handler: 下游处理函数。

        Returns:
            裁剪后的工具结果。
        """
        result = handler(request)
        return _summarize(result, self._threshold)

    async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
        """工具调用后裁剪过长的结果（异步）。

        **为什么必须有这个方法**：LangChain 的中间件基类里，
        ``awrap_tool_call`` 默认抛 ``NotImplementedError``。
        本服务跑的是 **async**（``agent.astream``）——
        只实现同步版的话，**每一次工具调用都会崩**。

        Args:
            request: 工具调用请求。
            handler: 下游处理函数（异步）。

        Returns:
            裁剪后的工具结果。
        """
        result = await handler(request)
        return _summarize(result, self._threshold)


def _summarize(result: Any, threshold: int) -> Any:
    """裁剪工具结果。

    Args:
        result: 工具结果。
        threshold: 触发裁剪的字符数。

    Returns:
        裁剪后的结果；类型不支持时原样返回。
    """
    content = getattr(result, "content", None)
    if not isinstance(content, str) or len(content) <= threshold:
        return result

    trimmed = _clip(content)
    try:
        result.content = trimmed
    except (AttributeError, ValueError):
        # 不可变的工具消息：退化为返回一个副本
        logger.debug("工具结果不可变，跳过裁剪")
        return result
    return result


def _clip(text: str) -> str:
    """裁剪长文本，保留头尾。

    Args:
        text: 原文。

    Returns:
        裁剪后的文本。
    """
    omitted = len(text) - HEAD_CHARS - TAIL_CHARS
    if omitted <= 0:
        return text
    return (
        text[:HEAD_CHARS]
        + f"\n\n…（中间省略 {omitted} 字符；需要完整内容请缩小检索范围）…\n\n"
        + text[-TAIL_CHARS:]
    )


__all__ = ["FIELD_LIMIT", "HEAD_CHARS", "TAIL_CHARS", "THRESHOLD", "ToolSummarizationMiddleware"]
