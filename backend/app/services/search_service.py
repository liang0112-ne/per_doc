"""搜索模块业务逻辑。

职责边界：
- **索引同步**：文档创建 / 更新 / 删除时维护 FTS5 索引
- **索引重建**：索引缺失或与正文不一致时的全量重建
- **检索**：全局搜索与库内搜索，带可见性过滤、分页与摘要片段

本模块不感知 HTTP（不抛 ``HTTPException``、不 import ``Depends``），
响应组装由 ``app.api.search`` 完成。

与存量实现（``mindoc-master/models/DocumentSearchResult.go``）的差异：

- 存量实现用 ``LIKE '%keyword%'`` 拼接空格做模糊匹配，性能随数据量线性劣化；
  per_doc 改用 SQLite FTS5 倒排索引，检索复杂度与命中数相关而非库大小
- 存量实现在写入侧不分词，靠空格拆词；per_doc 写入与查询两侧都做中文分词
  （jieba 搜索引擎模式），这是中文检索能生效的前提
- 存量实现的分词逻辑在 Go 侧（``gojieba``），per_doc 用 Python 版 ``jieba``，
  切词口径一致（均为搜索引擎模式）

索引是**派生数据**：即便索引丢失或与正文不一致，也应能通过重建恢复，
因此索引写入失败不会中断文档的增删改主流程。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from app.db import fts
from app.models.document import Document
from app.models.space import Space
from app.utils.tokenizer import (
    build_index_text,
    build_like_pattern,
    build_match_query,
    query_tokens,
)

logger = logging.getLogger(__name__)

# 摘要片段长度
SNIPPET_LENGTH = 80

# 检索引擎标识
ENGINE_FTS = "fts"
ENGINE_LIKE = "like"

# 计票检索的最低覆盖率：至少命中一半的查询词。
#
# **为什么是 0.5**：覆盖率太低等于「命中任意一个词就行」，
# 召回过宽会让弱相关文档挤掉真正相关的那条。
COVERAGE_MIN_RATIO = 0.5

# 计票兜底生效的**最少 token 数**。
#
# **为什么短查询不走兜底**：2~3 个词的查询是**精确关键词查找**
# （「旧内容」「登录 订单」），AND 零命中就说明**确实没有**这份内容 ——
# 走兜底会让「旧内容」命中只含「内容」的文档，
# **索引陈旧时旧内容会被误召回**。
COVERAGE_MIN_TOKENS = 4


@dataclass
class SearchHit:
    """一条检索命中（service 层内部结构）。"""

    document_id: int
    score: float = 0.0


def ensure_index(db: Session) -> bool:
    """确保索引表存在且与正文一致。

    索引表不存在时创建；若索引为空但库中已有文档，则做一次全量重建
    （例如从存量数据迁移而来、或索引被误删）。

    Args:
        db: 数据库会话。

    Returns:
        当前数据库是否可用 FTS5 索引。
    """
    connection = db.connection()
    if not fts.is_sqlite(connection) or not fts.fts5_available(connection):
        logger.info("当前数据库不支持 FTS5，检索将降级为 LIKE 方案")
        return False

    if not fts.fts_table_exists(connection):
        fts.create_fts_table(connection)
        # 建表后提交并重新取连接：commit 会释放当前连接，
        # 继续沿用旧连接会抛 ResourceClosedError
        db.commit()
        connection = db.connection()

    has_document = db.scalar(select(Document.document_id).limit(1)) is not None
    if not has_document:
        return True
    if fts.count_all(connection) > 0:
        return True
    rebuild_index(db)
    return True


def rebuild_index(db: Session) -> int:
    """重建全部索引。

    Args:
        db: 数据库会话。

    Returns:
        写入的索引条数。
    """
    connection = db.connection()
    if not fts.is_sqlite(connection) or not fts.fts5_available(connection):
        return 0

    fts.create_fts_table(connection)
    # 全量重建前先清空：索引表没有批量清空接口，按 rowid 全删最直接
    statement = text(f"DELETE FROM {fts.fts_table_name()}")  # noqa: S608
    connection.execute(statement)

    documents = list(db.scalars(select(Document)).all())
    for document in documents:
        fts.upsert_document(
            connection,
            document_id=document.document_id,
            space_id=document.space_id,
            document_name=build_index_text(document.document_name),
            markdown=build_index_text(document.markdown),
        )
    db.commit()
    logger.info("全文索引重建完成 (documents=%s)", len(documents))
    return len(documents)


def index_document(db: Session, document: Document) -> bool:
    """把一篇文档写入索引。

    索引写入失败不影响文档本身的操作，故此处只记日志不抛错。

    Args:
        db: 数据库会话。
        document: 目标文档。

    Returns:
        是否成功写入索引。
    """
    connection = db.connection()
    if not fts.is_sqlite(connection) or not fts.fts5_available(connection):
        return False
    try:
        fts.create_fts_table(connection)
        fts.upsert_document(
            connection,
            document_id=document.document_id,
            space_id=document.space_id,
            document_name=build_index_text(document.document_name),
            markdown=build_index_text(document.markdown),
        )
    except Exception:  # noqa: BLE001 - 索引是派生数据，失败不阻断主流程
        logger.exception("写入全文索引失败 (document_id=%s)", document.document_id)
        return False
    return True


def remove_documents(db: Session, document_ids: list[int]) -> int:
    """从索引中删除若干篇文档。

    Args:
        db: 数据库会话。
        document_ids: 文档 id 列表。

    Returns:
        删除的索引条数。
    """
    if not document_ids:
        return 0
    connection = db.connection()
    if not fts.is_sqlite(connection):
        return 0
    try:
        return fts.delete_documents(connection, document_ids)
    except Exception:  # noqa: BLE001 - 索引是派生数据，失败不阻断主流程
        logger.exception("删除全文索引失败 (count=%s)", len(document_ids))
        return 0


def remove_space(db: Session, space_id: int) -> int:
    """删除某个文档库下的全部索引。

    Args:
        db: 数据库会话。
        space_id: 文档库 id。

    Returns:
        删除的索引条数。
    """
    connection = db.connection()
    if not fts.is_sqlite(connection):
        return 0
    try:
        return fts.delete_space_documents(connection, space_id)
    except Exception:  # noqa: BLE001 - 索引是派生数据，失败不阻断主流程
        logger.exception("删除文档库索引失败 (space_id=%s)", space_id)
        return 0


def search_documents(
    db: Session,
    keyword: str,
    space_ids: list[int] | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[SearchHit], int, str]:
    """检索文档。

    检索策略：
    1. 首选 FTS5 的多词 AND 匹配 —— 要求文档同时包含查询的各个词，
       精确度最高
    2. AND 无命中时退回**逐词计票**（quorum）匹配；
       再无命中则退回 LIKE 模糊匹配，口径与存量实现一致
       （关键词中的空格替换为 ``%``，各段按顺序出现即命中）
    3. 数据库不支持 FTS5 时直接使用 LIKE 方案

    **为什么第 2 级用计票而不是 OR**：OR 会让「旧内容」这类查询
    命中只含「内容」的文档，召回过宽产生的误报比漏召回更影响可用性。
    计票要求「命中一半以上的词」，既救得回自然语言问句，
    又不会把弱相关文档放进来。

    Args:
        db: 数据库会话。
        keyword: 关键词。
        space_ids: 限定可见的文档库 id；``None`` 表示不限制。
        page: 页码，从 1 开始。
        page_size: 每页条数。

    Returns:
        ``(命中列表, 总数, 引擎标识)``。
    """
    if not keyword.strip():
        return [], 0, ENGINE_FTS

    connection = db.connection()
    fts_ready = fts.is_sqlite(connection) and fts.fts5_available(connection)
    if fts_ready:
        hits, total = _search_by_fts(connection, keyword, space_ids)
        if total > 0:
            return _paginate(hits, page, page_size), total, ENGINE_FTS
        # AND 零命中 → 逐词计票兜底（自然语言问句常含「分别」「是什么」这类
        # 文档里根本不存在的词，AND 必然为零）
        coverage_hits, coverage_total = _search_by_coverage(connection, keyword, space_ids)
        if coverage_total > 0:
            return (
                _paginate(coverage_hits, page, page_size),
                coverage_total,
                ENGINE_FTS,
            )

    hits, total = _search_by_like(db, keyword, space_ids)
    if total > 0:
        return _paginate(hits, page, page_size), total, ENGINE_LIKE
    # 两种方式都没有命中时，引擎标识按「首选引擎」给出，保持语义稳定
    return [], 0, ENGINE_FTS if fts_ready else ENGINE_LIKE


def collect_documents(db: Session, document_ids: list[int]) -> dict[int, Document]:
    """按 id 批量取文档（避免逐条查询）。

    Args:
        db: 数据库会话。
        document_ids: 文档 id 列表。

    Returns:
        ``文档 id → 文档`` 映射。
    """
    if not document_ids:
        return {}
    documents = list(
        db.scalars(select(Document).where(Document.document_id.in_(document_ids))).all()
    )
    return {document.document_id: document for document in documents}


def get_space_map(db: Session, space_ids: list[int]) -> dict[int, Space]:
    """按 id 批量取文档库。

    Args:
        db: 数据库会话。
        space_ids: 文档库 id 列表。

    Returns:
        ``文档库 id → 文档库`` 映射。
    """
    if not space_ids:
        return {}
    spaces = list(db.scalars(select(Space).where(Space.space_id.in_(space_ids))).all())
    return {space.space_id: space for space in spaces}


def build_snippet(markdown: str | None, keyword: str) -> str:
    """截取命中位置附近的文本作为摘要。

    Args:
        markdown: 文档 Markdown 源码。
        keyword: 原始关键词。

    Returns:
        摘要文本；无命中时返回开头片段。
    """
    plain = re.sub(r"\s+", " ", markdown or "").strip()
    if not plain:
        return ""
    target = keyword.strip().lower()
    index = plain.lower().find(target)
    if index < 0:
        return plain[:SNIPPET_LENGTH]
    start = max(0, index - SNIPPET_LENGTH // 3)
    return plain[start : start + SNIPPET_LENGTH]


def _search_by_fts(
    connection: Connection,
    keyword: str,
    space_ids: list[int] | None,
) -> tuple[list[SearchHit], int]:
    """用 FTS5 检索（多词 AND 组合）。"""
    match_query = build_match_query(keyword)
    if match_query is None:
        return [], 0

    total = fts.count_matches(connection, match_query, space_ids)
    if total == 0:
        return [], 0
    rows = fts.match_documents(connection, match_query, space_ids)
    return [SearchHit(document_id=doc_id, score=score) for doc_id, score in rows], total


def _search_by_coverage(
    connection: Connection,
    keyword: str,
    space_ids: list[int] | None,
) -> tuple[list[SearchHit], int]:
    """用逐词计票（quorum）检索（AND 零命中时的兜底）。

    **为什么不用 OR**：OR 会让「旧内容」命中只含「内容」的文档。
    计票要求「命中一半以上的词」，既救得回自然语言问句，
    又不放大误召回。
    """
    tokens = query_tokens(keyword)
    if len(tokens) < COVERAGE_MIN_TOKENS:
        return [], 0

    threshold = max(1, -(-len(tokens) * COVERAGE_MIN_RATIO // 1))
    votes: dict[int, int] = {}
    scores: dict[int, float] = {}
    for token in tokens:
        expression = f'"{token}"'
        try:
            rows = fts.match_documents(connection, expression, space_ids)
        except Exception:  # noqa: BLE001 - 单个词匹配失败不影响其它词
            logger.debug("FTS 匹配失败，已跳过该词：%s", token, exc_info=True)
            continue
        for doc_id, score in rows:
            votes[doc_id] = votes.get(doc_id, 0) + 1
            previous = scores.get(doc_id)
            if previous is None or score < previous:
                scores[doc_id] = score

    ranked = [
        (doc_id, count) for doc_id, count in votes.items() if count >= threshold
    ]
    ranked.sort(key=lambda item: (-item[1], scores.get(item[0], 0.0)))
    hits = [SearchHit(document_id=doc_id, score=scores.get(doc_id, 0.0)) for doc_id, _ in ranked]
    return hits, len(hits)


def _search_by_like(
    db: Session,
    keyword: str,
    space_ids: list[int] | None,
) -> tuple[list[SearchHit], int]:
    """用 LIKE 模糊匹配检索（FTS5 未命中或不可用时的兜底方案）。

    口径与存量实现一致：关键词中的空格替换为 ``%``，标题或正文按序命中即算。
    """
    pattern = build_like_pattern(keyword)
    if pattern is None:
        return [], 0

    stmt = select(Document.document_id).where(
        Document.document_name.like(pattern) | Document.markdown.like(pattern)
    )
    if space_ids is not None:
        if not space_ids:
            return [], 0
        stmt = stmt.where(Document.space_id.in_(space_ids))
    rows = list(db.scalars(stmt).all())
    return [SearchHit(document_id=int(doc_id)) for doc_id in rows], len(rows)


def _paginate(hits: list[SearchHit], page: int, page_size: int) -> list[SearchHit]:
    """按页码切片。"""
    offset = max(page - 1, 0) * page_size
    return hits[offset : offset + page_size]
