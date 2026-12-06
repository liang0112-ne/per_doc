"""智能体内部通道接口（agent 服务 → per_doc）。

**接口清单**：
- ``POST /api/internal/agent/usage`` 上报一轮对话的 token 用量 → 写 ``md_logs``
- ``POST /api/internal/agent/write`` 执行写操作（新建 / 更新 / 追加文档）
- ``POST /api/internal/agent/config`` 下发智能体配置快照（模型档案等）
- ``POST /api/internal/agent/skills`` 下发某账号的用户私有 Skill

**鉴权**：共享密钥（``X-Agent-Token``），与 agent 侧同一份配置。
**不放宽到用户侧接口** —— 用户侧（``/api/*``）一律走 session / CSRF。

**为什么单独一个 router 而不是挂在 admin 下**：
这是**服务对服务**的接口，不是后台管理功能。
挂在 ``/api/admin`` 下会让人误以为它是「管理员能调的接口」，
而它恰恰**只有 agent 服务能调**。独立前缀让边界一眼可见。

**写操作为什么也走这里**（规则 A6）：
agent 的写必须落在 per_doc 自己的事务与审计里 ——
权限判定与事务边界只有一处实现，agent 不自行裁决。

**注意**：本模块**不挂** ``AuditLoggingMiddleware`` 的自动记录 ——
用量上报与写操作本身就是审计记录，再自动记一条就是重复。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.agent_auth import verify_agent_token
from app.core.deps import get_db
from app.schemas.agent import AgentUsageReport, AgentUsageReportOut
from app.schemas.agent_settings import AgentInternalConfigOut
from app.schemas.agent_skill import AgentInternalSkillsOut, AgentInternalSkillsRequest
from app.schemas.agent_write import AgentWriteOut, AgentWriteRequest
from app.services import (
    agent_service,
    agent_settings_service,
    agent_skill_service,
    agent_write_service,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/internal/agent", tags=["agent-internal"])


@router.post("/usage", response_model=AgentUsageReportOut)
def report_usage(
    payload: AgentUsageReport,
    db: Session = Depends(get_db),
    _: str = Depends(verify_agent_token),
) -> AgentUsageReportOut:
    """上报一轮对话的 token 用量。

    只落明细，不做聚合 —— 后续统计用 SQL 聚合即可。
    """
    log_id = agent_service.record_usage(db, payload)
    if log_id is None:
        return AgentUsageReportOut(success=False, log_id=None)
    return AgentUsageReportOut(success=True, log_id=log_id)


@router.post("/write", response_model=AgentWriteOut)
def perform_write(
    request: Request,
    payload: AgentWriteRequest,
    db: Session = Depends(get_db),
    _: str = Depends(verify_agent_token),
) -> AgentWriteOut:
    """执行一次写操作。

    Args:
        request: 当前请求（保留给未来的审计用途）。
        payload: 写操作请求。
        db: 数据库会话。
        _: 服务间鉴权。

    Returns:
        写入结果。

    Raises:
        ValidationError: 请求非法。
        NotFoundError: 目标不存在。
        PermissionError: 账号无权写入。
    """
    result = agent_write_service.perform_write(db, payload)
    return AgentWriteOut(**result)


@router.post("/config", response_model=AgentInternalConfigOut)
def fetch_config(
    db: Session = Depends(get_db),
    _: str = Depends(verify_agent_token),
) -> AgentInternalConfigOut:
    """下发智能体配置快照（模型档案 + 各分组配置）。

    **含明文 API Key** —— 只允许经内部通道（共享密钥鉴权）调用（规则 A13）。
    agent 服务拿到后在内存中短暂持有，不落盘、不进日志。

    **为什么 agent 拉取而不是 per_doc 推送**：见 ``AGENT_REBUILD_PLAN.md`` §5.2 ——
    Key 只在一条链路（agent → per_doc）上传输，per_doc 不必向 agent 广播明文，
    且 agent 重启后能自动拿到最新配置，不依赖 per_doc 感知 agent 的生死。

    **版本号**：内容变化才会变；agent 侧比较版本号即可判断是否需要重建模型实例。
    """
    return AgentInternalConfigOut(**agent_settings_service.export_config(db))


@router.post("/skills", response_model=AgentInternalSkillsOut)
def fetch_user_skills(
    payload: AgentInternalSkillsRequest,
    db: Session = Depends(get_db),
    _: str = Depends(verify_agent_token),
) -> AgentInternalSkillsOut:
    """下发某账号的用户私有 Skill。

    **为什么按账号取**：用户私有 Skill 是**账号隔离**的（方案 §3.6.5）。
    agent 侧在装配对话时按本次请求的账号拉取 ——
    拉不到就当「没有用户 Skill」，绝不退化成「不限制」。

    **只返回该账号自己的**：通道本身不判断「能不能看别人的」，
    那是调用方的责任；而调用方（agent）传的账号来自 per_doc 认定的调用者。

    Args:
        payload: 请求（含账号）。
        db: 数据库会话。
        _: 服务间鉴权。

    Returns:
        Skill 列表（含正文）。
    """
    skills = agent_skill_service.list_user_skills_for_account(db, payload.account)
    return AgentInternalSkillsOut(skills=skills)


__all__ = ["router"]
