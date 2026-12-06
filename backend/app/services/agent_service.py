"""智能体 token 用量的落库逻辑。

**职责边界**：把 agent 上报的用量写成一条 ``md_logs`` 明细记录。
只做「落明细」，**不做聚合报表**（已确认，见 AGENT_PLAN D12）——
后续要按用户 / 智能体汇总时，用 SQL 聚合即可，不影响已有数据的完整性。

**为什么写 ``md_logs`` 而不是 agent 自己的库**：
1. ``md_logs`` 是 per_doc 既有的统一审计表，后台「操作日志」Tab 可直接查看；
2. 保持审计数据**单源**，避免两个库各记一半；
3. token 用量本质是「一次操作的成本」，与写操作审计同源合理。

**为什么 action 固定为 ``agent_chat``**：后台按 action 过滤日志，
固定值让「智能体对话」这一类记录能被统一筛出来。

**为什么 user_id 记 0**：这条记录的主体是 **agent 服务**，不是某个用户。
账号信息放在 ``detail`` 里（``account`` 字段）供审计追溯，
不占用 ``user_id`` —— 那样会让「按用户筛选日志」出现一批幽灵记录。
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.schemas.agent import AgentUsageReport
from app.services.log_service import write_log

logger = logging.getLogger(__name__)

# 用量记录在 md_logs 里的 action 名
ACTION_AGENT_CHAT = "agent_chat"

# 未知操作者的 user_id —— 与 log_service 的约定一致（0 表示未知）
UNKNOWN_USER_ID = 0


def record_usage(db: Session, report: AgentUsageReport) -> int | None:
    """把一次 token 用量写成审计明细。

    日志写入失败不得影响调用方（agent 服务不该因为审计失败而报错），
    因此异常只记录日志并返回 ``None``。

    Args:
        db: 数据库会话。
        report: 上报的用量数据。

    Returns:
        新建日志的 id；写入失败时返回 ``None``。
    """
    log = write_log(
        db,
        user_id=UNKNOWN_USER_ID,
        username=report.account or None,
        action=ACTION_AGENT_CHAT,
        detail=report.to_detail(),
        ip=None,
    )
    if log is None:
        logger.warning("token 用量落库失败（agent=%s）", report.agent)
        return None
    return log.log_id


__all__ = ["ACTION_AGENT_CHAT", "UNKNOWN_USER_ID", "record_usage"]
