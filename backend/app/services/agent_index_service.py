"""智能体检索层的数据服务：切片的存取、关键词检索与向量拉取。

**职责边界**（规则 A2 / A3）：

- 本模块只做**存取与排序**，**不计算**切片、不计算嵌入 ——
  那些需要模型依赖，必须在 agent 服务侧完成；
- agent 服务**不直连**本库，一律经内部通道 HTTP 调用本模块。

**派生数据可自愈**（规则 B7）：``md_agent_chunks`` / ``md_agent_embeddings``
都能从 ``md_documents.markdown`` 重新算出来。因此本模块的所有写操作都是
「整篇文档替换」而非「增量打补丁」—— 替换是幂等的，重建不会留下脏数据。

**新鲜度用内容哈希判定**：``source_hash`` 存的是**文档正文**的 sha256，
不是切片的。改动一处正文会让整篇文档的所有切片同时过期 —— 这正是我们要的
（切片边界也可能因为正文变化而移动）。用哈希而不是时间戳，是因为时间戳受
事务提交顺序影响，边界情况会误判；哈希精确，且「改了又改回原样」时索引依然有效。
"""

from __future__ import annotations

import base64
import hashlib
import logging
import struct
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.db import chunk_fts
from app.models.agent_chunk import AgentChunk, AgentEmbedding
from app.models.document import Document
from app.models.space import Space
from app.utils.tokenizer import (
    build_index_text,
    build_match_query,
    query_tokens,
)

logger = logging.getLogger(__name__)

# 向量传输的字节数上限（单个向量）：防止异常大的 payload 打爆内存。
# bge-small 是 512 维 × 4 字节 = 2KB；留出 16 倍余量仍只有 32KB。
MAX_VECTOR_BYTES = 64 * 1024

# 单次拉取向量的分页大小
EMBEDDING_PAGE_SIZE = 500

# 计票检索的最低覆盖率：至少命中一半的查询词。
#
# **为什么是 0.5 而不是 0.2**：覆盖率太低等于「命中任意一个词就行」，
# 召回过宽会让弱相关文档挤掉真正相关的那条。0.5 是「多数词命中」，
# 既能救回自然语言问句，又不会把噪声放进来。
COVERAGE_MIN_RATIO = 0.5

# 计票兜底生效的**最少 token 数**。
#
# **为什么短查询不走兜底**：2~3 个词的查询是**精确关键词查找**
# （「旧内容」「登录 订单」），AND 零命中就说明**确实没有**这份内容 ——
# 走兜底会让「旧内容」命中只含「内容」的文档，
# **索引陈旧时旧内容会被误召回**。
#
# 自然语言问句才会切出 4 个以上的词（且含「分别」「是什么」这类
# 文档里根本没有的词），这类才值得放宽。
COVERAGE_MIN_TOKENS = 4


def content_hash(markdown: str | None) -> str:
    """计算正文的 sha256（用于索引新鲜度判定）。

    Args:
        markdown: 文档正文。

    Returns:
        64 位十六进制哈希串；正文为空时返回空串（表示「没有内容，无需索引」）。
    """
    if not markdown:
        return ""
    return hashlib.sha256(markdown.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ChunkHit:
    """一条切片级检索命中。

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
        stale: 索引是否已过期（正文哈希对不上）。
        document_name: 文档名 —— 引用溯源要呈现「文档名 + 章节路径」。
        space_identify: 文档库短标识 —— 前端拼跳转链接要用。
        space_name: 文档库名。
    """

    chunk_id: int
    document_id: int
    space_id: int
    ordinal: int
    heading_path: str
    content: str
    token_count: int
    source_hash: str
    bm25_score: float = 0.0
    stale: bool = False
    document_name: str = ""
    space_identify: str = ""
    space_name: str = ""


def ensure_chunk_index(db: Session) -> bool:
    """确保切片索引表存在。

    与 ``search_service.ensure_index`` 同构：FTS5 不可用时**不抛错**，
    而是返回 ``False`` —— 检索降级到纯向量路，而不是让整个功能中断。

    Args:
        db: 数据库会话。

    Returns:
        当前数据库是否可用切片级 FTS5 索引。
    """
    connection = db.connection()
    if not chunk_fts.is_sqlite(connection) or not chunk_fts.fts5_available(connection):
        logger.info("当前数据库不支持 FTS5，切片检索将退回纯向量路")
        return False
    try:
        chunk_fts.create_chunk_fts_table(connection)
    except RuntimeError:
        return False
    return True


def replace_document_chunks(
    db: Session,
    *,
    document_id: int,
    space_id: int,
    chunks: list[dict[str, Any]],
    embeddings: list[dict[str, Any]],
    source_hash: str,
) -> int:
    """整篇文档的切片与向量替换写入。

    **为什么是「替换」而不是「增量」**：切片序号、标题面包屑、切片边界
    都可能因为正文变化而整体移动，增量更新无法可靠地识别「哪些切片需要删」，
    一定会残留脏数据。替换是幂等的，重建多少次结果都一样。

    Args:
        db: 数据库会话。
        document_id: 文档 id。
        space_id: 所属文档库 id。
        chunks: 切片列表（``ordinal`` / ``heading_path`` / ``content`` / ``token_count``）。
        embeddings: 向量列表（``ordinal`` 对应切片序号）。
        source_hash: 正文哈希。

    Returns:
        写入的切片数。

    Raises:
        ValueError: 切片或向量数据非法（序号重复、维度不匹配等）。
    """
    connection = db.connection()
    ensure_chunk_index(db)

    old_ids = list(
        db.scalars(
            select(AgentChunk.chunk_id).where(AgentChunk.document_id == document_id)
        ).all()
    )
    if old_ids:
        db.execute(delete(AgentEmbedding).where(AgentEmbedding.chunk_id.in_(old_ids)))
        db.execute(delete(AgentChunk).where(AgentChunk.document_id == document_id))
        chunk_fts.delete_chunks(connection, old_ids)

    written: list[int] = []
    for item in chunks:
        ordinal = int(item.get("ordinal", -1))
        if ordinal < 0:
            raise ValueError(f"切片序号非法：{ordinal}")
        chunk = AgentChunk(
            document_id=document_id,
            space_id=space_id,
            ordinal=ordinal,
            heading_path=str(item.get("heading_path", ""))[:500],
            content=str(item.get("content", "")),
            token_count=int(item.get("token_count", 0)),
            source_hash=source_hash,
        )
        db.add(chunk)
        db.flush()
        written.append(chunk.chunk_id)
        chunk_fts.upsert_chunk(
            connection,
            chunk_id=chunk.chunk_id,
            space_id=space_id,
            content=build_index_text(chunk.content),
        )

    _write_embeddings(db, written, embeddings)

    logger.info("文档切片已更新 (document_id=%s, chunks=%s)", document_id, len(written))
    return len(written)


def _write_embeddings(
    db: Session,
    chunk_ids: list[int],
    embeddings: list[dict[str, Any]],
) -> None:
    """写入向量。

    Args:
        db: 数据库会话。
        chunk_ids: 刚写入的切片 id（按序号顺序）。
        embeddings: 向量列表（``ordinal`` 对应切片序号）。

    Raises:
        ValueError: 向量数据非法（序号越界、维度不符、字节数超限）。
    """
    for item in embeddings:
        ordinal = int(item.get("ordinal", -1))
        if ordinal < 0 or ordinal >= len(chunk_ids):
            raise ValueError(f"向量的切片序号越界：{ordinal}")
        raw = item.get("vector")
        if isinstance(raw, str):
            raw = base64.b64decode(raw)
        if not isinstance(raw, (bytes, bytearray)):
            raise ValueError("向量必须是字节串或 base64 文本")
        raw_bytes = bytes(raw)
        if len(raw_bytes) > MAX_VECTOR_BYTES:
            raise ValueError("向量字节数超过上限")
        dim = int(item.get("dim", 0))
        if dim <= 0 or dim * 4 != len(raw_bytes):
            raise ValueError("向量维度与字节数不匹配")
        db.add(
            AgentEmbedding(
                chunk_id=chunk_ids[ordinal],
                provider=str(item.get("provider", "local")),
                model=str(item.get("model", "")),
                dim=dim,
                vector=raw_bytes,
            )
        )


def remove_document_chunks(db: Session, document_ids: list[int]) -> int:
    """删除若干篇文档的全部切片与向量。

    Args:
        db: 数据库会话。
        document_ids: 文档 id 列表。

    Returns:
        删除的切片数。
    """
    if not document_ids:
        return 0
    connection = db.connection()
    chunk_ids = list(
        db.scalars(
            select(AgentChunk.chunk_id).where(AgentChunk.document_id.in_(document_ids))
        ).all()
    )
    if chunk_ids:
        db.execute(delete(AgentEmbedding).where(AgentEmbedding.chunk_id.in_(chunk_ids)))
        db.execute(delete(AgentChunk).where(AgentChunk.document_id.in_(document_ids)))
        chunk_fts.delete_chunks(connection, chunk_ids)
    return len(chunk_ids)


def remove_space_chunks(db: Session, space_id: int) -> int:
    """删除某个文档库下的全部切片与向量。

    Args:
        db: 数据库会话。
        space_id: 文档库 id。

    Returns:
        删除的切片数。
    """
    connection = db.connection()
    chunk_ids = list(
        db.scalars(select(AgentChunk.chunk_id).where(AgentChunk.space_id == space_id)).all()
    )
    if chunk_ids:
        db.execute(delete(AgentEmbedding).where(AgentEmbedding.chunk_id.in_(chunk_ids)))
        db.execute(delete(AgentChunk).where(AgentChunk.space_id == space_id))
        chunk_fts.delete_space_chunks(connection, space_id)
    return len(chunk_ids)


def fetch_chunk_details(db: Session, chunk_ids: list[int]) -> list[dict[str, Any]]:
    """按 id 批量取切片详情，并补上文档名与文档库标识。

    **为什么要 join 文档表**：引用溯源要呈现「文档名 + 章节路径」，
    前端还要拼跳转链接 —— 都需要文档名与库的短标识，
    而切片表里只有 ``document_id`` 与 ``space_id``。

    **为什么用一次 join 而不是逐个查**：切片命中可能有几十条，
    逐个查就是几十次 SQL。这里一次 join 拿全。

    Args:
        db: 数据库会话。
        chunk_ids: 切片 id 列表。

    Returns:
        详情字典列表（按传入顺序）；id 不存在时该条被跳过。
    """
    if not chunk_ids:
        return []
    unique_ids: list[int] = []
    seen: set[int] = set()
    for chunk_id in chunk_ids:
        if chunk_id in seen:
            continue
        seen.add(chunk_id)
        unique_ids.append(chunk_id)

    rows = db.execute(
        select(AgentChunk, Document.document_name, Space.identify, Space.space_name)
        .join(Document, Document.document_id == AgentChunk.document_id)
        .join(Space, Space.space_id == AgentChunk.space_id)
        .where(AgentChunk.chunk_id.in_(unique_ids))
    ).all()

    order = {chunk_id: index for index, chunk_id in enumerate(unique_ids)}
    rows = sorted(rows, key=lambda row: order.get(row[0].chunk_id, 0))
    return [
        {
            "chunk_id": chunk.chunk_id,
            "document_id": chunk.document_id,
            "space_id": chunk.space_id,
            "ordinal": chunk.ordinal,
            "heading_path": chunk.heading_path,
            "content": chunk.content,
            "token_count": chunk.token_count,
            "document_name": document_name,
            "space_identify": space_identify,
            "space_name": space_name,
        }
        for chunk, document_name, space_identify, space_name in rows
    ]


def fetch_chunks_by_ids(db: Session, chunk_ids: list[int]) -> list[ChunkHit]:
    """按 id 批量取切片详情（含正文）。

    **为什么需要它**：agent 侧的检索有两条路 —— 关键词路（BM25）与向量路。
    关键词路的响应里**已经带了**切片详情；但向量路只返回 ``chunk_id``，
    要把命中组装成「带正文的切片」就必须回查一次。
    没有这个接口，agent 侧只能依赖进程内的元信息缓存 ——
    而那个缓存在**生产路径上从不被填充**，导致命中被全部丢弃
    （详见 agent 侧 ``RetrievalService._materialize`` 的说明）。

    Args:
        db: 数据库会话。
        chunk_ids: 切片 id 列表。

    Returns:
        切片详情列表（按传入顺序）；id 不存在时该条被跳过。
    """
    if not chunk_ids:
        return []
    # 去重但保持顺序：重复 id 只会浪费一次查询
    unique_ids: list[int] = []
    seen: set[int] = set()
    for chunk_id in chunk_ids:
        if chunk_id in seen:
            continue
        seen.add(chunk_id)
        unique_ids.append(chunk_id)

    rows = list(
        db.scalars(select(AgentChunk).where(AgentChunk.chunk_id.in_(unique_ids))).all()
    )
    order = {chunk_id: index for index, chunk_id in enumerate(unique_ids)}
    rows.sort(key=lambda item: order.get(item.chunk_id, 0))
    return [
        ChunkHit(
            chunk_id=item.chunk_id,
            document_id=item.document_id,
            space_id=item.space_id,
            ordinal=item.ordinal,
            heading_path=item.heading_path,
            content=item.content,
            token_count=item.token_count,
            source_hash=item.source_hash,
        )
        for item in rows
    ]


def fetch_chunk_neighbors(
    db: Session,
    document_id: int,
    ordinal: int,
    *,
    before: int = 1,
    after: int = 1,
) -> list[ChunkHit]:
    """读取一篇文档里某个切片的前后邻居。

    **为什么需要「邻读」**：切片是按长度或结构切开的，
    **一句话的关键信息（参数取值、注意事项、结论）常被切在边界上**。
    检索命中的是半句话时，模型既接不上上文也看不到下文 ——
    只能靠猜，或者再去调一次检索。而邻读是**确定性**的：
    切片有稳定的 ``ordinal``，前后邻居可以精确取到。

    **为什么按 ``ordinal`` 而不是按 ``chunk_id``**：``chunk_id`` 是自增主键，
    重建索引后会变（整篇替换语义）。``ordinal`` 是文档内的**逻辑位置**，
    重建后不变 —— 用它做邻接关系才稳定。

    **越界自动截断**：文档首尾的切片没有前驱或后继，
    这里是「取到几片算几片」，而不是报错。

    Args:
        db: 数据库会话。
        document_id: 文档 id。
        ordinal: 锚点切片的文档内序号。
        before: 取前几片。
        after: 取后几片。

    Returns:
        邻接切片列表（**按 ordinal 升序**，含锚点自身）；无命中时返回空列表。
    """
    if document_id <= 0:
        return []
    before = max(0, min(int(before), 5))
    after = max(0, min(int(after), 5))
    if before == 0 and after == 0:
        return []

    low = max(0, int(ordinal) - before)
    high = int(ordinal) + after

    rows = db.execute(
        select(AgentChunk, Document.document_name, Space.identify, Space.space_name)
        .join(Document, Document.document_id == AgentChunk.document_id)
        .join(Space, Space.space_id == AgentChunk.space_id)
        .where(
            AgentChunk.document_id == document_id,
            AgentChunk.ordinal >= low,
            AgentChunk.ordinal <= high,
        )
        .order_by(AgentChunk.ordinal.asc())
    ).all()
    return [
        ChunkHit(
            chunk_id=item.chunk_id,
            document_id=item.document_id,
            space_id=item.space_id,
            ordinal=item.ordinal,
            heading_path=item.heading_path,
            content=item.content,
            token_count=item.token_count,
            source_hash=item.source_hash,
            document_name=document_name,
            space_identify=space_identify,
            space_name=space_name,
        )
        for item, document_name, space_identify, space_name in rows
    ]


def search_chunks(
    db: Session,
    query: str,
    space_ids: list[int] | None = None,
    limit: int = 20,
) -> list[ChunkHit]:
    """切片级关键词检索（BM25）。

    **两级策略**：

    1. **精确 AND**（首选）：要求命中同时包含所有查询词，精度最高。
    2. **逐词计票**（AND 零命中时的兜底）：按「命中了几个词」计票，
       只保留票数达标的切片。

    **为什么第 2 级必要**：自然语言问句会切出「分别」「什么」这类
    **问句专用词**，文档里根本没有，AND 必然零命中。

    **为什么不用 OR 兜底**：OR 会让「只含任意一个词」的弱相关文档
    也排在前面 —— 实测「旧内容」会命中只含「内容」的文档，
    索引陈旧时旧内容被误召回。召回过宽比漏召回更危险。

    Args:
        db: 数据库会话。
        query: 原始查询串。
        space_ids: 限定可见的文档库 id；``None`` 表示不限制。
        limit: 返回条数上限。

    Returns:
        命中列表，按相关度排序（分数越小越相关）；无命中时返回空列表。
    """
    match_query = build_match_query(query)
    if match_query is None:
        return []

    connection = db.connection()
    if not chunk_fts.is_sqlite(connection) or not chunk_fts.fts5_available(connection):
        return []

    try:
        chunk_fts.create_chunk_fts_table(connection)
        rows = chunk_fts.match_chunks(connection, match_query, space_ids, limit=limit)
        if not rows:
            # AND 零命中 → 逐词计票兜底
            # **只在长查询时启用**：短查询（2~3 个词）是精确关键词查找，
            # AND 零命中就说明确实没有 —— 放宽会让「旧内容」误召回
            # 只含「内容」的文档。
            tokens = query_tokens(query)
            if len(tokens) >= COVERAGE_MIN_TOKENS:
                coverage_rows = chunk_fts.match_chunks_by_coverage(
                    connection,
                    tokens,
                    space_ids,
                    limit=limit,
                    min_coverage=COVERAGE_MIN_RATIO,
                )
            else:
                coverage_rows = []
            if coverage_rows:
                # 计票结果按票数排序，BM25 分数保留在命中对象里
                hits = _load_hits(db, [chunk_id for chunk_id, _ in coverage_rows])
                score_map = {
                    chunk_id: -count for chunk_id, count in coverage_rows
                }
                result = [
                    ChunkHit(
                        **{**hit.__dict__, "bm25_score": score_map.get(hit.chunk_id, 0.0)}
                    )
                    for hit in hits
                ]
                result.sort(key=lambda item: item.bm25_score)
                return result
    except Exception:  # noqa: BLE001 - 索引是派生数据，失败不该中断检索
        logger.exception("切片关键词检索失败")
        return []

    if not rows:
        return []
    hits = _load_hits(db, [chunk_id for chunk_id, _ in rows])
    score_map = {chunk_id: score for chunk_id, score in rows}
    result = [
        ChunkHit(**{**hit.__dict__, "bm25_score": score_map.get(hit.chunk_id, 0.0)})
        for hit in hits
    ]
    result.sort(key=lambda item: item.bm25_score)
    return result


def _load_hits(db: Session, chunk_ids: list[int]) -> list[ChunkHit]:
    """按 id 批量取切片并组装命中对象。

    **为什么要 join 文档表**：引用溯源要呈现「文档名 + 章节路径」，
    前端还要拼跳转链接 —— 都需要文档名与库的短标识，
    而切片表里只有 ``document_id`` 与 ``space_id``。
    一次 join 拿全，避免逐个查。

    Args:
        db: 数据库会话。
        chunk_ids: 切片 id 列表。

    Returns:
        命中对象列表。
    """
    if not chunk_ids:
        return []
    rows = db.execute(
        select(AgentChunk, Document.document_name, Space.identify, Space.space_name)
        .join(Document, Document.document_id == AgentChunk.document_id)
        .join(Space, Space.space_id == AgentChunk.space_id)
        .where(AgentChunk.chunk_id.in_(chunk_ids))
    ).all()
    order = {chunk_id: index for index, chunk_id in enumerate(chunk_ids)}
    rows = sorted(rows, key=lambda row: order.get(row[0].chunk_id, 0))
    return [
        ChunkHit(
            chunk_id=item.chunk_id,
            document_id=item.document_id,
            space_id=item.space_id,
            ordinal=item.ordinal,
            heading_path=item.heading_path,
            content=item.content,
            token_count=item.token_count,
            source_hash=item.source_hash,
            document_name=document_name,
            space_identify=space_identify,
            space_name=space_name,
        )
        for item, document_name, space_identify, space_name in rows
    ]


def fetch_embeddings(
    db: Session,
    space_ids: list[int] | None = None,
    after_chunk_id: int = 0,
    limit: int = EMBEDDING_PAGE_SIZE,
) -> list[dict[str, Any]]:
    """拉取向量（供 agent 侧构建内存索引）。

    **为什么用分页**：向量总量随文档量增长，一次性拉完会让响应体膨胀。
    agent 侧按 ``chunk_id`` 递增分页拉取，构造内存矩阵。

    Args:
        db: 数据库会话。
        space_ids: 限定文档库 id；``None`` 表示不限制。
        after_chunk_id: 只返回 id 大于该值的向量（游标）。
        limit: 单次返回条数上限。

    Returns:
        向量记录列表（``chunk_id`` / ``space_id`` / ``provider`` / ``model`` /
        ``dim`` / ``vector``，其中 ``vector`` 是 base64 文本）。
    """
    stmt = (
        select(AgentEmbedding, AgentChunk.space_id)
        .join(AgentChunk, AgentChunk.chunk_id == AgentEmbedding.chunk_id)
        .where(AgentEmbedding.chunk_id > after_chunk_id)
    )
    if space_ids is not None:
        if not space_ids:
            return []
        stmt = stmt.where(AgentChunk.space_id.in_(space_ids))
    stmt = stmt.order_by(AgentEmbedding.chunk_id.asc()).limit(limit)

    result: list[dict[str, Any]] = []
    for embedding, space_id in db.execute(stmt).all():
        result.append(
            {
                "chunk_id": embedding.chunk_id,
                "space_id": space_id,
                "provider": embedding.provider,
                "model": embedding.model,
                "dim": embedding.dim,
                "vector": base64.b64encode(embedding.vector).decode("ascii"),
            }
        )
    return result


def fetch_chunk_states(
    db: Session,
    document_ids: list[int] | None = None,
) -> dict[int, str]:
    """拉取「文档 id → 索引哈希」映射，用于新鲜度判定。

    Args:
        db: 数据库会话。
        document_ids: 限定文档 id；``None`` 表示全部。

    Returns:
        文档 id 到 ``source_hash`` 的映射（没有切片的文档不在其中）。
    """
    stmt = select(AgentChunk.document_id, AgentChunk.source_hash)
    if document_ids is not None:
        if not document_ids:
            return {}
        stmt = stmt.where(AgentChunk.document_id.in_(document_ids))
    stmt = stmt.distinct()
    return {int(doc_id): str(source_hash) for doc_id, source_hash in db.execute(stmt).all()}


def find_stale_documents(db: Session) -> list[int]:
    """找出索引已过期的文档。

    **为什么在 per_doc 侧算而不是 agent 侧**：比对需要的两个值
    （正文哈希、索引哈希）**都在 per_doc 的数据库里**。
    若放到 agent 侧算，agent 得为**每一篇**文档发一次 HTTP 请求 ——
    一千篇文档就是一千次往返。这是典型的「数据在隔壁房间却要来回搬」。

    在 per_doc 侧一次 SQL 就能比完，agent 只拿结果。

    **口径一致**：这里的哈希计算必须与 agent 侧写入索引时用的完全相同
    （都是 ``sha256(markdown.encode("utf-8"))``），否则会永远判定为过期。

    Args:
        db: 数据库会话。

    Returns:
        索引已过期的文档 id 列表（按 id 升序）。
    """
    from app.models.document import Document

    indexed = fetch_chunk_states(db)
    if not indexed:
        return []

    stmt = select(Document.document_id, Document.markdown).where(
        Document.document_id.in_(list(indexed))
    )
    stale: list[int] = []
    for document_id, markdown in db.execute(stmt).all():
        current = content_hash(markdown or "")
        if current != indexed.get(int(document_id)):
            stale.append(int(document_id))
    return sorted(stale)


def count_chunks(db: Session) -> int:
    """统计切片总数。

    Args:
        db: 数据库会话。

    Returns:
        切片数量。
    """
    return int(db.scalar(select(func.count()).select_from(AgentChunk)) or 0)


def list_indexed_documents(db: Session) -> list[int]:
    """列出已建立切片的文档 id。

    Args:
        db: 数据库会话。

    Returns:
        文档 id 列表。
    """
    stmt = select(AgentChunk.document_id).distinct()
    return [int(item) for item in db.scalars(stmt).all()]


def document_hashes(db: Session, document_ids: list[int] | None = None) -> dict[int, str]:
    """计算文档当前正文的哈希（与索引里的 ``source_hash`` 比对）。

    Args:
        db: 数据库会话。
        document_ids: 限定文档 id；``None`` 表示全部。

    Returns:
        文档 id 到当前正文哈希的映射。
    """
    stmt = select(Document.document_id, Document.markdown)
    if document_ids is not None:
        if not document_ids:
            return {}
        stmt = stmt.where(Document.document_id.in_(document_ids))
    return {
        int(doc_id): content_hash(markdown) for doc_id, markdown in db.execute(stmt).all()
    }


def stale_documents(db: Session) -> list[int]:
    """找出索引已过期的文档 id。

    **这是索引自愈的触发器**：文档正文变了但切片还没重建。

    Args:
        db: 数据库会话。

    Returns:
        过期文档的 id 列表。
    """
    indexed = fetch_chunk_states(db)
    if not indexed:
        return []
    current = document_hashes(db, list(indexed.keys()))
    return [
        doc_id
        for doc_id, source_hash in indexed.items()
        if current.get(doc_id, "") != source_hash
    ]


def clear_all_chunks(db: Session) -> int:
    """清空全部切片与向量（全量重建前调用）。

    Args:
        db: 数据库会话。

    Returns:
        清空的切片数。
    """
    connection = db.connection()
    count = count_chunks(db)
    db.execute(delete(AgentEmbedding))
    db.execute(delete(AgentChunk))
    if chunk_fts.is_sqlite(connection) and chunk_fts.fts5_available(connection):
        chunk_fts.create_chunk_fts_table(connection)
        connection.execute(text(f"DELETE FROM {chunk_fts.chunk_fts_table_name()}"))  # noqa: S608
    return count


def decode_vector(raw: bytes | bytearray) -> list[float]:
    """把 float32 小端字节串解码成浮点列表。

    Args:
        raw: 字节串。

    Returns:
        浮点列表。
    """
    count = len(raw) // 4
    return list(struct.unpack(f"<{count}f", bytes(raw[: count * 4])))


__all__ = [
    "ChunkHit",
    "EMBEDDING_PAGE_SIZE",
    "MAX_VECTOR_BYTES",
    "clear_all_chunks",
    "content_hash",
    "count_chunks",
    "decode_vector",
    "document_hashes",
    "ensure_chunk_index",
    "fetch_chunk_states",
    "fetch_embeddings",
    "list_indexed_documents",
    "remove_document_chunks",
    "remove_space_chunks",
    "replace_document_chunks",
    "search_chunks",
    "stale_documents",
]
