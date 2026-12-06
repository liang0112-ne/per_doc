"""Skill 管理接口（per_doc 后台 → agent）。

**接口清单**：

- ``GET  /agent/skills`` —— 列出磁盘上的 Skill（含 L1 目录）
- ``POST /agent/skills/install`` —— 从 URL 安装（市场下载）
- ``POST /agent/skills/validate`` —— 只校验不上传（预览用）

**鉴权**：共享密钥（规则 A5）。

**为什么这些接口在 agent 侧而不是 per_doc 侧**：

- 落盘在 agent 的 ``skills/`` 目录 —— **agent 进程才有那个目录的写权限**；
- 校验依赖 agent 侧的 ``ast_guard``（规则 A9 的同一套白名单）；
- per_doc 侧**不直连文件系统**（架构分层 §3.1），让它去写 agent 的目录会破坏边界。

per_doc 侧只做「鉴权 + 转发 + 记录审计」。

**「装完立即可用」**：安装完成后本模块会**重新扫描 skills 目录**
并刷新进程级注册表 —— 不需要重启 agent 服务。
这是 M3.5 的核心验收点（方案 §8.2）。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.auth import verify_service_token
from app.core.config import settings
from app.core.exceptions import AgentError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent/skills", tags=["agent-skills"])


class SkillInstallRequest(BaseModel):
    """安装请求。

    Attributes:
        url: 下载地址（http/https）。
        scope: 安装到的 scope（``common`` 或智能体名）。
        replace: 目标已存在时是否覆盖。
    """

    url: str = Field(min_length=1, max_length=1000)
    scope: str = Field(default="common", max_length=64)
    replace: bool = False


class SkillValidateRequest(BaseModel):
    """只校验不上传的请求。

    Attributes:
        url: 下载地址。
    """

    url: str = Field(min_length=1, max_length=1000)


class SkillValidateOut(BaseModel):
    """校验结果。

    Attributes:
        ok: 是否通过校验。
        name: 技能名。
        description: 描述。
        allowed_tools: 声明的工具白名单。
        file_count: 文件数。
        issues: 问题列表。
    """

    ok: bool = False
    name: str = ""
    description: str = ""
    allowed_tools: list[str] = Field(default_factory=list)
    file_count: int = 0
    issues: list[dict[str, str]] = Field(default_factory=list)


class SkillInstallOut(BaseModel):
    """安装结果。

    Attributes:
        success: 是否成功。
        name: 技能名。
        scope: 安装到的 scope。
        message: 面向人的说明。
        issues: 问题列表。
    """

    success: bool = False
    name: str = ""
    scope: str = ""
    message: str = ""
    issues: list[dict[str, str]] = Field(default_factory=list)


class SkillListOut(BaseModel):
    """Skill 清单响应。

    Attributes:
        skills: 技能元数据列表。
    """

    skills: list[dict[str, str]] = Field(default_factory=list)


class SkillNotifyRequest(BaseModel):
    """Skill 变更通知。

    Attributes:
        account: 账号 —— 该账号的用户 Skill 缓存需要失效。
    """

    account: str = Field(default="guest", min_length=1, max_length=64)


class SkillNotifyOut(BaseModel):
    """Skill 变更通知的响应。

    Attributes:
        success: 是否已受理。
        account: 受影响的账号。
    """

    success: bool = True
    account: str = ""


@router.get("", response_model=SkillListOut)
def list_skills(_: str = Depends(verify_service_token)) -> SkillListOut:
    """列出磁盘上的全部 Skill（含 scope）。

    Returns:
        技能清单。
    """
    from app.skills.registry import registry

    return SkillListOut(
        skills=[
            {
                "name": manifest.name,
                "description": manifest.description,
                "scope": manifest.scope,
                "version": "",
            }
            for manifest in registry.manifests()
        ]
    )


@router.post("/install", response_model=SkillInstallOut)
def install_skill(
    payload: SkillInstallRequest,
    _: str = Depends(verify_service_token),
) -> SkillInstallOut:
    """从 URL 安装一个 Skill。

    Args:
        payload: 安装请求。
        _: 服务间鉴权。

    Returns:
        安装结果。

    Raises:
        AgentError: 安装失败（校验不通过等）。
    """
    from app.skills.installer import UrlSkillInstaller

    installer = UrlSkillInstaller(Path(settings.skills_path))
    outcome = installer.install(payload.url, scope=payload.scope, replace=payload.replace)

    if not outcome.success:
        return SkillInstallOut(
            success=False,
            message=outcome.message,
            issues=[
                {"code": item.code, "message": item.message, "path": item.path}
                for item in outcome.issues
            ],
        )

    # 装完立即生效：重新扫描并刷新进程级注册表
    refresh_registry()
    return SkillInstallOut(
        success=True,
        name=outcome.name,
        scope=outcome.scope,
        message="安装成功，技能已立即可用",
        issues=[],
    )


@router.post("/validate", response_model=SkillValidateOut)
def validate_skill(
    payload: SkillValidateRequest,
    _: str = Depends(verify_service_token),
) -> SkillValidateOut:
    """只校验不上传（预览用）。

    **不落盘** —— 下载到内存、校验完就丢弃。

    Args:
        payload: 校验请求。
        _: 服务间鉴权。

    Returns:
        校验结果。
    """
    from app.skills.installer import UrlSkillInstaller

    installer = UrlSkillInstaller(Path(settings.skills_path))
    result = installer.inspect(payload.url)
    summary = result.summary()
    return SkillValidateOut(
        ok=bool(summary["ok"]),
        name=str(summary["name"]),
        description=str(summary["description"]),
        allowed_tools=list(summary["allowed_tools"]),
        file_count=int(summary["file_count"]),
        issues=list(summary["issues"]),
    )


@router.delete("/{name}")
def delete_skill(
    name: str,
    _: str = Depends(verify_service_token),
) -> dict[str, Any]:
    """删除磁盘上的一个 Skill。

    **只删磁盘目录** —— 数据库里的审计记录由 per_doc 侧删除
    （记录与文件是两处，分开管才不会一边失败卡住另一边）。

    **为什么删完要刷新注册表**：不刷新的话，进程级注册表里还留着
    已删的 Skill，模型仍能读到它的正文。

    Args:
        name: Skill 名。
        _: 服务间鉴权。

    Returns:
        删除结果。

    Raises:
        AgentError: Skill 不存在或删除失败。
    """
    target = _find_skill_dir(name)
    if target is None:
        raise AgentError(f"Skill「{name}」不存在")

    try:
        _remove_tree(target)
    except OSError as exc:
        logger.warning("删除 skill 目录失败 (name=%s)：%s", name, type(exc).__name__)
        raise AgentError("删除 Skill 目录失败") from exc

    refresh_registry()
    logger.info("Skill 已删除 (name=%s)", name)
    return {"success": True, "name": name}


@router.post("/notify", response_model=SkillNotifyOut)
def notify_skill_changed(
    payload: SkillNotifyRequest,
    _: str = Depends(verify_service_token),
) -> SkillNotifyOut:
    """通知 agent 侧：某个账号的 Skill 变了。

    **为什么需要这条通知**：用户私有 Skill 存在 per_doc 库里，
    agent 侧有 TTL 缓存。没有通知的话，用户写完 Skill 后要等
    TTL 过期（最多 30 秒）才能在对话里用上它。

    有了这条通知，**保存后立即可用** —— 这是 M3.5 的核心验收点。

    Args:
        payload: 通知内容。
        _: 服务间鉴权。

    Returns:
        通知结果。
    """
    account = str(payload.account or "").strip() or "guest"

    from app.services import get_runtime_service

    service = get_runtime_service()
    provider = service.user_skills
    if provider is not None:
        provider.invalidate(account)
        logger.info("用户 Skill 缓存已失效 (account=%s)", account)

    return SkillNotifyOut(success=True, account=account)


def refresh_registry() -> None:
    """重新扫描 skills 目录并刷新进程级注册表。

    **为什么需要**：Skill 装到磁盘后，进程级注册表里还是旧的清单。
    刷新一次即可让新 Skill 立即可用 —— 不需要重启 agent 服务。

    **失败不抛错**：刷新失败只影响「新 Skill 何时可见」，
    不该让安装操作整体失败。
    """
    from app.skills.loader import SkillLoader
    from app.skills.registry import registry

    try:
        registry.loader = SkillLoader(Path(settings.skills_path))
        report = registry.load()
        logger.info("Skills 注册表已刷新：%d 个可用", len(report.manifests))
    except Exception:  # noqa: BLE001 - 刷新失败不影响已完成的安装
        logger.warning("刷新 Skills 注册表失败，新技能可能需要重启服务后可见")


def _find_skill_dir(name: str) -> Path | None:
    """在 skills 根目录下定位一个 Skill 目录。

    **只按目录名查找，不接受路径分隔符** —— 否则 ``../../etc`` 这类
    名字就能让删除操作跑到 skills 目录之外。

    Args:
        name: Skill 名。

    Returns:
        目录路径；不存在时返回 ``None``。
    """
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        return None
    root = Path(settings.skills_path)
    if not root.is_dir():
        return None
    for scope_dir in sorted(root.iterdir()):
        if not scope_dir.is_dir():
            continue
        candidate = scope_dir / name
        if candidate.is_dir():
            return candidate
        # 旧布局：skill 直接躺在根目录下
        if scope_dir.name == name:
            return scope_dir
    return None


def _remove_tree(path: Path) -> None:
    """删除一个目录树。

    Args:
        path: 目标目录。
    """
    import shutil

    shutil.rmtree(path, ignore_errors=True)


__all__ = [
    "SkillInstallOut",
    "SkillInstallRequest",
    "SkillListOut",
    "SkillNotifyOut",
    "SkillNotifyRequest",
    "SkillValidateOut",
    "SkillValidateRequest",
    "refresh_registry",
    "router",
]
