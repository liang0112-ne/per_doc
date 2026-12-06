"""Skill 数据表：市场安装记录 + 用户私有 Skill。

**为什么一张表装两种东西**（决策见 ``AGENT_REBUILD_PLAN.md`` §3.6.9）：

| kind | ``account`` | ``body`` | 内容的权威源 | 用途 |
|---|---|---|---|---|
| ``market`` / ``builtin`` | ``NULL`` | 空 | **磁盘**（``agent/skills/``） | 审计 + 后台可见 |
| ``user`` | 账号 | **有** | **本表** | 在线编辑、按账号隔离 |

**为什么系统 Skill 存目录、用户 Skill 存库**：

- 系统 Skill 随代码走版本管理 —— 可 review、可回滚、可 diff；
- 用户 Skill 是**运行时数据**，随时可能被改或删，且需要**按账号隔离**
  与**在线编辑** —— 存库天然满足。

**为什么不建两张表**：两类 Skill 的**查询方式完全一致**
（都要「列出 / 详情 / 改名 / 删除」），字段也高度重合
（name / description / scope / allowed_tools）。合成一张后
后台列表页只需一个查询，业务规则集中在 service 层一处。

**``scope`` 的取值**（对应方案 §3.6.5 的三级可见性）：

- ``common`` —— 公共池，所有智能体可引用；
- ``<agent_name>`` —— 某个智能体私有；
- ``user`` —— 用户私有（此时 ``account`` 必填）。

**唯一约束的坑**：SQLite 里 ``NULL`` 之间互不相等，
所以 ``UNIQUE(account, scope, name)`` **拦不住**两条 ``account IS NULL``
的同名记录。因此这里用**两条部分唯一索引**分别约束
「公共记录」与「用户记录」（见 ``__table_args__``）。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, table_name

# 公共池的 scope 取值
SCOPE_COMMON = "common"

# 用户私有 Skill 的 scope 取值
SCOPE_USER = "user"

# 来源类型
SOURCE_BUILTIN = "builtin"
SOURCE_MARKET = "market"
SOURCE_USER = "user"


class AgentSkill(Base):
    """一条 Skill 记录（市场安装记录或用户私有 Skill）。

    Attributes:
        skill_id: 自增主键。
        account: 归属账号；``NULL`` 表示公共记录（系统 Skill / 市场安装）。
        scope: 可见范围（``common`` / ``user`` / 智能体名）。
        name: Skill 名（与目录同名，小写字母 / 数字 / 连字符）。
        description: 描述（模型判断相关性的唯一依据）。
        version: 版本号。
        allowed_tools: 声明允许使用的工具名（JSON 数组文本）。
        body: ``SKILL.md`` 正文（不含 frontmatter）；系统 Skill 为空。
        content_hash: 正文的 sha256（用户 Skill 有效；系统 Skill 为安装时的快照）。
        source: 来源（``builtin`` / ``market`` / ``user``）。
        source_url: 市场下载来源（便于审计与更新）。
        create_time: 创建时间。
        modify_time: 最后修改时间。
    """

    __tablename__ = table_name("agent_skills")
    __table_args__ = (
        # 公共记录：同一 scope 下名字唯一（account IS NULL）
        Index(
            "uq_agent_skills_public_name",
            "scope",
            "name",
            unique=True,
            sqlite_where=text("account IS NULL"),
        ),
        # 用户记录：同一账号 + scope 下名字唯一（account IS NOT NULL）
        Index(
            "uq_agent_skills_user_name",
            "account",
            "scope",
            "name",
            unique=True,
            sqlite_where=text("account IS NOT NULL"),
        ),
        UniqueConstraint("account", "scope", "name", name="uq_agent_skills_account_scope_name"),
    )

    skill_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    scope: Mapped[str] = mapped_column(String(50), nullable=False, default=SCOPE_COMMON)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(String(1024), nullable=False, default="", server_default="")
    version: Mapped[str] = mapped_column(String(50), nullable=False, default="1.0.0", server_default="1.0.0")
    allowed_tools: Mapped[str] = mapped_column(Text, nullable=False, default="[]", server_default="[]")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    source: Mapped[str] = mapped_column(String(50), nullable=False, default=SOURCE_BUILTIN)
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    create_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    modify_time: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, server_default=func.now(), onupdate=func.now()
    )


__all__ = [
    "SCOPE_COMMON",
    "SCOPE_USER",
    "SOURCE_BUILTIN",
    "SOURCE_MARKET",
    "SOURCE_USER",
    "AgentSkill",
]
