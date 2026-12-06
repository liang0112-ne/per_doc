"""create agent chunks and embeddings tables

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-03 13:20:00.000000

说明：
M2「检索层重构」新增两张表 —— 文档切片与切片向量。

**这两张表是派生数据**：可以由 ``md_documents.markdown`` 重新算出来，
所以 ``downgrade()`` 直接删表即可，不涉及任何数据搬迁。

**新增 FTS5 虚表** ``md_agent_chunks_fts``：切片级关键词索引。
FTS5 是 SQLite 虚拟表，无法用 Alembic 的 ``op.create_table`` 建模，
因此这里用原生 SQL 建表（与 ``0002`` 的 ``md_documents_fts`` 同构）。

``space_id`` 标记为 UNINDEXED —— 它只用于可见性过滤，不参与检索与打分。
切片正文写入前用 jieba 预分词，口径与 ``md_documents_fts`` 完全一致
（复用 ``app.utils.tokenizer.build_index_text``），保证「搜得到」。

表名跟随表前缀配置，与 ``app.db.base.table_name()`` 保持一致。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.config import settings

# revision identifiers, used by Alembic.
revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 表名跟随表前缀配置，与 app.db.base.table_name() 保持一致
AGENT_CHUNKS_TABLE = f"{settings.db_prefix}agent_chunks"
AGENT_EMBEDDINGS_TABLE = f"{settings.db_prefix}agent_embeddings"
AGENT_CHUNKS_FTS_TABLE = f"{settings.db_prefix}agent_chunks_fts"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        AGENT_CHUNKS_TABLE,
        sa.Column("chunk_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("space_id", sa.Integer(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column(
            "heading_path",
            sa.String(length=500),
            nullable=False,
            server_default="",
        ),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source_hash", sa.String(length=64), nullable=False, server_default=""),
        sa.Column(
            "create_time",
            sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "modify_time",
            sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            [f"{settings.db_prefix}documents.document_id"],
            name=op.f("fk_agent_chunks_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("chunk_id", name=op.f("pk_agent_chunks")),
        sa.UniqueConstraint(
            "document_id",
            "ordinal",
            name="uq_agent_chunk_document_ordinal",
        ),
    )
    op.create_index(
        op.f("ix_agent_chunks_document_id"), AGENT_CHUNKS_TABLE, ["document_id"]
    )
    op.create_index(op.f("ix_agent_chunks_space_id"), AGENT_CHUNKS_TABLE, ["space_id"])

    op.create_table(
        AGENT_EMBEDDINGS_TABLE,
        sa.Column("chunk_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("dim", sa.Integer(), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=False),
        sa.Column(
            "create_time",
            sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["chunk_id"],
            [f"{settings.db_prefix}agent_chunks.chunk_id"],
            name=op.f("fk_agent_embeddings_chunk_id_agent_chunks"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("chunk_id", name=op.f("pk_agent_embeddings")),
    )

    # 切片级 FTS5 索引：与 md_documents_fts 并存，互不干扰
    op.execute(
        f"CREATE VIRTUAL TABLE IF NOT EXISTS {AGENT_CHUNKS_FTS_TABLE} USING fts5("
        "chunk_id UNINDEXED, "
        "space_id UNINDEXED, "
        "content, "
        "tokenize='unicode61 remove_diacritics 2'"
        ")"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(f"DROP TABLE IF EXISTS {AGENT_CHUNKS_FTS_TABLE}")
    op.drop_table(AGENT_EMBEDDINGS_TABLE)
    op.drop_table(AGENT_CHUNKS_TABLE)
