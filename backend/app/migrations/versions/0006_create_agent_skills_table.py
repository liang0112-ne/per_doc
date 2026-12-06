"""create agent skills table

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-03 15:10:00.000000

说明：
M3.5「Skills 管理页与市场安装」新增一张表 ``md_agent_skills``。

**一张表装两种东西**（决策见 ``AGENT_REBUILD_PLAN.md`` §3.6.9）：

- ``account IS NULL`` —— 公共记录：系统自带 Skill 与市场安装记录。
  内容的**权威源在磁盘**（``agent/skills/``），本表只做审计与后台可见性；
- ``account IS NOT NULL`` —— 用户私有 Skill：内容的**权威源在本表**，
  支持在线编辑，按账号隔离。

**为什么不用一条 UNIQUE(account, scope, name) 就够了**：
SQLite 中 ``NULL`` 之间互不相等，因此该约束**拦不住**两条
``account IS NULL`` 的同名公共记录 —— 那正是「装了两个同名市场 Skill」
的场景，必须拦下。所以这里额外建了两条**部分唯一索引**
（``sqlite_where``）分别约束公共记录与用户记录。

``downgrade()`` 直接删表：公共记录可由磁盘重建，用户记录丢失不可恢复，
但它们本就是「运行时数据」，迁移回滚属于显式的人工操作。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.config import settings

# revision identifiers, used by Alembic.
revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 表名跟随表前缀配置，与 app.db.base.table_name() 保持一致
AGENT_SKILLS_TABLE = f"{settings.db_prefix}agent_skills"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        AGENT_SKILLS_TABLE,
        sa.Column("skill_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("account", sa.String(length=100), nullable=True),
        sa.Column("scope", sa.String(length=50), nullable=False, server_default="common"),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column(
            "description",
            sa.String(length=1024),
            nullable=False,
            server_default="",
        ),
        sa.Column(
            "version",
            sa.String(length=50),
            nullable=False,
            server_default="1.0.0",
        ),
        sa.Column("allowed_tools", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "content_hash",
            sa.String(length=64),
            nullable=False,
            server_default="",
        ),
        sa.Column(
            "source",
            sa.String(length=50),
            nullable=False,
            server_default="builtin",
        ),
        sa.Column("source_url", sa.String(length=500), nullable=True),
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
            nullable=True,
        ),
        sa.PrimaryKeyConstraint("skill_id", name=op.f("pk_agent_skills")),
        sa.UniqueConstraint(
            "account",
            "scope",
            "name",
            name="uq_agent_skills_account_scope_name",
        ),
    )
    op.create_index(op.f("ix_agent_skills_account"), AGENT_SKILLS_TABLE, ["account"])

    # 部分唯一索引：分别约束「公共记录」与「用户记录」的名字唯一性。
    # 用 sqlite_where 而不是普通 UNIQUE —— 否则 NULL 之间互不相等，
    # 拦不住两条同名的公共记录。
    op.create_index(
        "uq_agent_skills_public_name",
        AGENT_SKILLS_TABLE,
        ["scope", "name"],
        unique=True,
        sqlite_where=sa.text("account IS NULL"),
    )
    op.create_index(
        "uq_agent_skills_user_name",
        AGENT_SKILLS_TABLE,
        ["account", "scope", "name"],
        unique=True,
        sqlite_where=sa.text("account IS NOT NULL"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("uq_agent_skills_user_name", table_name=AGENT_SKILLS_TABLE)
    op.drop_index("uq_agent_skills_public_name", table_name=AGENT_SKILLS_TABLE)
    op.drop_index(op.f("ix_agent_skills_account"), table_name=AGENT_SKILLS_TABLE)
    op.drop_table(AGENT_SKILLS_TABLE)
