"""智能体配置档案表（KV + JSON）。

与 ``md_options`` 的区别（决策见 ``AGENT_REBUILD_PLAN.md`` §4.2）：

- ``md_options`` 是**扁平 KV**，只适合「一个键一个值」的站点级配置；
- 模型档案是**列表结构**（多档案、每档案 8+ 字段、含加密后的 API Key），
  塞进 ``md_options`` 的单个字符串会失去字段级校验、无法索引，
  后台页面读起来也别扭。

因此这里单独建表：``setting_key`` 是分组名，``setting_value`` 存 JSON。

**为什么配置要落库**：模型配置必须**免重启生效**（规则 A12）——
后台改完 URL/Key，下一次 agent 拉取即用新值，无需重启任何进程。
这要求配置源在进程之外，数据库是唯一合适的选择。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, table_name


class AgentSetting(Base):
    """一条智能体配置分组。

    Attributes:
        setting_id: 自增主键。
        setting_key: 分组键名（如 ``model_profiles`` / ``retrieval`` / ``agent``）。
        setting_value: 分组内容的 JSON 文本。
        is_public: 是否允许匿名读取；模型配置等一律为 0。
        create_time: 创建时间。
        modify_time: 最后修改时间。
    """

    __tablename__ = table_name("agent_settings")

    setting_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    setting_key: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    setting_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_public: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    create_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    modify_time: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, server_default=func.now(), onupdate=func.now()
    )


__all__ = ["AgentSetting"]
