"""索引重建接口（per_doc → agent）。

**接口清单**：

- ``POST /agent/index/changed`` —— 通知「这些文档变了，请重建索引」
- ``GET /agent/index/stats`` —— 查询索引统计

**鉴权**：共享密钥（``X-Agent-Token``），与其他 agent 接口同一套依赖。

**为什么通知要立即响应**：per_doc 侧的保存操作会等这个响应
（虽然通知在它的后台线程池里）。agent 侧若同步做完切片+嵌入再返回，
per_doc 的那个后台线程就要等好几秒。**立即返回 + 后台处理**才符合
「不阻塞用户的保存操作」的要求。
"""

from __future__ import annotations

import logging
import threading

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.auth import verify_service_token
from app.retrieval.service import RetrievalService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent/index", tags=["agent-index"])

# 检索服务单例：向量索引是进程级状态，不能每次请求重建
_service: RetrievalService | None = None
_service_lock = threading.Lock()


def get_service() -> RetrievalService:
    """取得检索服务单例。

    Returns:
        检索服务实例。
    """
    global _service
    with _service_lock:
        if _service is None:
            _service = RetrievalService()
        return _service


class IndexChangedRequest(BaseModel):
    """索引变更通知。

    Attributes:
        document_ids: 变更的文档 id 列表。
    """

    document_ids: list[int] = Field(default_factory=list, max_length=10_000)


class IndexChangedOut(BaseModel):
    """索引变更通知的响应。

    Attributes:
        success: 是否已受理。
        accepted: 受理的文档数。
        message: 提示信息。
    """

    success: bool = Field(default=True)
    accepted: int = Field(default=0)
    message: str = Field(default="")


class IndexStatsOut(BaseModel):
    """索引统计响应。

    Attributes:
        vector_count: 内存中的向量数。
        stale_documents: 索引已过期的文档 id 列表。
        vector_bytes: 向量索引占用的字节数（估算）。
        vector_max_bytes: 向量索引的内存上限（字节）；0 表示不限制。
        vector_dropped: 因超过上限而被淘汰的向量数。
        vector_truncated: 索引是否因上限而不完整。
    """

    vector_count: int = Field(default=0)
    stale_documents: list[int] = Field(default_factory=list)
    vector_bytes: int = Field(default=0)
    vector_max_bytes: int = Field(default=0)
    vector_dropped: int = Field(default=0)
    vector_truncated: bool = Field(default=False)


@router.post("/changed", response_model=IndexChangedOut)
def index_changed(
    payload: IndexChangedRequest,
    _: str = Depends(verify_service_token),
) -> IndexChangedOut:
    """受理索引重建请求。

    **立即返回**：真正的重建（读正文 → 切片 → 嵌入 → 回写）在后台线程做，
    per_doc 的保存操作不该等它。

    Args:
        payload: 变更的文档 id 列表。
        _: 服务间鉴权。

    Returns:
        受理结果。
    """
    document_ids = list(payload.document_ids)
    if not document_ids:
        return IndexChangedOut(success=True, accepted=0, message="无待处理文档")

    service = get_service()
    thread = threading.Thread(
        target=_rebuild,
        args=(service, document_ids),
        name="index-rebuild",
        daemon=True,
    )
    thread.start()
    return IndexChangedOut(success=True, accepted=len(document_ids), message="已受理")


@router.get("/stats", response_model=IndexStatsOut)
def index_stats(_: str = Depends(verify_service_token)) -> IndexStatsOut:
    """查询索引统计。

    **为什么要把内存占用也暴露出来**：向量索引是**唯一**会随文档量
    无上界增长的结构（其它都是数据库里的数据）。不暴露它的占用，
    运维就看不到「内存被吃光」这件事正在发生。

    Args:
        _: 服务间鉴权。

    Returns:
        索引统计；per_doc 不可达时返回空统计而不是报错
        （统计接口是给人看的，不该因为后端故障就 500）。
    """
    service = get_service()
    try:
        stale = service.stale_documents()
    except Exception:  # noqa: BLE001 - 统计接口不因后端故障而失败
        logger.warning("查询过期文档列表失败")
        stale = []
    return IndexStatsOut(
        vector_count=service.vector_index_size,
        stale_documents=stale,
        vector_bytes=service.vector_index_used_bytes,
        vector_max_bytes=service.vector_index_max_bytes,
        vector_dropped=service.vector_index_dropped,
        vector_truncated=service.vector_index_truncated,
    )


def _rebuild(service: RetrievalService, document_ids: list[int]) -> None:
    """后台重建索引。

    Args:
        service: 检索服务。
        document_ids: 文档 id 列表。
    """
    for document_id in document_ids:
        try:
            count = service.reindex_document(document_id)
            logger.info("索引重建完成 (document_id=%s, chunks=%s)", document_id, count)
        except Exception:  # noqa: BLE001 - 单篇失败不影响其余文档
            logger.exception("索引重建失败 (document_id=%s)", document_id)


__all__ = [
    "IndexChangedOut",
    "IndexChangedRequest",
    "IndexStatsOut",
    "get_service",
    "router",
]
