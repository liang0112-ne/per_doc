"""create agent settings table

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-03 11:10:00.000000

说明：
M1「模型配置中枢」新增 ``md_agent_settings`` 表 —— 模型档案与其它智能体分组配置。

结构刻意做成「KV + JSON」而不是「一行一档案」：
- 档案是**列表结构**（多档案、每档案 8+ 字段、含加密后的 Key），
  按 JSON 整体存取比拆成多张表更简单，后台页面读写也只需一次往返；
- 分组键（``setting_key``）预留了检索、记忆、沙箱等后续分组，
  新增分组不需要改表结构（只加迁移）。

表名跟随表前缀配置，与 ``app.db.base.table_name()`` 保持一致。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.config import settings

# revision identifiers, used by Alembic.
revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 表名跟随表前缀配置，与 app.db.base.table_name() 保持一致
AGENT_SETTINGS_TABLE = f"{settings.db_prefix}agent_settings"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        AGENT_SETTINGS_TABLE,
        sa.Column("setting_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("setting_key", sa.String(length=100), nullable=False),
        sa.Column("setting_value", sa.Text(), nullable=True),
        sa.Column("is_public", sa.Integer(), nullable=False, server_default="0"),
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
        sa.PrimaryKeyConstraint("setting_id", name=op.f("pk_agent_settings")),
        sa.UniqueConstraint("setting_key", name=op.f("uq_agent_settings_setting_key")),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table(AGENT_SETTINGS_TABLE)
