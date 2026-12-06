"""切片级 FTS5 索引原语。

与 ``app.db.fts``（文档级全文索引）**并存且互不干扰**：
``md_documents_fts`` 索引整篇文档，``md_agent_chunks_fts`` 索引单个切片。

**为什么要两级索引**：智能体检索的召回单元是「切片」而不是「文档」。
文档级索引命中后只能拿到整篇正文，塞进模型上下文既浪费 token 又稀释语义；
切片级索引命中后直接给出「这一小段是什么」。

**分词口径必须与文档级一致**：写入侧同样用 jieba 搜索引擎模式预分词
（复用 ``app.utils.tokenizer.build_index_text``），查询侧用精确模式。
口径不一致则 token 对不上，检索必然漏召回。

本模块只负责「建表 / 写入 / 删除 / MATCH 查询」原语，不含业务编排。
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Sequence

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from app.db.base import table_name

logger = logging.getLogger(__name__)

# 切片索引表名后缀
CHUNK_FTS_TABLE_SUFFIX = "agent_chunks_fts"

# 表名白名单：只允许字母、数字与下划线
_TABLE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")

# 非索引列不参与打分
BM25_FILTER_WEIGHT = 0.0
# 切片正文的权重
BM25_CONTENT_WEIGHT = 1.0


def chunk_fts_table_name() -> str:
    """返回切片索引表名（含配置的表前缀）。

    表名会被拼进 DDL/DML 字符串（FTS5 虚拟表无法用 ORM 映射），
    因此先做白名单校验，避免表前缀被外部配置污染后造成注入。
    """
    name = table_name(CHUNK_FTS_TABLE_SUFFIX)
    if not _TABLE_NAME_PATTERN.fullmatch(name):
        raise ValueError(f"非法的切片索引表名：{name}")
    return name


def create_chunk_fts_table(connection: Connection) -> None:
    """创建切片索引表（幂等）。

    Args:
        connection: 数据库连接。

    Raises:
        RuntimeError: 当前连接不支持 FTS5。
    """
    if not is_sqlite(connection) or not fts5_available(connection):
        raise RuntimeError("当前数据库不支持 FTS5，无法建立切片索引")
    connection.execute(
        text(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS {chunk_fts_table_name()} USING fts5("
            "chunk_id UNINDEXED, "
            "space_id UNINDEXED, "
            "content, "
            "tokenize='unicode61 remove_diacritics 2'"
            ")"
        )
    )


def drop_chunk_fts_table(connection: Connection) -> None:
    """删除切片索引表（幂等），仅供迁移回滚与测试清理使用。"""
    connection.execute(text(f"DROP TABLE IF EXISTS {chunk_fts_table_name()}"))


def upsert_chunk(connection: Connection, chunk_id: int, space_id: int, content: str) -> None:
    """写入或更新一条切片索引。

    Args:
        connection: 数据库连接。
        chunk_id: 切片 id（作为索引表的 rowid）。
        space_id: 所属文档库 id（非索引列，用于可见性过滤）。
        content: **已分词**的切片正文。
    """
    connection.execute(
        text(
            f"DELETE FROM {chunk_fts_table_name()} WHERE rowid = :chunk_id"  # noqa: S608
        ),
        {"chunk_id": chunk_id},
    )
    connection.execute(
        text(
            f"INSERT INTO {chunk_fts_table_name()}(rowid, chunk_id, space_id, content) "  # noqa: S608
            "VALUES (:chunk_id, :chunk_id, :space_id, :content)"
        ),
        {"chunk_id": chunk_id, "space_id": space_id, "content": content},
    )


def delete_chunks(connection: Connection, chunk_ids: Sequence[int] | Iterable[int]) -> int:
    """按 rowid 删除若干条切片索引。

    Args:
        connection: 数据库连接。
        chunk_ids: 切片 id 列表。

    Returns:
        实际删除的行数。
    """
    ids = list(chunk_ids)
    if not ids:
        return 0
    statement = text(
        f"DELETE FROM {chunk_fts_table_name()} WHERE rowid IN :ids"  # noqa: S608
    ).bindparams(bindparam("ids", expanding=True))
    result = connection.execute(statement, {"ids": ids})
    return int(result.rowcount or 0)


def delete_space_chunks(connection: Connection, space_id: int) -> int:
    """删除某个文档库下的全部切片索引。

    Args:
        connection: 数据库连接。
        space_id: 文档库 id。

    Returns:
        实际删除的行数。
    """
    result = connection.execute(
        text(f"DELETE FROM {chunk_fts_table_name()} WHERE space_id = :space_id"),  # noqa: S608
        {"space_id": space_id},
    )
    return int(result.rowcount or 0)


def match_chunks(
    connection: Connection,
    match_query: str,
    space_ids: Sequence[int] | None = None,
    limit: int | None = None,
) -> list[tuple[int, float]]:
    """执行 MATCH 查询并按相关度排序。

    Args:
        connection: 数据库连接。
        match_query: FTS5 MATCH 表达式。
        space_ids: 限定可见的文档库 id；``None`` 表示不限制。
        limit: 返回条数上限；``None`` 表示不限制。

    Returns:
        ``(切片 id, bm25 分数)`` 列表，分数越小越相关。
    """
    sql = (
        f"SELECT rowid AS chunk_id, "  # noqa: S608
        f"bm25({chunk_fts_table_name()}, :filter_weight, :filter_weight, :content_weight) AS score "
        f"FROM {chunk_fts_table_name()} WHERE {chunk_fts_table_name()} MATCH :match_query"
    )
    params: dict[str, object] = {
        "match_query": match_query,
        "filter_weight": BM25_FILTER_WEIGHT,
        "content_weight": BM25_CONTENT_WEIGHT,
    }
    statement = text(sql)
    if space_ids is not None:
        if not space_ids:
            return []
        sql += " AND space_id IN :space_ids"
        statement = text(sql).bindparams(bindparam("space_ids", expanding=True))
        params["space_ids"] = list(space_ids)
    sql += " ORDER BY score ASC"
    if limit is not None:
        sql += " LIMIT :limit"
        params["limit"] = limit

    rows = connection.execute(statement, params).all()
    return [(int(row.chunk_id), float(row.score)) for row in rows]


def match_chunks_by_coverage(
    connection: Connection,
    tokens: Sequence[str],
    space_ids: Sequence[int] | None = None,
    limit: int | None = None,
    min_coverage: float = 0.0,
) -> list[tuple[int, float]]:
    """逐词计票检索（quorum）。

    **为什么需要它**：``AND`` 语义要求「命中必须同时包含所有查询词」。
    对短关键词这是对的（精确），但对**自然语言问句**就过于严格 ——
    「per_doc 的切片策略和 RRF 常数分别是什么」会切出
    ``分别``、``什么`` 这类**问句专用词**，文档里根本没有，
    于是 ``AND`` 必然零命中，检索直接失效。

    **为什么不用 OR 取代 AND**：OR 会让「只含任意一个词」的弱相关文档
    也排在前面 —— 实测「旧内容」会命中只含「内容」的文档，
    **索引陈旧时旧内容也会被误召回**。召回过宽比漏召回更危险。

    **计票口径**：对每个 token 单独发一次 MATCH，
    按「命中了几个 token」给文档计票，只保留票数达标的结果。
    票数阈值取 ``ceil(词数 * min_coverage)``，且至少 1 票。

    **排序**：票数降序，同票数时按 BM25 分数升序（越小越相关）。

    Args:
        connection: 数据库连接。
        tokens: 查询 token 列表。
        space_ids: 限定可见的文档库 id；``None`` 表示不限制。
        limit: 返回条数上限；``None`` 表示不限制。
        min_coverage: 最低覆盖率（0~1）。0.5 表示「至少命中一半的词」。

    Returns:
        ``(切片 id, 覆盖票数)`` 列表，按票数降序。
    """
    tokens = [token for token in tokens if token]
    if not tokens:
        return []

    import math

    threshold = max(1, math.ceil(len(tokens) * max(0.0, min(min_coverage, 1.0))))

    votes: dict[int, int] = {}
    bm25: dict[int, float] = {}
    for token in tokens:
        expression = f'"{token}"'
        try:
            rows = match_chunks(connection, expression, space_ids, limit=None)
        except Exception:  # noqa: BLE001 - 单个词匹配失败不影响其它词
            logger.warning("切片计票检索：词 %s 匹配失败", token)
            continue
        for chunk_id, score in rows:
            votes[chunk_id] = votes.get(chunk_id, 0) + 1
            previous = bm25.get(chunk_id)
            if previous is None or score < previous:
                bm25[chunk_id] = score

    if not votes:
        return []

    ranked = [
        (chunk_id, float(count))
        for chunk_id, count in votes.items()
        if count >= threshold
    ]
    ranked.sort(key=lambda item: (-item[1], bm25.get(int(item[0]), 0.0)))
    if limit is not None:
        ranked = ranked[:limit]
    return [(int(chunk_id), float(count)) for chunk_id, count in ranked]


def count_all(connection: Connection) -> int:
    """统计切片索引表的总行数。

    索引表不存在时返回 0 而不是抛错：它是派生数据，可能尚未建立。
    """
    exists = connection.execute(
        text("SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = :table_name"),
        {"table_name": chunk_fts_table_name()},
    ).scalar()
    if not exists:
        return 0
    statement = text(f"SELECT count(*) FROM {chunk_fts_table_name()}")  # noqa: S608
    return int(connection.execute(statement).scalar() or 0)


def is_sqlite(connection: Connection) -> bool:
    """判断当前连接是否为 SQLite。"""
    return connection.dialect.name == "sqlite"


def fts5_available(connection: Connection) -> bool:
    """检测当前连接是否支持 FTS5。

    某些 SQLite 编译未包含 FTS5，此时建表会直接报错，
    因此使用前必须探测。这里直接复用 ``app.db.fts`` 的探测结果缓存。
    """
    from app.db.fts import fts5_available as _available

    return _available(connection)


__all__ = [
    "BM25_CONTENT_WEIGHT",
    "BM25_FILTER_WEIGHT",
    "CHUNK_FTS_TABLE_SUFFIX",
    "chunk_fts_table_name",
    "count_all",
    "create_chunk_fts_table",
    "delete_chunks",
    "delete_space_chunks",
    "drop_chunk_fts_table",
    "fts5_available",
    "is_sqlite",
    "match_chunks",
    "match_chunks_by_coverage",
    "upsert_chunk",
]
