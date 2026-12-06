"""后台智能体配置接口。

只做「参数解析 → 校验 → 调 service → 组装响应」，
ORM 查询与事务边界都在 ``app.services.agent_settings_service`` 中。

接口清单：
- ``GET    /api/admin/agent/profiles``            模型档案列表（Key 脱敏）
- ``PUT    /api/admin/agent/profiles``            保存模型档案（新增 / 更新）
- ``DELETE /api/admin/agent/profiles/{id}``       删除模型档案
- ``POST   /api/admin/agent/profiles/{id}/test``  连通性测试
- ``POST   /api/admin/agent/profiles/test``       连通性测试（用未保存的档案）
- ``GET    /api/admin/agent/settings``            其它分组配置
- ``PUT    /api/admin/agent/settings``            保存其它分组配置

鉴权：全部接口要求「已登录 + 在管理员白名单中」（``require_admin``）；
写操作额外要求 CSRF Token。

**为什么不复用 ``/api/admin/options``**：``md_options`` 是扁平 KV，
只适合单值配置；模型档案是列表结构且含加密 Key，塞进去会失去字段级校验
（决策见 ``AGENT_REBUILD_PLAN.md`` §4.2）。

**为什么 Key 不回显**：读接口只返回 ``sk-****abcd`` 形态的脱敏值，
写接口不回显 Key（规则 A13）。
"""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_admin, require_csrf
from app.core.exceptions import ValidationError
from app.models.member import Member
from app.schemas.agent_settings import (
    AgentProfileListOut,
    AgentProfileOut,
    AgentProfileTestOut,
    AgentProfileTestRequest,
    AgentProfileUpsert,
    AgentSettingsGroupOut,
    AgentSettingsOut,
    AgentSettingsUpdate,
)
from app.services import agent_settings_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/agent", tags=["admin-agent"])

# 连通性测试的探测提示语 —— 越短越快，越少 token 越省钱
_TEST_PROMPT = "ping"
# 连通性测试的超时（秒）：比档案本身的超时更短，避免后台页面长时间挂起
_TEST_TIMEOUT = 15.0


@router.get("/profiles", response_model=AgentProfileListOut)
def list_profiles(
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
) -> AgentProfileListOut:
    """读取模型档案列表（API Key 已脱敏）。"""
    items = agent_settings_service.list_profiles(db)
    return AgentProfileListOut(items=[AgentProfileOut(**item) for item in items])


@router.put("/profiles", response_model=AgentProfileOut)
def save_profile(
    payload: AgentProfileUpsert,
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> AgentProfileOut:
    """保存模型档案（新增或更新）。

    ``api_key`` 传 ``None`` 或脱敏值表示「不修改现有 Key」。
    """
    result = agent_settings_service.upsert_profile(db, payload.model_dump())
    return AgentProfileOut(**result)


@router.delete("/profiles/{profile_id}")
def delete_profile(
    profile_id: str,
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> dict[str, object]:
    """删除模型档案。"""
    agent_settings_service.delete_profile(db, profile_id)
    return {"success": True, "profile_id": profile_id}


@router.post("/profiles/test", response_model=AgentProfileTestOut)
def test_profile_draft(
    payload: AgentProfileTestRequest,
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
) -> AgentProfileTestOut:
    """用**尚未保存**的档案做连通性测试。

    供「填完先试一下」的场景使用 —— 不落库，不影响现有配置。
    """
    if payload.profile is None:
        raise ValidationError("请提供待测试的模型档案")
    return _probe(payload.profile.model_dump())


@router.post("/profiles/{profile_id}/test", response_model=AgentProfileTestOut)
def test_profile(
    profile_id: str,
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
) -> AgentProfileTestOut:
    """测试已保存的档案的连通性。

    **免 CSRF**：这是一次只读的外呼探测，不改动任何状态。
    """
    profile = agent_settings_service.get_profile(db, profile_id)
    return _probe(profile)


@router.get("/settings", response_model=AgentSettingsGroupOut)
def read_settings(
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
) -> AgentSettingsGroupOut:
    """读取全部非模型档案分组配置。"""
    groups: dict[str, dict[str, Any]] = {}
    for spec in agent_settings_service.GROUP_SPECS:
        groups[spec.name] = agent_settings_service.get_group_values(db, spec.name)
    return AgentSettingsGroupOut(groups=groups)


@router.put("/settings", response_model=AgentSettingsOut)
def update_settings(
    payload: AgentSettingsUpdate,
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> AgentSettingsOut:
    """保存某个分组的配置。

    只接受该分组声明过的键；未知键一律拒绝，避免污染配置表。
    """
    values = agent_settings_service.update_group_values(db, payload.group, payload.values)
    return AgentSettingsOut(group=payload.group, values=values)


def _probe(profile: dict[str, Any]) -> AgentProfileTestOut:
    """对模型端点发一次最小对话，返回连通性与延迟。

    **为什么用最小提示**：连通性测试的诉求是「端点通不通、Key 对不对」，
    用一句 ``ping`` 足够，且把成本与延迟压到最低。

    Args:
        profile: 档案字典（含明文 ``api_key``）。

    Returns:
        测试结果；失败时 ``message`` 给出可读的原因。
    """
    base_url = str(profile.get("base_url", "")).rstrip("/")
    api_key = str(profile.get("api_key", ""))
    model = str(profile.get("model", ""))
    if not base_url or not model:
        return AgentProfileTestOut(success=False, message="端点地址或模型名为空")
    if not api_key:
        return AgentProfileTestOut(success=False, message="尚未配置 API Key")

    url = f"{base_url}/chat/completions"
    body = {
        "model": model,
        "messages": [{"role": "user", "content": _TEST_PROMPT}],
        "max_tokens": 8,
        "temperature": 0,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    started = time.monotonic()
    try:
        with httpx.Client(timeout=_TEST_TIMEOUT) as client:
            response = client.post(url, json=body, headers=headers)
    except httpx.HTTPError as exc:
        # 不把异常原文返回给前端 —— 它含上游地址与内部细节
        logger.warning("模型端点连通性测试失败：%s", type(exc).__name__)
        return AgentProfileTestOut(
            success=False,
            message=f"无法连接端点（{type(exc).__name__}）",
        )
    elapsed_ms = int((time.monotonic() - started) * 1000)

    if response.status_code >= 400:
        logger.warning("模型端点返回异常状态 %s", response.status_code)
        return AgentProfileTestOut(
            success=False,
            latency_ms=elapsed_ms,
            message=_explain(response.status_code),
        )
    try:
        payload = response.json()
    except ValueError:
        return AgentProfileTestOut(
            success=False,
            latency_ms=elapsed_ms,
            message="端点返回了无法解析的响应",
        )
    returned_model = str(payload.get("model", "")) if isinstance(payload, dict) else ""
    return AgentProfileTestOut(
        success=True,
        latency_ms=elapsed_ms,
        message="连通正常",
        model=returned_model or model,
    )


def _explain(status_code: int) -> str:
    """把状态码翻译成可读的失败原因。"""
    if status_code in (401, 403):
        return "鉴权失败：API Key 无效或无权限"
    if status_code == 404:
        return "端点不存在：请检查 Base URL 与模型名"
    if status_code == 429:
        return "触发限流：请稍后重试或检查账户额度"
    if status_code >= 500:
        return "端点返回服务端错误"
    return f"端点拒绝了请求（HTTP {status_code}）"


__all__ = ["router"]
