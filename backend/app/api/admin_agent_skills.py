"""Skill 管理接口（后台管理页）。

**接口清单**：

- ``GET    /api/admin/agent/skills``              列出 Skill
- ``POST   /api/admin/agent/skills``              新建用户私有 Skill
- ``GET    /api/admin/agent/skills/{name}``       读取详情（含正文）
- ``PUT    /api/admin/agent/skills/{name}``       修改用户私有 Skill
- ``DELETE /api/admin/agent/skills/{name}``       删除 Skill
- ``POST   /api/admin/agent/skills/install``      从 URL 安装（市场下载）
- ``POST   /api/admin/agent/skills/validate``     只校验不上传

鉴权：全部接口要求「已登录 + 在管理员白名单中」（``require_admin``）；
写操作额外要求 CSRF Token。

**为什么安装要转发给 agent**：落盘在 agent 的 ``skills/`` 目录 ——
**只有 agent 进程有那个目录的写权限**（架构分层 §3.1）。
校验也依赖 agent 侧的 AST 白名单。本模块只做「鉴权 → 转发 → 记审计」。

**规则 A7：保持薄** —— 本模块只做参数解析、鉴权依赖注入、
调用 service、组装响应。业务判断全在 ``agent_skill_service``。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.clients.agent_client import AgentClient
from app.core.deps import get_db, require_admin, require_csrf
from app.core.exceptions import UpstreamError
from app.models.member import Member
from app.schemas.agent_skill import (
    AgentSkillInstallOut,
    AgentSkillInstallRequest,
    AgentSkillListOut,
    AgentSkillOut,
    AgentSkillUpsert,
    AgentSkillValidateOut,
    AgentSkillValidateRequest,
)
from app.services import agent_skill_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/agent/skills", tags=["admin-agent-skills"])


@router.get("", response_model=AgentSkillListOut)
def list_skills(
    db: Session = Depends(get_db),
    admin: Member = Depends(require_admin),
) -> AgentSkillListOut:
    """列出全部 Skill（公共记录 + 该管理员自己的用户 Skill）。

    同时**合并 agent 磁盘上的清单** —— 系统 Skill 的权威源在磁盘，
    数据库里只有审计记录。两边都列出来，后台页才看得到全貌。
    """
    items = agent_skill_service.list_skills(db, account=admin.account)
    items.extend(_disk_skills(db))
    return AgentSkillListOut(items=[AgentSkillOut(**item) for item in items])


@router.post("", response_model=AgentSkillOut)
def create_skill(
    payload: AgentSkillUpsert,
    db: Session = Depends(get_db),
    admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> AgentSkillOut:
    """新建一个用户私有 Skill。

    **立即可用**：正文存在库里，agent 侧在装配对话时按账号拉取，
    不需要重启任何进程。
    """
    result = agent_skill_service.create_user_skill(
        db,
        payload.model_dump(),
        account=admin.account,
    )
    return AgentSkillOut(**result)


@router.get("/{name}", response_model=AgentSkillOut)
def get_skill(
    name: str,
    db: Session = Depends(get_db),
    admin: Member = Depends(require_admin),
) -> AgentSkillOut:
    """读取一个 Skill 的详情（含正文）。"""
    result = agent_skill_service.get_skill(db, name, account=admin.account)
    return AgentSkillOut(**result)


@router.put("/{name}", response_model=AgentSkillOut)
def update_skill(
    name: str,
    payload: AgentSkillUpsert,
    db: Session = Depends(get_db),
    admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> AgentSkillOut:
    """修改一个用户私有 Skill。"""
    result = agent_skill_service.update_user_skill(
        db,
        name,
        payload.model_dump(),
        account=admin.account,
    )
    return AgentSkillOut(**result)


@router.delete("/{name}")
def delete_skill(
    name: str,
    db: Session = Depends(get_db),
    admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> dict[str, object]:
    """删除一个 Skill。

    **用户私有 Skill**：直接删库里的记录。

    **公共 / 市场 Skill**：删审计记录 + 让 agent 删磁盘目录。
    磁盘文件删不掉时**不报错** —— 记录已删，下次 agent 启动扫描时
    自然会与磁盘对齐。
    """
    items = agent_skill_service.list_skills(db, account=admin.account)
    target = next((item for item in items if item["name"] == name), None)
    if target is None:
        # 库里没有 —— 可能只是磁盘上存在（系统自带）
        _remove_from_disk(name)
        return {"success": True, "name": name}

    if target.get("is_user"):
        agent_skill_service.delete_user_skill(db, name, account=admin.account)
    else:
        agent_skill_service.delete_market_skill(db, name)
        _remove_from_disk(name)
    return {"success": True, "name": name}


@router.post("/install", response_model=AgentSkillInstallOut)
def install_skill(
    payload: AgentSkillInstallRequest,
    db: Session = Depends(get_db),
    admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> AgentSkillInstallOut:
    """从 URL 安装一个 Skill（市场下载）。

    **失败不留残留**：校验不通过时 agent 侧不会落盘任何文件。

    **成功后立即可用**：agent 侧装完会刷新进程级注册表，
    不需要重启服务。
    """
    client = AgentClient()
    try:
        outcome = client.install_skill(
            url=payload.url,
            scope=payload.scope,
            replace=payload.replace,
        )
    except UpstreamError:
        logger.warning("调用 agent 安装 skill 失败")
        return AgentSkillInstallOut(
            success=False,
            message="智能体服务暂时不可用，安装未执行",
            issues=[],
        )

    if not outcome.get("success"):
        return AgentSkillInstallOut(
            success=False,
            message=str(outcome.get("message") or "安装失败"),
            issues=_issues(outcome.get("issues")),
        )

    name = str(outcome.get("name") or "")
    scope = str(outcome.get("scope") or payload.scope)
    agent_skill_service.record_market_install(
        db,
        name=name,
        description="",
        scope=scope,
        source_url=payload.url,
    )
    return AgentSkillInstallOut(
        success=True,
        name=name,
        scope=scope,
        message="安装成功，技能已立即可用",
        issues=[],
    )


@router.post("/validate", response_model=AgentSkillValidateOut)
def validate_skill(
    payload: AgentSkillValidateRequest,
    _admin: Member = Depends(require_admin),
) -> AgentSkillValidateOut:
    """只校验不上传（预览用）。

    **不落盘** —— 下载到 agent 内存、校验完就丢弃。
    """
    client = AgentClient()
    try:
        outcome = client.validate_skill(url=payload.url)
    except UpstreamError:
        logger.warning("调用 agent 校验 skill 失败")
        return AgentSkillValidateOut(
            ok=False,
            issues=[{"code": "upstream_unavailable", "message": "智能体服务暂时不可用", "path": ""}],
        )

    return AgentSkillValidateOut(
        ok=bool(outcome.get("ok")),
        name=str(outcome.get("name") or ""),
        description=str(outcome.get("description") or ""),
        allowed_tools=list(outcome.get("allowed_tools") or []),
        file_count=int(outcome.get("file_count") or 0),
        issues=_issues(outcome.get("issues")),
    )


# --------------------------------------------------------------------------
# 辅助
# --------------------------------------------------------------------------


def _disk_skills(db: Session) -> list[dict[str, object]]:
    """取 agent 磁盘上的 Skill 清单。

    **agent 不可达时返回空列表** —— 磁盘清单是「锦上添花」，
    不该因为 agent 服务没启动就让整个管理页打不开。

    Args:
        db: 数据库会话（用于登记系统 Skill 的记录）。

    Returns:
        Skill 列表。
    """
    client = AgentClient()
    try:
        items = client.list_skills()
    except UpstreamError:
        logger.warning("获取 agent 磁盘 skill 清单失败")
        return []

    result: list[dict[str, object]] = []
    for item in items:
        name = str(item.get("name") or "")
        if not name:
            continue
        scope = str(item.get("scope") or "common")
        description = str(item.get("description") or "")
        try:
            agent_skill_service.register_builtin(
                db,
                name=name,
                description=description,
                scope=scope,
            )
        except Exception:  # noqa: BLE001 - 登记失败不该阻断列表
            logger.warning("登记系统 skill 记录失败 (name=%s)", name)
        result.append(
            {
                "name": name,
                "description": description,
                "version": "1.0.0",
                "scope": scope,
                "source": "builtin",
                "source_url": "",
                "allowed_tools": [],
                "is_user": False,
                "has_body": True,
            }
        )
    return result


def _remove_from_disk(name: str) -> None:
    """让 agent 侧删除磁盘上的 Skill 目录。

    **失败不抛错**：记录已删，下次 agent 启动扫描时会与磁盘对齐。

    Args:
        name: Skill 名。
    """
    AgentClient().delete_skill(name)


def _issues(raw: object) -> list[dict[str, str]]:
    """归一化问题列表。

    Args:
        raw: agent 侧返回的问题列表。

    Returns:
        问题字典列表。
    """
    if not isinstance(raw, list):
        return []
    result: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        result.append(
            {
                "code": str(item.get("code") or ""),
                "message": str(item.get("message") or ""),
                "path": str(item.get("path") or ""),
            }
        )
    return result


__all__ = ["router"]
