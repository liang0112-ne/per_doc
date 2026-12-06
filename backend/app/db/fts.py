"""SQLite FTS5 全文索引基础设施。

本模块只负责「索引表的建表 / 写入 / 删除 / 查询原语」，不含业务规则；
业务编排（分词、可见性过滤、分页、摘要）在 ``app.services.search_service``。

设计要点：

1. **索引是派生数据，不做外键级联**。``md_documents`` 删除时索引行由
   service 层显式清理，避免外键指向虚拟表（SQLite 虚拟表不支持外键）。
2. **中文必须预分词**。FTS5 的 ``unicode61`` 分词器把连续的汉字视为
   一个 token（实测 ``用户登录流程`` 无法被 ``用户`` 命中），因此写入前
   用 jieba 切词并以空格连接，查询时用同一套切词逻辑生成 MATCH 表达式。
   两端口径必须一致，否则索引形同虚设。
3. **标题与正文分列存储**，以便 bm25 给予标题命中更高权重。
4. **降级**：非 SQLite 或缺少 FTS5 编译支持时，检索自动退回 LIKE 方案，
   由 service 层判断，不在本模块抛错。

本模块使用原生 SQL（``text()``）而非 ORM：FTS5 虚拟表无法用 ORM 映射，
且 MATCH 属于 FTS5 专有语法。所有外部输入均以绑定参数传入，不做字符串拼接。
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Sequence

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from app.db.base import table_name

logger = logging.getLogger(__name__)

# 索引表名后缀（与 md_documents 同前缀）
FTS_TABLE_SUFFIX = "documents_fts"

# 表名白名单：只允许字母、数字与下划线
_TABLE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")

# 标题命中权重，标题比正文更能代表文档主题
BM25_TITLE_WEIGHT = 10.0
# 正文命中权重
BM25_BODY_WEIGHT = 5.0
# 非索引列不参与打分
BM25_FILTER_WEIGHT = 0.0


def fts_table_name() -> str:
    """返回索引表名（含配置的表前缀）。

    表名会被拼进 DDL/DML 字符串（FTS5 虚拟表无法用 ORM 映射），
    因此先做白名单校验，确保其中不含 SQL 语法字符 ——
    即使表前缀被外部配置污染，也不会造成注入。
    """
    name = table_name(FTS_TABLE_SUFFIX)
    if not _TABLE_NAME_PATTERN.fullmatch(name):
        raise ValueError(f"非法的索引表名：{name}")
    return name


def is_sqlite(connection: Connection) -> bool:
    """判断当前连接是否为 SQLite。"""
    return connection.dialect.name == "sqlite"


# FTS5 是否可用取决于 SQLite 的编译选项，与具体连接无关，
# 因此按方言缓存探测结果，避免每次检索都建一张临时虚表再删除
_FTS5_SUPPORTED: dict[str, bool] = {}


def fts5_available(connection: Connection) -> bool:
    """检测当前连接是否支持 FTS5。

    某些 SQLite 编译未包含 FTS5，此时建表会直接报错，
    因此使用前必须探测。探测方式为建一张临时虚表再删除 ——
    比查询 ``pragma_compile_options`` 可靠，后者并非所有构建都会列出该选项。
    """
    dialect = connection.dialect.name
    if dialect != "sqlite":
        return False
    cached = _FTS5_SUPPORTED.get(dialect)
    if cached is not None:
        return cached
    try:
        connection.execute(text("CREATE VIRTUAL TABLE IF NOT EXISTS temp._fts_probe USING fts5(x)"))
        connection.execute(text("DROP TABLE IF EXISTS temp._fts_probe"))
    except Exception:  # noqa: BLE001 - 探测失败一律按不可用处理
        _FTS5_SUPPORTED[dialect] = False
        return False
    _FTS5_SUPPORTED[dialect] = True
    return True


def fts_table_exists(connection: Connection) -> bool:
    """判断索引表是否已存在。"""
    return (
        connection.execute(
            text("SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = :table_name"),
            {"table_name": fts_table_name()},
        ).scalar()
        or 0
    ) > 0


def create_fts_table(connection: Connection) -> None:
    """创建索引表（幂等）。

    Args:
        connection: 数据库连接。

    Raises:
        RuntimeError: 当前连接不支持 FTS5。
    """
    if not fts5_available(connection):
        raise RuntimeError("当前数据库不支持 FTS5，无法建立全文索引")
    connection.execute(
        text(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS {fts_table_name()} USING fts5("
            "space_id UNINDEXED, "
            "document_name, "
            "markdown, "
            "tokenize='unicode61 remove_diacritics 2'"
            ")"
        )
    )


def drop_fts_table(connection: Connection) -> None:
    """删除索引表（幂等），仅供迁移回滚与测试清理使用。"""
    connection.execute(text(f"DROP TABLE IF EXISTS {fts_table_name()}"))


def upsert_document(
    connection: Connection,
    document_id: int,
    space_id: int,
    document_name: str,
    markdown: str,
) -> None:
    """写入或更新一条索引。

    FTS5 不支持标准 UPSERT 语义，这里先按 rowid 删除再插入，
    两者在同一事务内完成，效果等价。

    Args:
        connection: 数据库连接。
        document_id: 文档 id（作为索引表的 rowid）。
        space_id: 所属文档库 id（非索引列，用于过滤）。
        document_name: 已分词的文档名。
        markdown: 已分词的正文。
    """
    delete_documents(connection, [document_id])
    connection.execute(
        text(
            f"INSERT INTO {fts_table_name()}(rowid, space_id, document_name, markdown) "  # noqa: S608
            "VALUES (:document_id, :space_id, :document_name, :markdown)"
        ),
        {
            "document_id": document_id,
            "space_id": space_id,
            "document_name": document_name,
            "markdown": markdown,
        },
    )


def delete_documents(connection: Connection, document_ids: Sequence[int] | Iterable[int]) -> int:
    """按 rowid 删除若干条索引。

    Args:
        connection: 数据库连接。
        document_ids: 文档 id 列表。

    Returns:
        实际删除的行数。
    """
    ids = list(document_ids)
    if not ids:
        return 0
    statement = text(
        f"DELETE FROM {fts_table_name()} WHERE rowid IN :ids"  # noqa: S608
    ).bindparams(
        bindparam("ids", expanding=True),
    )
    result = connection.execute(statement, {"ids": ids})
    return int(result.rowcount or 0)


def delete_space_documents(connection: Connection, space_id: int) -> int:
    """删除某个文档库下的全部索引。

    Args:
        connection: 数据库连接。
        space_id: 文档库 id。

    Returns:
        实际删除的行数。
    """
    result = connection.execute(
        text(f"DELETE FROM {fts_table_name()} WHERE space_id = :space_id"),  # noqa: S608
        {"space_id": space_id},
    )
    return int(result.rowcount or 0)


def match_documents(
    connection: Connection,
    match_query: str,
    space_ids: Sequence[int] | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[tuple[int, float]]:
    """执行 MATCH 查询并按相关度排序。

    Args:
        connection: 数据库连接。
        match_query: FTS5 MATCH 表达式。
        space_ids: 限定可见的文档库 id；``None`` 表示不限制。
        limit: 返回条数上限；``None`` 表示不限制。
        offset: 偏移量。

    Returns:
        ``(文档 id, bm25 分数)`` 列表，分数越小越相关。
    """
    sql = (
        f"SELECT rowid AS document_id, "  # noqa: S608
        f"bm25({fts_table_name()}, :filter_weight, :title_weight, :body_weight) AS score "
        f"FROM {fts_table_name()} WHERE {fts_table_name()} MATCH :match_query"
    )
    params: dict[str, object] = {
        "match_query": match_query,
        "filter_weight": BM25_FILTER_WEIGHT,
        "title_weight": BM25_TITLE_WEIGHT,
        "body_weight": BM25_BODY_WEIGHT,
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
        sql += " LIMIT :limit OFFSET :offset"
        params["limit"] = limit
        params["offset"] = offset

    rows = connection.execute(statement, params).all()
    return [(int(row.document_id), float(row.score)) for row in rows]


def count_all(connection: Connection) -> int:
    """统计索引表的总行数。

    索引表不存在时返回 0 而不是抛错：它是派生数据，可能尚未建立
    （新建库、迁移前、或迁移后尚未重建），统计概览不应因此报错。
    """
    if not fts_table_exists(connection):
        return 0
    statement = text(f"SELECT count(*) FROM {fts_table_name()}")  # noqa: S608
    return int(connection.execute(statement).scalar() or 0)


def count_matches(
    connection: Connection,
    match_query: str,
    space_ids: Sequence[int] | None = None,
) -> int:
    """统计 MATCH 命中的条数。

    Args:
        connection: 数据库连接。
        match_query: FTS5 MATCH 表达式。
        space_ids: 限定可见的文档库 id；``None`` 表示不限制。

    Returns:
        命中条数。
    """
    sql = f"SELECT count(*) FROM {fts_table_name()} WHERE {fts_table_name()} MATCH :match_query"  # noqa: S608
    params: dict[str, object] = {"match_query": match_query}
    statement = text(sql)
    if space_ids is not None:
        if not space_ids:
            return 0
        sql += " AND space_id IN :space_ids"
        statement = text(sql).bindparams(bindparam("space_ids", expanding=True))
        params["space_ids"] = list(space_ids)
    return int(connection.execute(statement, params).scalar() or 0)
