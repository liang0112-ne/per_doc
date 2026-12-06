"""切片策略的抽象契约。

**为什么切片要插件化**（方案 §4.5）：
切分算法没有唯一最优解 —— 制度文档按标题切、技术文档按结构切、日志按定长切。
把它写成插件，新增策略只加一个类；换策略只改配置。

**本模块只定义契约**，不含任何实现。四个内置实现在 ``chunkers/`` 下，
外部脚本实现在 ``script_chunker.py``。

**与 per_doc 后端的关系**：agent 服务不 import per_doc 的任何包（规则 A1），
但**分词口径必须与后端一致** —— 后端写入切片索引时用 jieba 搜索引擎模式
预分词，agent 侧产出的切片正文会被后端同样地分词入库，因此**agent 侧
不需要自己分词**，它只负责按语义边界切开原文。

**token 估算是估算**：不引入 tiktoken 依赖（它对中文不准且很重），
用「中文按 1 字 ≈ 1 token、英文按 4 字符 ≈ 1 token」的启发式估算。
这个值只用于预算护栏，不参与检索打分。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class Chunk:
    """一个检索单元。

    Attributes:
        ordinal: 文档内序号，从 0 开始，**必须与原文顺序一致**。
        content: 切片正文。
        heading_path: 标题面包屑（如 ``"部署指南 > 环境变量"``）。
            命中时能让模型知道「这段话在文档的哪一节」，显著提升引用质量。
        token_count: token 估算值。
    """

    ordinal: int
    content: str
    heading_path: str = ""
    token_count: int = 0


@runtime_checkable
class Chunker(Protocol):
    """文档切片器。

    实现类必须提供 ``name`` 属性与 ``split`` 方法；
    ``name`` 是注册表的键，也是配置里 ``chunk_strategy`` 的取值。
    """

    name: str

    def split(self, markdown: str, *, document_id: int, space_id: int) -> list[Chunk]:
        """把文档正文切成切片。

        Args:
            markdown: 文档 Markdown 源码。
            document_id: 文档 id。
            space_id: 所属文档库 id。

        Returns:
            切片列表；顺序必须与原文顺序一致，``ordinal`` 从 0 连续递增。
            正文为空时返回空列表。
        """
        ...


def estimate_tokens(text: str) -> int:
    """估算一段文本的 token 数。

    **启发式而非精确值**：中文字符约 1 字 ≈ 1 token（实际中文约 1.5 字/token，
    这里保守取 1），英文与数字按 4 字符 ≈ 1 token。

    保守取值是刻意的 —— 估算偏大时只是少塞点内容进上下文，
    估算偏小则可能撑爆上下文窗口。

    Args:
        text: 待估算的文本。

    Returns:
        token 估算值；空文本返回 0。
    """
    if not text:
        return 0
    cjk = 0
    other = 0
    for char in text:
        if "\u4e00" <= char <= "\u9fff":
            cjk += 1
        else:
            other += 1
    return cjk + (other + 3) // 4


__all__ = ["Chunk", "Chunker", "estimate_tokens"]
