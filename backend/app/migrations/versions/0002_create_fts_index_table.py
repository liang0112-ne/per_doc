"""create fts5 index table

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-25 16:10:00.000000

说明：
FTS5 是 SQLite 的虚拟表，不能用 Alembic 的 ``op.create_table`` 建模，
因此这里用原生 SQL 建表。表名带表前缀，与 ``md_documents`` 保持一致。

``space_id`` 标记为 UNINDEXED —— 它只用于可见性过滤，不参与检索与打分。
标题与正文分列存储，便于 bm25 给予标题命中更高权重。
"""

from collections.abc import Sequence

from alembic import op

from app.core.config import settings

# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 索引表名跟随表前缀配置，与 app.db.fts.fts_table_name() 保持一致
FTS_TABLE = f"{settings.db_prefix}documents_fts"


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        f"CREATE VIRTUAL TABLE IF NOT EXISTS {FTS_TABLE} USING fts5("
        "space_id UNINDEXED, "
        "document_name, "
        "markdown, "
        "tokenize='unicode61 remove_diacritics 2'"
        ")"
    )
    # 索引内容由应用侧维护：文档写入时同步写入索引，
    # 首次建表后由 `scripts/rebuild_search_index.py` 做全量回填


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(f"DROP TABLE IF EXISTS {FTS_TABLE}")
