"""检索服务：切片产出、向量计算、索引同步、混合检索。

**这是 M2 的编排层**，把四个模块串成一条链路：

```text
per_doc 文档正文
   ↓ ① 切片（Chunker 插件）
   ↓ ② 向量（EmbeddingProvider）
   ↓ ③ 落库（经内部通道回 per_doc）
   ↓ ④ 检索（BM25 + 向量 + RRF）
```

**职责边界（规则 A1 / A3）**：

- agent 侧**不直连** per_doc 数据库，一切存取经内部通道 HTTP；
- 切片与嵌入的**计算**只在 agent 侧（per_doc 不装模型依赖，规则 A2）；
- per_doc 侧的**分词口径**是权威的，agent 侧不重复实现分词。

**索引自愈（规则 B7）**：索引是派生数据，丢了必须能自己恢复。
本模块提供三种自愈触发（方案 §4.6.3）：

| 方式 | 触发时机 | 机制 |
|---|---|---|
| 主动通知 | per_doc 保存文档后回调 | 立即重建该文档 |
| 兜底轮询 | 定期任务 | 比对正文哈希与索引哈希 |
| 启动校验 | 进程启动时 | 文档数与 chunk 数不符则重建 |

**一致性用内容哈希，不用时间戳**：时间戳受事务提交顺序影响，
边界情况会误判；内容哈希精确，且「改了又改回原样」时索引依然有效。
"""

from __future__ import annotations

import base64
import hashlib
import logging
import struct
from dataclasses import dataclass
from typing import Any

from app.config.provider import ConfigProvider
from app.integrations.per_doc_client import PerDocClient
from app.retrieval.chunker import Chunk, Chunker
from app.retrieval.embedding import EmbeddingProvider, build_provider
from app.retrieval.registry import get_chunker
from app.retrieval.searcher import (
    CANDIDATE_MULTIPLIER,
    DEFAULT_RRF_K,
    RetrievedChunk,
    SearchResult,
    VectorIndex,
    rrf_fuse,
)

logger = logging.getLogger(__name__)

# 内部通道路径
INDEX_WRITE_PATH = "/api/internal/agent/index/document"
INDEX_DELETE_PATH = "/api/internal/agent/index/delete"
INDEX_EMBEDDINGS_PATH = "/api/internal/agent/index/embeddings"
INDEX_STATES_PATH = "/api/internal/agent/index/states"
INDEX_SEARCH_PATH = "/api/internal/agent/index/chunks"
INDEX_DETAILS_PATH = "/api/internal/agent/index/chunks/details"
INDEX_NEIGHBORS_PATH = "/api/internal/agent/index/chunks/neighbors"
INDEX_STALE_PATH = "/api/internal/agent/index/stale"
INDEX_DOCUMENT_PATH = "/api/internal/agent/index/document/{document_id}"

# 向量拉取的分页大小
EMBEDDING_PAGE_SIZE = 500

# 内部通道的超时（秒）
#
# **为什么比默认短**：检索在关键路径上（用户提问要立刻有结果），
# per_doc 不可达时应该快速降级成「关键词路」而不是让用户等 30 秒。
INTERNAL_TIMEOUT = 5

# 默认召回条数
DEFAULT_TOP_K = 8

# 单次回查切片详情的条数上限
#
# **为什么要有上限**：向量路可能有几百个命中，一次全查会让
# URL 过长（有些代理会截断）。超出部分留到下一轮。
MAX_DETAIL_FETCH = 200


def content_hash(markdown: str | None) -> str:
    """计算正文的 sha256。

    **与 per_doc 侧的口径必须一致**：同一个正文在两侧算出同一个哈希，
    否则新鲜度判定会永远认为索引过期，触发无限重建。

    Args:
        markdown: 文档正文。

    Returns:
        64 位十六进制哈希串；正文为空时返回空串。
    """
    if not markdown:
        return ""
    return hashlib.sha256(markdown.encode("utf-8")).hexdigest()


def vector_to_base64(vector: list[float]) -> str:
    """把向量编码成 base64 文本。

    Args:
        vector: 浮点列表。

    Returns:
        base64 文本。
    """
    return base64.b64encode(struct.pack(f"<{len(vector)}f", *vector)).decode("ascii")


def vector_from_base64(raw: str) -> list[float]:
    """把 base64 文本解码成浮点列表。

    Args:
        raw: base64 文本。

    Returns:
        浮点列表；解码失败时返回空列表。
    """
    try:
        data = base64.b64decode(raw, validate=True)
    except (ValueError, TypeError):
        return []
    count = len(data) // 4
    if count == 0:
        return []
    return list(struct.unpack(f"<{count}f", data[: count * 4]))


@dataclass
class IndexStats:
    """索引统计。

    Attributes:
        chunk_count: 切片总数。
        vector_count: 向量总数。
        indexed_documents: 已索引的文档数。
        stale_documents: 索引已过期的文档 id 列表。
    """

    chunk_count: int = 0
    vector_count: int = 0
    indexed_documents: int = 0
    stale_documents: list[int] | None = None


class RetrievalService:
    """检索服务。

    Attributes:
        client: per_doc 客户端（带服务密钥，走内部通道）。
        config_provider: 配置拉取器。
    """

    def __init__(
        self,
        *,
        client: PerDocClient | None = None,
        config_provider: ConfigProvider | None = None,
    ) -> None:
        """初始化检索服务。

        Args:
            client: per_doc 客户端；不传则创建带服务密钥的客户端。
            config_provider: 配置拉取器；不传则创建默认的。
        """
        self._client = client or PerDocClient(with_service_token=True).with_timeout(
            INTERNAL_TIMEOUT
        )
        self._config = config_provider or ConfigProvider()
        self._chunker: Chunker | None = None
        self._chunker_config: dict[str, Any] = {}
        self._embedder: EmbeddingProvider | None = None
        self._embedder_config: dict[str, Any] = {}
        self._vector_index = VectorIndex()
        self._chunk_meta: dict[int, RetrievedChunk] = {}
        self._index_config: dict[str, Any] = {}

    # ---------- 配置 ----------

    @property
    def vector_index_size(self) -> int:
        """内存向量索引中的向量数。"""
        return self._vector_index.size

    @property
    def vector_index_used_bytes(self) -> int:
        """内存向量索引的占用字节数（估算）。"""
        return self._vector_index.used_bytes

    @property
    def vector_index_max_bytes(self) -> int:
        """内存向量索引的上限（字节）；0 表示不限制。"""
        return self._vector_index.max_bytes

    @property
    def vector_index_truncated(self) -> bool:
        """向量索引是否因内存上限而**不完整**。"""
        return self._vector_index.is_truncated

    @property
    def vector_index_dropped(self) -> int:
        """因内存上限而被淘汰的向量数。"""
        return self._vector_index.dropped

    def apply_index_limits(self, config: dict[str, Any] | None = None) -> int:
        """把配置里的内存上限应用到向量索引。

        **为什么需要这一步**：上限来自后台配置（规则 A12 ——
        配置改完免重启生效）。索引是在进程里长期存在的，
        配置改了之后不重新应用，上限就只是个「写在配置文件里的数字」。

        **为什么在**「取配置」**时顺带应用**：取配置是每次检索都会走的路径
        （有 TTL 缓存），顺带在这里对齐上限，不需要额外的定时任务。

        Args:
            config: 检索配置；为空时自行拉取。

        Returns:
            生效后的上限（字节）。
        """
        values = config if config is not None else self.retrieval_config()
        limit_mb = _as_int(values.get("vector_index_max_mb"), 256)
        max_bytes = max(0, limit_mb) * 1024 * 1024
        self._index_config = dict(values)
        self._vector_index.set_max_bytes(max_bytes)
        return max_bytes

    def retrieval_config(self, *, force: bool = False) -> dict[str, Any]:
        """拉取检索配置分组。

        **拉不到配置时返回空字典而不是抛错**：检索在关键路径上，
        per_doc 不可达时应该退化成「默认配置 + 纯关键词路」，
        而不是让整个问答请求 500。

        Args:
            force: 强制刷新，忽略 TTL。

        Returns:
            ``retrieval`` 分组配置。
        """
        try:
            return self._config.group("retrieval", force=force)
        except Exception:  # noqa: BLE001 - 配置拉不到就用默认值降级
            logger.warning("拉取检索配置失败，使用默认配置")
            return {}

    def chunker(self, *, force: bool = False) -> Chunker:
        """取得当前切片器（按配置）。

        **配置变了就重建切片器**：切片策略、长度、重叠都影响切片边界，
        换了策略必须重新切片。

        Args:
            force: 强制刷新配置。

        Returns:
            切片器实例。
        """
        config = self.retrieval_config(force=force)
        if self._chunker is None or config != self._chunker_config or force:
            self._chunker = get_chunker(config)
            self._chunker_config = config
        return self._chunker

    def embedder(self, *, force: bool = False) -> EmbeddingProvider | None:
        """取得当前嵌入提供方（按配置）。

        Args:
            force: 强制刷新配置。

        Returns:
            嵌入提供方；配置不足时返回 ``None``。
        """
        config = self.retrieval_config(force=force)
        if self._embedder is None or config != self._embedder_config or force:
            self._embedder = build_provider(config)
            self._embedder_config = config
        return self._embedder

    # ---------- 索引产出 ----------

    def build_chunks(self, markdown: str, *, document_id: int, space_id: int) -> list[Chunk]:
        """把文档正文切成切片。

        Args:
            markdown: 文档 Markdown 源码。
            document_id: 文档 id。
            space_id: 所属文档库 id。

        Returns:
            切片列表；正文为空时返回空列表。
        """
        if not markdown or not markdown.strip():
            return []
        chunker = self.chunker()
        try:
            return chunker.split(markdown, document_id=document_id, space_id=space_id)
        except Exception:  # noqa: BLE001 - 切片失败降级为空，不该中断索引
            logger.exception("切片失败 (document_id=%s)", document_id)
            return []

    def index_document(
        self,
        *,
        document_id: int,
        space_id: int,
        markdown: str,
    ) -> int:
        """为一篇文档建立索引（切片 + 向量 + 落库）。

        Args:
            document_id: 文档 id。
            space_id: 所属文档库 id。
            markdown: 文档 Markdown 源码。

        Returns:
            写入的切片数；落库失败时返回 0。
        """
        chunks = self.build_chunks(markdown, document_id=document_id, space_id=space_id)
        if not chunks:
            # 正文为空：清掉旧切片，避免残留过期内容
            self.delete_documents([document_id])
            return 0

        embeddings = self._embed_chunks(chunks)
        payload = {
            "document_id": document_id,
            "space_id": space_id,
            "source_hash": content_hash(markdown),
            "chunks": [
                {
                    "ordinal": chunk.ordinal,
                    "heading_path": chunk.heading_path,
                    "content": chunk.content,
                    "token_count": chunk.token_count,
                }
                for chunk in chunks
            ],
            "embeddings": embeddings,
        }
        try:
            response = self._client.post_json(INDEX_WRITE_PATH, json_body=payload)
        except Exception:  # noqa: BLE001 - 索引是派生数据，失败不该中断业务流程
            logger.exception("写入切片索引失败 (document_id=%s)", document_id)
            return 0
        count = int(response.get("chunk_count", 0)) if isinstance(response, dict) else 0
        logger.info("文档索引已写入 (document_id=%s, chunks=%s)", document_id, count)
        return count

    def _embed_chunks(self, chunks: list[Chunk]) -> list[dict[str, Any]]:
        """计算切片的向量。

        **向量失败不阻塞切片落库**：没有向量的切片仍能被 BM25 检索到，
        只是少了语义召回能力。「全有全无」的策略会让「向量服务临时挂了」
        直接导致「文档搜不到」。

        Args:
            chunks: 切片列表。

        Returns:
            向量载荷列表；无可用嵌入时返回空列表。
        """
        provider = self.embedder()
        if provider is None:
            return []
        texts = [chunk.content for chunk in chunks]
        try:
            vectors = provider.embed(texts)
        except Exception:  # noqa: BLE001 - 嵌入失败降级为纯关键词路
            logger.exception("计算嵌入失败，本次只写关键词索引")
            return []
        if len(vectors) != len(chunks):
            logger.warning("嵌入数量与切片数量不一致（%s vs %s）", len(vectors), len(chunks))
            return []
        return [
            {
                "ordinal": index,
                "provider": provider.name,
                "model": getattr(provider, "model_name", "") or "",
                "dim": len(vector),
                "vector": vector_to_base64(vector),
            }
            for index, vector in enumerate(vectors)
        ]

    def delete_documents(self, document_ids: list[int]) -> int:
        """删除若干文档的切片索引。

        Args:
            document_ids: 文档 id 列表。

        Returns:
            删除的切片数。
        """
        if not document_ids:
            return 0
        try:
            response = self._client.post_json(
                INDEX_DELETE_PATH, json_body={"document_ids": list(document_ids)}
            )
        except Exception:  # noqa: BLE001 - 索引是派生数据
            logger.exception("删除切片索引失败")
            return 0
        return int(response.get("chunk_count", 0)) if isinstance(response, dict) else 0

    # ---------- 向量索引 ----------

    def refresh_vector_index(self) -> int:
        """从 per_doc 拉取向量，重建内存索引。

        **为什么每次全量重建而不增量**：向量索引的规模是「切片数 × 维度」，
        万级切片是几十 MB，全量重建只要几百毫秒；而增量更新要处理
        「哪些 chunk 被删了」「哪些换了模型」等复杂状态。
        全量重建是**幂等**的，没有半截状态。

        **为什么要先应用内存上限**：拉取是**按 chunk_id 递增**的，
        因此「先拉进来的」是最旧的向量。若上限在拉取**之后**才生效，
        淘汰的就会是刚拉进来的那些 —— 恰好把最新的索引丢掉。
        所以上限必须在拉取**之前**就设好。

        Returns:
            索引中的向量数量。
        """
        # **先对齐上限，再拉取** —— 淘汰策略是「淘汰最旧的」，
        # 而拉取顺序是从旧到新的。上限晚一步生效就会淘汰掉最新的一批。
        self.apply_index_limits()

        self._vector_index.clear()
        self._chunk_meta.clear()

        cursor = 0
        while True:
            try:
                payload = self._client.get_json(
                    INDEX_EMBEDDINGS_PATH,
                    params={"after_chunk_id": cursor, "limit": EMBEDDING_PAGE_SIZE},
                )
            except Exception:  # noqa: BLE001 - 拉取失败保留空索引
                logger.exception("拉取向量失败")
                break
            if not isinstance(payload, dict):
                break
            records = payload.get("records") or []
            if not records:
                break
            for record in records:
                if not isinstance(record, dict):
                    continue
                chunk_id = int(record.get("chunk_id", 0))
                vector = vector_from_base64(str(record.get("vector", "")))
                if chunk_id and vector:
                    self._vector_index.add(chunk_id, vector)
            next_cursor = int(payload.get("next_after_chunk_id", 0) or 0)
            if not next_cursor:
                break
            cursor = next_cursor

        logger.info(
            "向量索引已刷新 (vectors=%s, bytes=%s, dropped=%s)",
            self._vector_index.size,
            self._vector_index.used_bytes,
            self._vector_index.dropped,
        )
        return self._vector_index.size

    def cache_chunk_meta(self, chunks: list[RetrievedChunk]) -> None:
        """缓存切片元信息（供向量路做可见性过滤）。

        **为什么需要缓存**：向量路只返回 ``chunk_id``，
        但要按文档库过滤可见性就必须知道每个切片属于哪个库。

        Args:
            chunks: 切片元信息列表。
        """
        for chunk in chunks:
            self._chunk_meta[chunk.chunk_id] = chunk

    # ---------- 检索 ----------

    def search(
        self,
        query: str,
        *,
        space_ids: list[int] | None = None,
        top_k: int | None = None,
    ) -> SearchResult:
        """混合检索。

        Args:
            query: 查询串。
            space_ids: 限定可见的文档库 id；``None`` 表示不限制。
            top_k: 返回条数；``None`` 时取配置里的 ``top_k``。

        Returns:
            检索结果。
        """
        config = self.retrieval_config()
        if not query or not query.strip():
            return SearchResult(degraded=False)

        # **每次检索都把内存上限对齐一次**：配置改了要免重启生效
        # （规则 A12）。这一步很便宜（一次整数比较）。
        self.apply_index_limits(config)

        if top_k is None:
            top_k = _as_int(config.get("top_k"), DEFAULT_TOP_K)
        limit = max(1, top_k)
        enable_vector = bool(config.get("enable_vector", True))
        rrf_k = _as_int(config.get("rrf_k"), DEFAULT_RRF_K)
        min_score = float(config.get("min_score", 0.0) or 0.0)
        candidate_count = max(limit * CANDIDATE_MULTIPLIER, limit)

        keyword_hits = self._keyword_search(query, space_ids, candidate_count)
        vector_hits: list[tuple[int, float]] = []
        if enable_vector:
            vector_hits = self._vector_search(query, space_ids, candidate_count)

        used_keyword = bool(keyword_hits)
        used_vector = bool(vector_hits)
        degraded = enable_vector and not used_vector

        if used_keyword and used_vector:
            fused = rrf_fuse(keyword_hits, vector_hits, k=rrf_k)
        elif used_keyword:
            fused = [(chunk_id, 0.0) for chunk_id, _ in keyword_hits]
        else:
            fused = [(chunk_id, 0.0) for chunk_id, _ in vector_hits]

        chunks = self._materialize(fused[:limit], keyword_hits, vector_hits)
        if min_score > 0.0:
            chunks = [chunk for chunk in chunks if chunk.fused_score >= min_score]
        return SearchResult(
            chunks=chunks,
            used_vector=used_vector,
            used_keyword=used_keyword,
            degraded=degraded,
        )

    def neighbors(
        self,
        document_id: int,
        ordinal: int,
        *,
        before: int = 1,
        after: int = 1,
    ) -> list[RetrievedChunk]:
        """读取某个切片的前后邻居。

        **为什么需要邻读**：切片是按长度或结构切开的，
        **一句话的关键信息常被切在边界上**。检索命中半句话时，
        模型既接不上上文也看不到下文 —— 只能靠猜，或者再检索一次。
        邻读是**确定性**的：切片有稳定的 ``ordinal``，前后邻居可精确取到。

        **可见性说明**：本方法走**内部通道**（只按服务密钥鉴权），
        因此**调用方必须先做可见性校验** ——
        ``read_chunk_neighbors`` 工具会用调用者 Cookie 解析出的可见库集合
        来过滤。服务内部不做权限判断（规则 A3：权限口径只有 per_doc 一套）。

        Args:
            document_id: 文档 id。
            ordinal: 锚点切片的文档内序号。
            before: 取前几片。
            after: 取后几片。

        Returns:
            邻接切片列表（按 ordinal 升序）；拉取失败时返回空列表。
        """
        if document_id <= 0 or ordinal < 0:
            return []
        try:
            payload = self._client.get_json(
                INDEX_NEIGHBORS_PATH,
                params={
                    "document_id": document_id,
                    "ordinal": ordinal,
                    "before": max(0, min(int(before), 5)),
                    "after": max(0, min(int(after), 5)),
                },
            )
        except Exception:  # noqa: BLE001 - 邻读失败不该中断问答
            logger.exception("读取切片邻居失败 (document_id=%s)", document_id)
            return []

        if not isinstance(payload, dict):
            return []
        items = payload.get("chunks") or []
        result: list[RetrievedChunk] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                chunk_id = int(item.get("chunk_id", 0))
                doc_id = int(item.get("document_id", 0))
                space_id = int(item.get("space_id", 0))
                ord_no = int(item.get("ordinal", 0))
            except (TypeError, ValueError):
                continue
            if not chunk_id or not doc_id:
                continue
            result.append(
                RetrievedChunk(
                    chunk_id=chunk_id,
                    document_id=doc_id,
                    space_id=space_id,
                    ordinal=ord_no,
                    heading_path=str(item.get("heading_path", "")),
                    content=str(item.get("content", "")),
                    token_count=int(item.get("token_count", 0) or 0),
                    source_hash="",
                )
            )
        result.sort(key=lambda item: item.ordinal)
        return result

    def _keyword_search(
        self, query: str, space_ids: list[int] | None, limit: int
    ) -> list[tuple[int, float]]:
        """关键词路（BM25）。

        **走 per_doc 的 FTS5**：分词口径在 per_doc 侧是权威的，
        agent 侧不重复实现分词 —— 两端口径不一致会静默漏召回。

        Args:
            query: 查询串。
            space_ids: 限定可见的文档库 id。
            limit: 返回条数。

        Returns:
            ``(切片 id, BM25 分数)`` 列表，按相关度排序。
        """
        try:
            payload = self._client.get_json(
                INDEX_SEARCH_PATH,
                params={"q": query, "limit": limit, **_space_params(space_ids)},
            )
        except Exception:  # noqa: BLE001 - 检索失败降级为纯向量路
            logger.exception("关键词检索失败")
            return []
        if not isinstance(payload, dict):
            return []
        hits = payload.get("chunks") or []
        result: list[tuple[int, float]] = []
        for item in hits:
            if not isinstance(item, dict):
                continue
            chunk_id = int(item.get("chunk_id", 0))
            if not chunk_id:
                continue
            result.append((chunk_id, float(item.get("bm25_score", 0.0))))

        # **关键词路的响应已经带了切片详情**（正文、标题路径、文档 id）。
        # 顺手把它们缓存起来 —— 否则后面组装结果时找不到元信息，
        # 命中会被全部丢弃（这正是 RK18 的成因）。
        self._cache_details(hits)
        return result

    def _cache_details(self, items: list[Any]) -> None:
        """把带详情的切片响应缓存进 ``_chunk_meta``。

        **为什么必须缓存**：``_materialize`` 只认 ``_chunk_meta`` 里的条目。
        向量路只给 ``chunk_id``，关键词路给全量详情；
        两条路的命中要能汇合到同一种形态，就需要一个共同的来源。

        Args:
            items: ``/chunks`` 响应里的切片条目。
        """
        for item in items:
            if not isinstance(item, dict):
                continue
            chunk_id = int(item.get("chunk_id", 0) or 0)
            if not chunk_id:
                continue
            self._chunk_meta[chunk_id] = RetrievedChunk(
                chunk_id=chunk_id,
                document_id=int(item.get("document_id", 0) or 0),
                space_id=int(item.get("space_id", 0) or 0),
                ordinal=int(item.get("ordinal", 0) or 0),
                heading_path=str(item.get("heading_path", "") or ""),
                content=str(item.get("content", "") or ""),
                token_count=int(item.get("token_count", 0) or 0),
                source_hash="",
                # 文档名 / 库标识 —— 引用列表要展示它们，
                # 权威值只在 per_doc 侧，因此由内部通道带回来。
                document_name=str(item.get("document_name", "") or ""),
                space_identify=str(item.get("space_identify", "") or ""),
                space_name=str(item.get("space_name", "") or ""),
            )

    def _fetch_details(self, chunk_ids: list[int]) -> None:
        """回查缺失的切片详情并缓存。

        **什么时候需要**：向量路的命中只有 ``chunk_id``，
        而缓存里可能还没有它的详情。这时要向 per_doc 回查一次。

        **为什么批量回查而不是逐个**：一次检索可能有几十个命中，
        逐个查就是几十次 HTTP 往返。

        **失败时静默跳过**：查不到详情的命中会在 ``_materialize`` 里被丢掉，
        那已经比「整个检索抛错」好 —— 检索失败不该让问答请求 500。

        Args:
            chunk_ids: 切片 id 列表。
        """
        missing = [cid for cid in chunk_ids if cid and cid not in self._chunk_meta]
        if not missing:
            return
        try:
            payload = self._client.get_json(
                INDEX_DETAILS_PATH,
                params={"chunk_ids": ",".join(str(cid) for cid in missing[:MAX_DETAIL_FETCH])},
            )
        except Exception:  # noqa: BLE001 - 回查失败不该中断检索
            logger.warning("回查切片详情失败（%s 个）", len(missing))
            return
        if not isinstance(payload, dict):
            return
        items = payload.get("chunks") or []
        self._cache_details(items)

    def _vector_search(
        self, query: str, space_ids: list[int] | None, limit: int
    ) -> list[tuple[int, float]]:
        """向量路（语义召回）。

        Args:
            query: 查询串。
            space_ids: 限定可见的文档库 id。
            limit: 返回条数。

        Returns:
            ``(切片 id, 相似度)`` 列表，按相似度降序。
        """
        provider = self.embedder()
        if provider is None or self._vector_index.size == 0:
            return []
        try:
            vectors = provider.embed([query])
        except Exception:  # noqa: BLE001 - 嵌入失败降级为纯关键词路
            logger.exception("查询嵌入计算失败")
            return []
        if not vectors:
            return []
        results = self._vector_index.search(vectors[0], top_k=limit)
        if space_ids is None:
            return results
        allowed = set(space_ids)
        return [item for item in results if self._space_of(item[0]) in allowed]

    def _space_of(self, chunk_id: int) -> int:
        """取切片所属的文档库 id。

        Args:
            chunk_id: 切片 id。

        Returns:
            文档库 id；未知时返回 -1。
        """
        meta = self._chunk_meta.get(chunk_id)
        return meta.space_id if meta is not None else -1

    def _materialize(
        self,
        fused: list[tuple[int, float]],
        keyword_hits: list[tuple[int, float]],
        vector_hits: list[tuple[int, float]],
    ) -> list[RetrievedChunk]:
        """把融合结果组装成完整的切片对象。

        **为什么要先回查详情**：向量路只给 ``chunk_id``，
        没有详情就组装不出「带正文的切片」。
        缺详情就丢弃命中，会让**语义召回整条路白跑**——
        这正是 RK18 的成因：详情只靠进程内缓存，
        而那个缓存在生产路径上从不被填充，命中被全部丢弃，
        **检索永远返回空结果**。

        Args:
            fused: 融合后的 ``(切片 id, 融合分)`` 列表。
            keyword_hits: 关键词路结果。
            vector_hits: 向量路结果。

        Returns:
            切片对象列表。
        """
        bm25_map = dict(keyword_hits)
        vector_map = dict(vector_hits)

        # 补齐缺失的详情（向量路的命中大多需要回查）
        self._fetch_details([chunk_id for chunk_id, _ in fused])

        chunks: list[RetrievedChunk] = []
        for chunk_id, fused_score in fused:
            meta = self._chunk_meta.get(chunk_id)
            if meta is None:
                continue
            chunks.append(
                RetrievedChunk(
                    chunk_id=meta.chunk_id,
                    document_id=meta.document_id,
                    space_id=meta.space_id,
                    ordinal=meta.ordinal,
                    heading_path=meta.heading_path,
                    content=meta.content,
                    token_count=meta.token_count,
                    source_hash=meta.source_hash,
                    document_name=meta.document_name,
                    space_identify=meta.space_identify,
                    space_name=meta.space_name,
                    bm25_score=bm25_map.get(chunk_id, 0.0),
                    vector_score=vector_map.get(chunk_id, 0.0),
                    fused_score=fused_score,
                    stale=meta.stale,
                )
            )
        return chunks

    # ---------- 自愈 ----------

    def stale_documents(self) -> list[int]:
        """找出索引已过期的文档 id。

        **这是索引自愈的触发器**：正文变了但切片还没重建。

        **判定在 per_doc 侧完成**：比对需要的两个值（正文哈希、索引哈希）
        都在 per_doc 的数据库里。放 agent 侧算就得为每篇文档发一次 HTTP ——
        一千篇文档一千次往返。

        **拉取失败时抛错而不是返回空列表**：调用方（同步任务）需要区分
        「没有过期文档」与「不知道有没有过期」。返回空列表会让同步任务
        认为一切正常，把本该重建的文档永远跳过 —— 索引就此烂掉。

        Returns:
            过期文档的 id 列表。

        Raises:
            UpstreamError: per_doc 不可达或返回异常。
        """
        payload = self._client.get_json(INDEX_STALE_PATH)
        if not isinstance(payload, dict):
            return []
        raw = payload.get("document_ids") or []
        result: list[int] = []
        for item in raw:
            try:
                result.append(int(item))
            except (TypeError, ValueError):
                continue
        return result

    def _current_hash(self, document_id: int) -> str:
        """取文档当前正文的哈希。

        Args:
            document_id: 文档 id。

        Returns:
            哈希；取不到时返回空串（视为「无法判定」，不标记过期）。
        """
        try:
            payload = self._client.get_json(INDEX_DOCUMENT_PATH.format(document_id=document_id))
        except Exception:  # noqa: BLE001
            return ""
        if not isinstance(payload, dict):
            return ""
        return str(payload.get("source_hash", ""))

    def reindex_document(self, document_id: int) -> int:
        """重建一篇文档的索引（自愈用）。

        **失败时抛错而不是静默返回 0**：调用方（同步任务）需要区分
        「重建了但正文为空（0 篇切片）」与「读取失败」。
        静默返回 0 会让同步任务把失败当成成功计入统计，
        下轮就不再重试 —— 索引永远修不好。

        Args:
            document_id: 文档 id。

        Returns:
            写入的切片数；正文为空时为 0。

        Raises:
            UpstreamError: 读取文档正文失败。
        """
        payload = self._client.get_json(
            INDEX_DOCUMENT_PATH.format(document_id=document_id)
        )
        if not isinstance(payload, dict):
            return 0
        return self.index_document(
            document_id=int(payload.get("document_id", document_id)),
            space_id=int(payload.get("space_id", 0)),
            markdown=str(payload.get("markdown", "")),
        )


def _as_int(value: object, default: int) -> int:
    """把配置值转成整数，非法时用默认值。

    Args:
        value: 配置值。
        default: 默认值。

    Returns:
        整数结果。
    """
    try:
        if isinstance(value, (int, float, str)):
            return int(value)
    except (TypeError, ValueError):
        pass
    return default


def _space_params(space_ids: list[int] | None) -> dict[str, Any]:
    """把文档库 id 列表转成查询参数。

    Args:
        space_ids: 文档库 id 列表。

    Returns:
        查询参数字典；无限制时为空。
    """
    if space_ids is None:
        return {}
    return {"space_ids": ",".join(str(item) for item in space_ids)}


__all__ = [
    "EMBEDDING_PAGE_SIZE",
    "INDEX_DELETE_PATH",
    "INDEX_DETAILS_PATH",
    "INDEX_DOCUMENT_PATH",
    "INDEX_EMBEDDINGS_PATH",
    "INDEX_NEIGHBORS_PATH",
    "INDEX_SEARCH_PATH",
    "INDEX_STALE_PATH",
    "INDEX_STATES_PATH",
    "INDEX_WRITE_PATH",
    "IndexStats",
    "RetrievalService",
    "content_hash",
    "vector_from_base64",
    "vector_to_base64",
]
