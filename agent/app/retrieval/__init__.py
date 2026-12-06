"""智能体检索层（M2）。

**模块清单**：

| 模块 | 职责 |
|---|---|
| ``chunker`` | 切片策略的 Protocol 与 ``Chunk`` 数据结构 |
| ``chunkers`` | 四个内置切片策略 |
| ``registry`` | 切片策略注册表（唯一注册入口） |
| ``script_chunker`` | 外部脚本切片器 |
| ``embedding`` | 嵌入提供方（本地 fastembed / OpenAI 兼容 API） |
| ``searcher`` | RRF 融合与内存向量索引 |
| ``service`` | 编排层：切片 → 向量 → 落库 → 检索 |

**依赖方向**（规则 A1）：本包**不 import** per_doc 的任何包，
只经 ``app.integrations.per_doc_client`` 走 HTTP。
"""

from __future__ import annotations

from app.retrieval.chunker import Chunk, Chunker, estimate_tokens
from app.retrieval.embedding import (
    EmbeddingProvider,
    LocalEmbeddingProvider,
    OpenAICompatEmbeddingProvider,
    build_provider,
)
from app.retrieval.registry import available_strategies, get_chunker, register_chunker
from app.retrieval.searcher import (
    RetrievedChunk,
    SearchResult,
    VectorIndex,
    cosine_similarity,
    rrf_fuse,
)
from app.retrieval.service import RetrievalService, content_hash

__all__ = [
    "Chunk",
    "Chunker",
    "EmbeddingProvider",
    "LocalEmbeddingProvider",
    "OpenAICompatEmbeddingProvider",
    "RetrievedChunk",
    "RetrievalService",
    "SearchResult",
    "VectorIndex",
    "available_strategies",
    "build_provider",
    "content_hash",
    "cosine_similarity",
    "estimate_tokens",
    "get_chunker",
    "register_chunker",
    "rrf_fuse",
]
