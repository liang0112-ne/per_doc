"""混合检索：BM25 关键词路 + 向量语义路 + RRF 融合。

**为什么是混合**：两路各有盲区 ——
BM25 匹配字面（「配置」命中不了「设定参数」），向量匹配语义但对专有名词
（产品名、错误码、接口名）不可靠。RRF（Reciprocal Rank Fusion）只用**排名**
不用**分值**，因此不需要归一化两路的分值尺度 —— BM25 分数是负数、
余弦相似度是 0~1，直接加权求和必须先归一化，RRF 绕开了这个问题。

**降级链**（延续现状设计，保证「够用即可」）：

```text
向量路可用 + 关键词路可用 → RRF 融合
向量路不可用              → 纯 BM25
关键词路不可用（FTS5 缺失）→ 纯向量
两路都不可用              → 空结果（上层自行处理）
```

**向量检索的实现**：内存里的 numpy 矩阵暴力余弦。
万级切片（≈1000 篇文档）做矩阵点积是毫秒级，
引入 Chroma/Milvus 是「为了不存在的问题增加运维负担」。
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

# RRF 平滑常数：借鉴 ERP-AGENT 的 60
DEFAULT_RRF_K = 60

# 向量检索的候选池倍数：取候选数的 N 倍送进融合
CANDIDATE_MULTIPLIER = 5

# 向量索引的默认内存上限（字节）。
#
# **为什么是 256 MB**：向量以 Python ``list[float]`` 存放在内存里，
# 每个 float 是 24 字节的 Python 对象 + 8 字节指针 ≈ 32 字节，
# 一个 768 维的向量约 24 KB。256 MB 大约能装一万条 —— 相当于
# 一千篇文档的量级，够个人文档库用，又不至于把 8 GB 内存的机器吃垮。
#
# **为什么不用条数上限**：不同嵌入模型的维度差异巨大
# （384 / 768 / 1536 维），按条数算不出真实占用 —— 那才是问题的根源。
DEFAULT_MAX_BYTES = 256 * 1024 * 1024


def _vector_bytes(dim: int) -> int:
    """估算一个向量占用的字节数。

    **为什么要估**：Python 的 ``list[float]`` 每个元素是独立的
    ``float`` 对象（24 字节）+ 指针（8 字节）。精确算需要遍历，
    而维度对整个索引是一致的 —— 算一次就够。

    Args:
        dim: 向量维度。

    Returns:
        估算的字节数；维度非法时返回 0。
    """
    if dim <= 0:
        return 0
    # float 对象 24 字节 + 列表指针 8 字节
    return dim * 32


@dataclass
class RetrievedChunk:
    """一条检索命中。

    Attributes:
        chunk_id: 切片 id。
        document_id: 所属文档 id。
        space_id: 所属文档库 id。
        ordinal: 文档内切片序号。
        heading_path: 标题面包屑。
        content: 切片正文。
        token_count: token 估算值。
        source_hash: 索引写入时的正文哈希。
        bm25_score: BM25 分数（越小越相关）；无关键词路时为 0。
        vector_score: 余弦相似度（越大越相关）；无向量路时为 0。
        fused_score: RRF 融合分（越大越相关）。
        stale: 索引是否已过期。
    """

    chunk_id: int
    document_id: int
    space_id: int
    ordinal: int
    heading_path: str
    content: str
    token_count: int
    source_hash: str
    #: 文档名 / 库标识 —— 引用列表要展示「文档名 + 章节路径」，
    #: 而这两个字段只在 per_doc 侧有权威值，因此由内部通道带回来。
    document_name: str = ""
    space_identify: str = ""
    space_name: str = ""
    bm25_score: float = 0.0
    vector_score: float = 0.0
    fused_score: float = 0.0
    stale: bool = False


@dataclass
class SearchResult:
    """一次检索的结果。

    Attributes:
        chunks: 命中列表（已按融合分降序）。
        used_vector: 是否走了向量路。
        used_keyword: 是否走了关键词路。
        degraded: 是否发生降级。
    """

    chunks: list[RetrievedChunk] = field(default_factory=list)
    used_vector: bool = False
    used_keyword: bool = False
    degraded: bool = False


def rrf_fuse(
    keyword_ranked: list[tuple[int, float]],
    vector_ranked: list[tuple[int, float]],
    k: int = DEFAULT_RRF_K,
) -> list[tuple[int, float]]:
    """用 RRF 融合两路排序。

    **只用排名，不用分值**：BM25 分数是负数、余弦相似度是 0~1，
    分值尺度完全不同。RRF 直接用「排第几」计算贡献，天然免疫尺度差异。

    Args:
        keyword_ranked: 关键词路结果（``(切片 id, 分数)``，已按相关度排序）。
        vector_ranked: 向量路结果（``(切片 id, 相似度)``，已按相似度降序）。
        k: 平滑常数；越大则头部的优势越小。取值 60 借鉴 ERP-AGENT。

    Returns:
        ``(切片 id, 融合分)`` 列表，按融合分降序。
    """
    scores: dict[int, float] = {}
    for rank, (chunk_id, _) in enumerate(keyword_ranked, start=1):
        scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
    for rank, (chunk_id, _) in enumerate(vector_ranked, start=1):
        scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda item: item[1], reverse=True)


def cosine_similarity(left: list[float], right: list[float]) -> float:
    """计算两个向量的余弦相似度。

    Args:
        left: 左侧向量。
        right: 右侧向量。

    Returns:
        相似度（0~1）；维度不匹配或零向量时返回 0。
    """
    if len(left) != len(right) or not left:
        return 0.0
    dot = 0.0
    left_norm = 0.0
    right_norm = 0.0
    for a, b in zip(left, right, strict=False):
        dot += a * b
        left_norm += a * a
        right_norm += b * b
    if left_norm <= 0.0 or right_norm <= 0.0:
        return 0.0
    return dot / (math.sqrt(left_norm) * math.sqrt(right_norm))


class VectorIndex:
    """内存向量索引。

    **为什么放内存而不是每次查数据库**：向量是稠密的，
    数据库里存的是 BLOB，每次检索都要把所有向量拉出来解码 ——
    那等于把数据库当文件读。内存矩阵 + numpy 点积是毫秒级。

    **维度一致性**：不同模型的向量维度可能不同，混在一起算相似度毫无意义。
    因此索引**只保留同一种 (provider, model) 的向量**；
    换模型时整个索引重建。

    **内存上限（``max_bytes``）**：向量索引是**无上界增长**的 ——
    文档越多、向量维度越大，占用的内存就越多。个人电脑上跑着
    一个 agent 服务，却因为索引把内存吃光，是不可接受的。

    因此索引有一个**字节上限**（不是条数上限 —— 不同模型的向量维度
    差异巨大，按条数算不出真实占用）。超过上限时**淘汰最旧的向量**
    （FIFO），索引降级为「只覆盖部分文档的子集」。

    **为什么淘汰最旧的而不是最新的**：向量索引对应的是「某个时刻的
    文档状态」。最新写入的向量与当前的嵌入模型一致性更高；
    而最旧的那批往往对应**最早索引的文档** —— 它们的正文可能早就变了
    （索引自愈会重建它们），留着反而可能给出过期答案。

    **淘汰的代价是「召回不全」而不是「检索失败」**：关键词路仍然可用，
    混合检索照常工作，只是语义召回覆盖的文档范围变小了。
    这个降级是**静默但可观测**的（``dropped`` 计数）。

    Attributes:
        provider: 嵌入提供方。
        model: 嵌入模型名。
    """

    def __init__(
        self,
        provider: str = "",
        model: str = "",
        *,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> None:
        """初始化索引。

        Args:
            provider: 嵌入提供方。
            model: 嵌入模型名。
            max_bytes: 内存上限（字节）；``0`` 表示不限制。
        """
        self.provider = provider
        self.model = model
        self._vectors: list[list[float]] = []
        self._chunk_ids: list[int] = []
        self._matrix: Any | None = None
        self._max_bytes = max(0, int(max_bytes))
        self._bytes = 0
        self._dropped = 0

    @property
    def size(self) -> int:
        """索引中的向量数量。"""
        return len(self._chunk_ids)

    @property
    def dim(self) -> int:
        """向量维度；空索引时返回 0。"""
        return len(self._vectors[0]) if self._vectors else 0

    @property
    def max_bytes(self) -> int:
        """内存上限（字节）；``0`` 表示不限制。"""
        return self._max_bytes

    @property
    def used_bytes(self) -> int:
        """当前占用的字节数（估算）。"""
        return self._bytes

    @property
    def dropped(self) -> int:
        """因超过内存上限而被淘汰的向量数。

        **为什么要暴露它**：静默淘汰会让用户困惑 ——
        「为什么有些文档搜不到」。这个计数让运维与日志都能说明原因。
        """
        return self._dropped

    @property
    def is_truncated(self) -> bool:
        """索引是否因内存上限而**不完整**。"""
        return self._dropped > 0

    def set_max_bytes(self, max_bytes: int) -> None:
        """调整内存上限（配置变更时调用）。

        **为什么可以动态调整**：上限来自后台配置（规则 A12 ——
        配置改完免重启生效）。调小之后要**立刻**淘汰多余向量，
        否则「改了配置但内存没降」就成了空话。

        Args:
            max_bytes: 新的上限（字节）；``0`` 表示不限制。
        """
        self._max_bytes = max(0, int(max_bytes))
        self._evict_to_fit()

    def add(self, chunk_id: int, vector: list[float]) -> bool:
        """加入一条向量。

        Args:
            chunk_id: 切片 id。
            vector: 向量。

        Returns:
            是否加入成功；维度不一致时返回 ``False``。
        """
        if not vector:
            return False
        if self._vectors and len(vector) != len(self._vectors[0]):
            logger.warning(
                "向量维度不一致（%s vs %s），忽略该条", len(vector), len(self._vectors[0])
            )
            return False
        self._vectors.append(vector)
        self._chunk_ids.append(chunk_id)
        self._bytes += _vector_bytes(len(vector))
        self._matrix = None
        self._evict_to_fit()
        return True

    def clear(self) -> None:
        """清空索引。"""
        self._vectors.clear()
        self._chunk_ids.clear()
        self._matrix = None
        self._bytes = 0

    def _evict_to_fit(self) -> None:
        """淘汰最旧的向量直到落回内存上限内。

        **为什么保留至少一条**：索引为空会让向量路完全失效，
        而「只剩一条」虽然召回几乎为零，至少还��「这条路是通的」。
        不过对单条就超限的情况（超大维度 + 极小上限），连一条也留不下
        —— 那就直接清空（这条路彻底不通，关键词路兜底）。

        **为什么要用「整批淘汰」而不是「逐条」**：逐条淘汰要反复
        重建 numpy 矩阵；批量淘汰只重建一次。
        """
        if self._max_bytes <= 0 or self._bytes <= self._max_bytes:
            return

        # 每条向量的字节数（同一维度下都一样）
        per_vector = _vector_bytes(self.dim)
        if per_vector <= 0:
            return

        keep = self._max_bytes // per_vector
        if keep <= 0:
            # 上限连一条都装不下 —— 这条路彻底不通
            dropped = self.size
            self.clear()
            self._dropped += dropped
            logger.warning(
                "向量索引内存上限 %s 字节过小，索引已清空（向量路不可用）",
                self._max_bytes,
            )
            return

        if self.size <= keep:
            return

        drop_count = self.size - int(keep)
        del self._vectors[:drop_count]
        del self._chunk_ids[:drop_count]
        self._bytes = len(self._vectors) * per_vector
        self._matrix = None
        self._dropped += drop_count
        logger.info(
            "向量索引超出内存上限，已淘汰最旧的 %s 条（当前 %s 条，%s 字节）",
            drop_count,
            self.size,
            self._bytes,
        )

    def search(self, query_vector: list[float], top_k: int = 20) -> list[tuple[int, float]]:
        """检索最相似的向量。

        Args:
            query_vector: 查询向量。
            top_k: 返回条数。

        Returns:
            ``(切片 id, 相似度)`` 列表，按相似度降序。
        """
        if not query_vector or not self._vectors:
            return []
        if len(query_vector) != self.dim:
            return []

        matrix = self._ensure_matrix()
        if matrix is None:
            return []

        try:
            import numpy as np  # noqa: PLC0415 - 延迟导入，可选依赖
        except ImportError:
            logger.warning("未安装 numpy，向量检索不可用（退回纯关键词路）")
            return []

        query = np.asarray(query_vector, dtype=np.float32)
        norms = np.linalg.norm(matrix, axis=1)
        query_norm = float(np.linalg.norm(query))
        if query_norm <= 0.0 or bool((norms <= 0.0).any()):
            return []

        similarity = (matrix @ query) / (norms * query_norm)
        count = min(top_k, len(similarity))
        indices = np.argsort(-similarity)[:count]
        return [
            (self._chunk_ids[int(index)], float(similarity[int(index)]))
            for index in indices
        ]

    def _ensure_matrix(self) -> Any | None:
        """构造（并缓存）numpy 矩阵。

        Returns:
            numpy 矩阵；numpy 不可用时返回 ``None``。
        """
        if self._matrix is not None:
            return self._matrix
        try:
            import numpy as np  # noqa: PLC0415 - 延迟导入，可选依赖
        except ImportError:
            return None
        if not self._vectors:
            return None
        self._matrix = np.asarray(self._vectors, dtype=np.float32)
        return self._matrix


__all__ = [
    "CANDIDATE_MULTIPLIER",
    "DEFAULT_MAX_BYTES",
    "DEFAULT_RRF_K",
    "RetrievedChunk",
    "SearchResult",
    "VectorIndex",
    "cosine_similarity",
    "rrf_fuse",
]
