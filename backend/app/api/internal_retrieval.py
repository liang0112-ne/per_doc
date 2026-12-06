"""检索层的内部通道接口（agent 服务 ↔ per_doc）。

**接口清单**：

- ``POST /internal/agent/index/document`` —— 写入某篇文档的切片与向量
- ``POST /internal/agent/index/delete`` —— 删除若干文档的切片与向量
- ``GET /internal/agent/index/embeddings`` —— 分页拉取向量
- ``GET /internal/agent/index/states`` —— 拉取「文档 → 索引哈希」映射
- ``GET /internal/agent/index/chunks`` —— 切片级关键词检索（BM25）
- ``GET /internal/agent/index/chunks/neighbors`` —— 读取某个切片的前后邻居
- ``GET /internal/agent/index/document/{document_id}`` —— 读文档正文与哈希

**鉴权**：共享密钥（``X-Agent-Token``），与 ``internal_agent`` 同一套依赖。

**为什么单独一个 router 而不是塞进 ``internal_agent``**：
``internal_agent`` 是「agent 回写业务数据」的通道（用量、文档写入）；
本模块是「agent 回写派生索引」的通道。两者的**失败语义不同**：

- 业务数据回写失败 → 用户的操作失败了，必须报错
- 派生索引回写失败 → 用户的内容还在，只是检索暂时不准，
  索引能自愈，**不该把用户保存文档的操作搞挂**

混在一个 router 里，很容易让某个后来者以为「内部通道失败就该抛错」，
从而把索引故障传导成用户可见的保存失败。

**写入方向是单向的**：agent 算完切片与向量后**推**给 per_doc，
per_doc 不主动去 agent 那边取 —— 因为计算需要模型依赖，只在 agent 侧有。

**关键词检索为什么也走这里**：分词口径（jieba 搜索引擎模式）在 per_doc 侧
是权威的，agent 侧不重复实现 —— 两端口径不一致会让检索**静默漏召回**，
这是最难排查的故障形态。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.agent_auth import verify_agent_token
from app.core.deps import get_db
from app.core.exceptions import NotFoundError
from app.schemas.agent_retrieval import (
    AgentChunkDetailItem,
    AgentChunkDetailOut,
    AgentChunkHitOut,
    AgentChunkNeighborsOut,
    AgentChunkSearchOut,
    AgentDocumentContentOut,
    AgentEmbeddingPageOut,
    AgentEmbeddingRecord,
    AgentIndexDeleteOut,
    AgentIndexDeleteRequest,
    AgentIndexStateOut,
    AgentIndexWriteOut,
    AgentIndexWriteRequest,
    AgentStaleOut,
)
from app.services import agent_index_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/internal/agent/index", tags=["agent-retrieval"])


@router.post("/document", response_model=AgentIndexWriteOut)
def write_document_index(
    payload: AgentIndexWriteRequest,
    db: Session = Depends(get_db),
    _: str = Depends(verify_agent_token),
) -> AgentIndexWriteOut:
    """写入（或整体替换）一篇文档的切片与向量。

    **幂等**：同一篇文档重复写入的结果一致 —— 旧切片会被整体替换，
    不会残留脏数据。

    Args:
        payload: 切片与向量载荷。
        db: 数据库会话。
        _: 服务间鉴权。

    Returns:
        写入结果。

    Raises:
        ValidationError: 载荷非法（序号重复、向量维度不匹配等）。
    """
    chunks = [item.model_dump() for item in payload.chunks]
    embeddings = [item.model_dump() for item in payload.embeddings]
    count = agent_index_service.replace_document_chunks(
        db,
        document_id=payload.document_id,
        space_id=payload.space_id,
        chunks=chunks,
        embeddings=embeddings,
        source_hash=payload.source_hash,
    )
    db.commit()
    return AgentIndexWriteOut(
        success=True,
        chunk_count=count,
        source_hash=payload.source_hash,
    )


@router.post("/delete", response_model=AgentIndexDeleteOut)
def delete_document_index(
    payload: AgentIndexDeleteRequest,
    db: Session = Depends(get_db),
    _: str = Depends(verify_agent_token),
) -> AgentIndexDeleteOut:
    """删除若干文档的切片与向量。

    Args:
        payload: 目标文档 id 列表。
        db: 数据库会话。
        _: 服务间鉴权。

    Returns:
        删除结果。
    """
    count = agent_index_service.remove_document_chunks(db, payload.document_ids)
    db.commit()
    return AgentIndexDeleteOut(success=True, chunk_count=count)


@router.get("/embeddings", response_model=AgentEmbeddingPageOut)
def list_embeddings(
    after_chunk_id: int = Query(default=0, ge=0, description="游标：只返回 id 更大的向量"),
    limit: int = Query(default=500, ge=1, le=2000, description="单次返回条数"),
    db: Session = Depends(get_db),
    _: str = Depends(verify_agent_token),
) -> AgentEmbeddingPageOut:
    """分页拉取向量（agent 侧据此构建内存索引）。

    **为什么分页**：向量总量随文档量增长，一次性拉完会让响应体膨胀。
    agent 侧按 ``chunk_id`` 递增拉取，直到 ``next_after_chunk_id`` 为 0。

    Args:
        after_chunk_id: 游标。
        limit: 单次返回条数上限。
        db: 数据库会话。
        _: 服务间鉴权。

    Returns:
        向量记录页。
    """
    records = agent_index_service.fetch_embeddings(
        db, after_chunk_id=after_chunk_id, limit=limit
    )
    next_cursor = records[-1]["chunk_id"] if records else 0
    return AgentEmbeddingPageOut(
        records=[AgentEmbeddingRecord(**record) for record in records],
        next_after_chunk_id=next_cursor,
    )


@router.get("/states", response_model=AgentIndexStateOut)
def list_index_states(
    db: Session = Depends(get_db),
    _: str = Depends(verify_agent_token),
) -> AgentIndexStateOut:
    """拉取「文档 id → 索引哈希」映射。

    agent 侧用它与 ``sha256(md_documents.markdown)`` 比对，
    判断哪些文档的索引已过期并触发重建（索引自愈，规则 B7）。

    Args:
        db: 数据库会话。
        _: 服务间鉴权。

    Returns:
        索引状态。
    """
    states = agent_index_service.fetch_chunk_states(db)
    return AgentIndexStateOut(
        states=states,
        total_chunks=agent_index_service.count_chunks(db),
    )


@router.get("/stale", response_model=AgentStaleOut)
def list_stale_documents(
    db: Session = Depends(get_db),
    _: str = Depends(verify_agent_token),
) -> AgentStaleOut:
    """列出索引已过期的文档 id。

    **为什么在 per_doc 侧算**：比对需要的两个值（正文哈希、索引哈希）
    都在 per_doc 的数据库里。放 agent 侧算就得为每篇文档发一次 HTTP ——
    一千篇文档一千次往返。per_doc 侧一次 SQL 就能比完。

    Args:
        db: 数据库会话。
        _: 服务间鉴权。

    Returns:
        过期文档的 id 列表。
    """
    stale = agent_index_service.find_stale_documents(db)
    return AgentStaleOut(document_ids=stale, total=len(stale))


@router.get("/chunks", response_model=AgentChunkSearchOut)
def search_chunks(
    q: str = Query(min_length=1, max_length=200, description="查询串"),
    limit: int = Query(default=20, ge=1, le=200, description="返回条数"),
    space_ids: str | None = Query(default=None, description="逗号分隔的文档库 id"),
    db: Session = Depends(get_db),
    _: str = Depends(verify_agent_token),
) -> AgentChunkSearchOut:
    """切片级关键词检索（BM25）。

    **分词口径在 per_doc 侧**：写入索引用 jieba 搜索引擎模式，
    查询用精确模式，两侧共用 ``app.utils.tokenizer``。
    agent 侧不重复实现分词 —— 口径不一致会静默漏召回。

    Args:
        q: 查询串。
        limit: 返回条数上限。
        space_ids: 逗号分隔的文档库 id；不传表示不限制。
        db: 数据库会话。
        _: 服务间鉴权。

    Returns:
        切片命中列表。
    """
    parsed = _parse_space_ids(space_ids)
    hits = agent_index_service.search_chunks(db, q, space_ids=parsed, limit=limit)
    return AgentChunkSearchOut(
        chunks=[AgentChunkHitOut(**_hit_to_dict(hit)) for hit in hits],
        total=len(hits),
    )


@router.get("/chunks/details", response_model=AgentChunkDetailOut)
def read_chunk_details(
    chunk_ids: str = Query(min_length=1, max_length=2000, description="逗号分隔的切片 id"),
    db: Session = Depends(get_db),
    _: str = Depends(verify_agent_token),
) -> AgentChunkDetailOut:
    """按 id 批量取切片详情（含正文、文档名与库标识）。

    **为什么需要它**：agent 侧的**向量路**只返回 ``chunk_id``，
    要把命中组装成「带正文的切片」必须回查一次。
    关键词路的响应已经带了正文，但向量路没有 ——
    两条路必须能汇合到同一种「切片详情」形态。

    **为什么批量而不是单个**：一次检索可能有几十个命中，
    逐个查就是几十次 HTTP 往返。

    Args:
        chunk_ids: 逗号分隔的切片 id。
        db: 数据库会话。
        _: 服务间鉴权。

    Returns:
        切片详情列表。
    """
    ids = _parse_int_list(chunk_ids)
    records = agent_index_service.fetch_chunk_details(db, ids)
    return AgentChunkDetailOut(
        chunks=[AgentChunkDetailItem(**record) for record in records],
        total=len(records),
    )


@router.get("/chunks/neighbors", response_model=AgentChunkNeighborsOut)
def read_chunk_neighbors(
    document_id: int = Query(ge=1, description="文档 id"),
    ordinal: int = Query(ge=0, description="锚点切片的文档内序号"),
    before: int = Query(default=1, ge=0, le=5, description="取前几片"),
    after: int = Query(default=1, ge=0, le=5, description="取后几片"),
    db: Session = Depends(get_db),
    _: str = Depends(verify_agent_token),
) -> AgentChunkNeighborsOut:
    """读取某个切片的前后邻居。

    **为什么需要它**：切片按长度或结构切开，**一句话的关键信息常被切在边界上**。
    检索命中半句话时，模型接不上上下文，只能靠猜或再检索一次。
    邻读是确定性的 —— 切片有稳定的 ``ordinal``，前后邻居可精确取到。

    **为什么按 ``ordinal`` 而非 ``chunk_id``**：`chunk_id` 是自增主键，
    整篇重建索引后会变（替换语义）；``ordinal`` 是文档内的逻辑位置，
    重建后不变 —— 用它做邻接关系才稳定。

    Args:
        document_id: 文档 id。
        ordinal: 锚点切片的文档内序号。
        before: 取前几片。
        after: 取后几片。
        db: 数据库会话。
        _: 服务间鉴权。

    Returns:
        邻接切片列表（按 ordinal 升序，含锚点自身）。
    """
    hits = agent_index_service.fetch_chunk_neighbors(
        db,
        document_id=document_id,
        ordinal=ordinal,
        before=before,
        after=after,
    )
    return AgentChunkNeighborsOut(
        chunks=[AgentChunkHitOut(**_hit_to_dict(hit)) for hit in hits],
        anchor_ordinal=ordinal,
        total=len(hits),
    )


@router.get("/document/{document_id}", response_model=AgentDocumentContentOut)
def read_document(
    document_id: int,
    db: Session = Depends(get_db),
    _: str = Depends(verify_agent_token),
) -> AgentDocumentContentOut:
    """读文档正文与当前哈希。

    agent 侧用它来（a）算切片、（b）比对索引新鲜度。

    Args:
        document_id: 文档 id。
        db: 数据库会话。
        _: 服务间鉴权。

    Returns:
        文档正文与哈希。

    Raises:
        NotFoundError: 文档不存在。
    """
    from app.models.document import Document

    document = db.get(Document, document_id)
    if document is None:
        raise NotFoundError("文档不存在")
    markdown = document.markdown or ""
    return AgentDocumentContentOut(
        document_id=document.document_id,
        space_id=document.space_id,
        document_name=document.document_name,
        markdown=markdown,
        source_hash=agent_index_service.content_hash(markdown),
    )


def _parse_space_ids(raw: str | None) -> list[int] | None:
    """解析逗号分隔的文档库 id 列表。

    Args:
        raw: 原始字符串。

    Returns:
        id 列表；不传表示不限制（返回 ``None``）；传了但全是非法值返回空列表。
    """
    if raw is None:
        return None
    result: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            result.append(int(part))
        except ValueError:
            continue
    return result


def _parse_int_list(raw: str | None) -> list[int]:
    """解析逗号分隔的整数列表。

    **与 ``_parse_space_ids`` 的区别**：那一个把「解析不出来」映射成
    ``None``（不限制），而这里必须映射成**空列表**（什么都不要）——
    切片 id 列表没有「不限制」这个语义，解析失败就是没有。

    Args:
        raw: 原始字符串。

    Returns:
        id 列表；解析不出任何值时返回空列表。
    """
    if not raw:
        return []
    result: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            result.append(int(part))
        except ValueError:
            continue
    return result


def _hit_to_dict(hit: agent_index_service.ChunkHit) -> dict[str, object]:
    """把内部命中对象转成响应字典。

    Args:
        hit: 切片命中。

    Returns:
        响应字典。
    """
    return {
        "chunk_id": hit.chunk_id,
        "document_id": hit.document_id,
        "space_id": hit.space_id,
        "ordinal": hit.ordinal,
        "heading_path": hit.heading_path,
        "content": hit.content,
        "token_count": hit.token_count,
        "bm25_score": hit.bm25_score,
        "document_name": hit.document_name,
        "space_identify": hit.space_identify,
        "space_name": hit.space_name,
    }


__all__ = ["router"]
