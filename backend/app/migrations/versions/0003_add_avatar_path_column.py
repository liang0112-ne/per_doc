"""add avatar file path column

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-28 20:50:00.000000

说明：
头像上传（F15）需要两处存储：

- ``md_members.avatar``：可访问地址（``/api/auth/avatar/{id}``），前端直接用它渲染 ``<img>``
- ``md_members.avatar_path``：物理相对路径，下载接口据此读文件

之所以要分开：存储插件会把落盘文件名随机化（防路径穿越与同名覆盖），
落盘名不可从账号或地址反推，必须单独记录。

存量用户的 ``avatar_path`` 为 NULL —— 表示没有头像，与 ``avatar`` 为 NULL 的语义一致。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.config import settings

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 列名跟随表前缀配置，与 app.db.base.table_name() 保持一致
MEMBERS_TABLE = f"{settings.db_prefix}members"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        MEMBERS_TABLE,
        sa.Column("avatar_path", sa.String(length=2000), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    # SQLite 不支持 DROP COLUMN（3.35 之前），用重建表的方式回滚。
    # 这里用 batch_alter_table 处理：它会在需要时自动走「建新表 + 拷贝」流程。
    with op.batch_alter_table(MEMBERS_TABLE) as batch_op:
        batch_op.drop_column("avatar_path")
