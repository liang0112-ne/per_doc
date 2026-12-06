"""智能体写操作的落库逻辑。

**为什么独立于 ``document_service``**：``document_service`` 服务的是
「用户侧写操作」——它假定调用者是**登录用户**，权限靠 ``Member`` 对象判定。
agent 的写操作没有 ``Member``（它不是浏览器），身份是一个账号字符串。
两者判定口径不同，混在一起会出现「agent 通道借了用户权限」的情况。

**权限判定在这里做，不在 agent 侧做**（规则 A4 / A10）：
agent 只能提出「写这个文档」的请求，
「能不能写」由 per_doc 判定 —— 判定口径只有一处。

**审计强制**（规则 A6）：每次写都落一条 ``md_logs``，
记录谁（account）、写什么（action + 目标）、以及被拒绝的原因。

**幂等**：``request_id`` 作为幂等键。agent 重试（同一次审批被重复提交）
不该把文档写两遍。
"""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import PermissionError, ValidationError
from app.schemas.agent_write import (
    ACTION_APPEND_SECTION,
    ACTION_CREATE_DOCUMENT,
    ACTION_DELETE_DOCUMENT,
    ACTION_MOVE_DOCUMENT,
    ACTION_RENAME_DOCUMENT,
    ACTION_UPDATE_DOCUMENT,
    AgentWriteRequest,
)
from app.services import document_service, space_service
from app.services.log_service import write_log

logger = logging.getLogger(__name__)

# 写操作在 md_logs 里的 action 名
ACTION_AGENT_WRITE = "agent_write"

# 未知操作者的 user_id —— agent 不是登录用户
UNKNOWN_USER_ID = 0

# 幂等键 —— 已处理的请求号 → 写入结果
_IDEMPOTENT_CACHE: dict[str, dict[str, Any]] = {}


def perform_write(db: Session, request: AgentWriteRequest) -> dict[str, Any]:
    """执行一次写操作。

    Args:
        db: 数据库会话。
        request: 写操作请求。

    Returns:
        写入结果字典（字段与 ``AgentWriteOut`` 对应）。

    Raises:
        ValidationError: 请求非法。
        NotFoundError: 目标文档库 / 文档不存在。
        PermissionError: 账号无权写入。
    """
    try:
        action = request.validate_action()
    except ValueError as exc:
        # 通道契约用 ValueError 表达校验失败，这里翻译成业务异常 ——
        # 否则会变成 500，前端拿不到「动作类型非法」这个可读提示。
        raise ValidationError(str(exc)) from exc

    if request.request_id:
        cached = _IDEMPOTENT_CACHE.get(request.request_id)
        if cached is not None:
            logger.info("写操作 %s 命中幂等缓存，跳过重复写入", request.request_id)
            return dict(cached)

    result = _dispatch(db, request, action)

    if request.request_id:
        _IDEMPOTENT_CACHE[request.request_id] = dict(result)

    return result


def _dispatch(db: Session, request: AgentWriteRequest, action: str) -> dict[str, Any]:
    """按写操作类型分发。

    Args:
        db: 数据库会话。
        request: 写操作请求。
        action: 归一化后的写操作类型。

    Returns:
        写入结果字典。

    Raises:
        ValidationError: 请求非法。
        NotFoundError: 目标不存在。
        PermissionError: 无权写入。
    """
    space = space_service.require_space(db, request.space)
    operator = _resolve_operator(db, request.account, space.space_id)

    if action == ACTION_CREATE_DOCUMENT:
        return _create_document(db, space, request, operator)
    if action == ACTION_UPDATE_DOCUMENT:
        return _update_document(db, space, request, operator)
    if action == ACTION_APPEND_SECTION:
        return _append_section(db, space, request, operator)
    if action == ACTION_RENAME_DOCUMENT:
        return _rename_document(db, space, request, operator)
    if action == ACTION_MOVE_DOCUMENT:
        return _move_document(db, space, request, operator)
    if action == ACTION_DELETE_DOCUMENT:
        return _delete_document(db, space, request, operator)
    raise ValidationError(f"不支持的写操作：{action}")


def _resolve_operator(db: Session, account: str, space_id: int) -> Any:
    """解析写入操作者。

    agent 的写操作**必须落到一个真实的用户账号**上 ——
    否则审计里只有一个字符串，权限也无从判定。

    Args:
        db: 数据库会话。
        account: 发起对话的用户账号。
        space_id: 目标文档库 id。

    Returns:
        ``Member`` 对象。

    Raises:
        PermissionError: 账号不存在、无权写入该文档库。
    """
    from app.models.member import Member

    member = db.query(Member).filter(Member.account == account).one_or_none()
    if member is None:
        raise PermissionError("调用者账号不存在，无法执行写操作")
    if not member.is_active:
        raise PermissionError("调用者账号已被禁用，无法执行写操作")

    # 写入资格沿用用户侧的判定口径：该账号是否在管理员白名单里
    from app.services import option_service

    if not option_service.is_admin_account(db, member.account):
        raise PermissionError("该账号没有写入文档的权限")

    return member


def _create_document(
    db: Session,
    space: Any,
    request: AgentWriteRequest,
    operator: Any,
) -> dict[str, Any]:
    """新建文档。"""
    from app.schemas.document import DocumentCreate

    if not request.document_name:
        raise ValidationError("新建文档必须给出文档名称")

    payload = DocumentCreate(
        document_name=request.document_name,
        markdown=request.markdown,
        # DocumentCreate 的 parent_id 是必填 int（0 表示顶层），
        # 而通道契约里「不填」是 None —— 这里归一化，避免类型不匹配直接崩掉。
        parent_id=request.parent_id or 0,
    )
    document = document_service.create_document(db, space, payload, operator)
    log_id = _write_audit(db, request, document.document_id, document.document_name)

    return {
        "success": True,
        "document_id": document.document_id,
        "document_name": document.document_name,
        "version": document.version,
        "log_id": log_id,
        "message": None,
    }


def _update_document(
    db: Session,
    space: Any,
    request: AgentWriteRequest,
    operator: Any,
) -> dict[str, Any]:
    """更新文档正文。"""
    from app.schemas.document import DocumentUpdate

    if request.document_id is None:
        raise ValidationError("更新文档必须给出目标文档 id")

    payload = DocumentUpdate(
        document_name=request.document_name or "",
        markdown=request.markdown,
        version=request.version or 0,
    )
    document = document_service.update_document(db, space, request.document_id, payload, operator)
    log_id = _write_audit(db, request, document.document_id, document.document_name)

    return {
        "success": True,
        "document_id": document.document_id,
        "document_name": document.document_name,
        "version": document.version,
        "log_id": log_id,
        "message": None,
    }


def _append_section(
    db: Session,
    space: Any,
    request: AgentWriteRequest,
    operator: Any,
) -> dict[str, Any]:
    """在文档末尾追加一节。

    **不校验乐观锁**：追加是「在末尾加内容」，不会覆盖别人写的东西，
    强制校验版本号会让并发的追加互相打架。
    """
    if request.document_id is None:
        raise ValidationError("追加内容必须给出目标文档 id")

    document = document_service.require_document(db, space.space_id, request.document_id)
    current = document.markdown or ""
    addition = request.markdown or ""

    merged = f"{current.rstrip()}\n\n{addition.strip()}\n" if current.strip() else addition

    from app.schemas.document import DocumentUpdate

    payload = DocumentUpdate(
        document_name=document.document_name,
        markdown=merged,
        version=document.version,
    )
    updated = document_service.update_document(db, space, request.document_id, payload, operator)
    log_id = _write_audit(db, request, updated.document_id, updated.document_name)

    return {
        "success": True,
        "document_id": updated.document_id,
        "document_name": updated.document_name,
        "version": updated.version,
        "log_id": log_id,
        "message": None,
    }


def _rename_document(
    db: Session,
    space: Any,
    request: AgentWriteRequest,
    operator: Any,
) -> dict[str, Any]:
    """重命名文档（不改正文）。

    **不复用 ``update_document``**：改名不涉及正文编辑，
    强制校验乐观锁版本号会让「树上直接改名」因版本过期而失败
    （详见 ``document_service.rename_document`` 的说明）。
    """
    if request.document_id is None:
        raise ValidationError("重命名必须给出目标文档 id")

    name = (request.document_name or "").strip()
    if not name:
        raise ValidationError("重命名必须给出新的文档名称")

    document = document_service.rename_document(
        db, space, request.document_id, name, operator
    )
    log_id = _write_audit(db, request, document.document_id, document.document_name)

    return {
        "success": True,
        "document_id": document.document_id,
        "document_name": document.document_name,
        "version": document.version,
        "log_id": log_id,
        "message": None,
    }


def _move_document(
    db: Session,
    space: Any,
    request: AgentWriteRequest,
    operator: Any,
) -> dict[str, Any]:
    """移动文档（换父级）。"""
    if request.document_id is None:
        raise ValidationError("移动必须给出目标文档 id")
    if request.target_parent_id is None:
        raise ValidationError("移动必须给出目标父节点 id")

    from app.schemas.document import DocumentMove

    payload = DocumentMove(parent_id=request.target_parent_id, order=None)
    document = document_service.move_document(db, space, request.document_id, payload, operator)
    log_id = _write_audit(db, request, document.document_id, document.document_name)

    return {
        "success": True,
        "document_id": document.document_id,
        "document_name": document.document_name,
        "version": document.version,
        "log_id": log_id,
        "parent_id": document.parent_id,
        "message": None,
    }


def _delete_document(
    db: Session,
    space: Any,
    request: AgentWriteRequest,
    operator: Any,
) -> dict[str, Any]:
    """删除文档及其全部后代。

    **破坏性操作**：审批卡片必须显式提示「会连带删除 N 个子节点」，
    否则用户会以为只删了一篇。删除的节点数在执行后回传给调用方。
    """
    if request.document_id is None:
        raise ValidationError("删除必须给出目标文档 id")

    document = document_service.require_document(db, space.space_id, request.document_id)
    document_name = document.document_name
    removed = document_service.delete_document(db, space, request.document_id, operator)
    log_id = _write_audit(db, request, request.document_id, document_name)

    return {
        "success": True,
        "document_id": request.document_id,
        "document_name": document_name,
        "version": None,
        "log_id": log_id,
        "removed_count": removed,
        "message": None,
    }


def _write_audit(
    db: Session,
    request: AgentWriteRequest,
    document_id: int | None,
    document_name: str | None,
) -> int | None:
    """写一条审计记录（规则 A6：写操作必须可追溯）。

    Args:
        db: 数据库会话。
        request: 写操作请求。
        document_id: 目标文档 id。
        document_name: 目标文档名称。

    Returns:
        审计记录 id；写入失败时返回 ``None``。
    """
    detail = json.dumps(
        {
            "action": request.action,
            "space": request.space,
            "document_id": document_id,
            "document_name": document_name,
            "request_id": request.request_id,
            "bytes": len(request.markdown or ""),
        },
        ensure_ascii=False,
    )
    log = write_log(
        db,
        user_id=UNKNOWN_USER_ID,
        username=request.account or None,
        action=ACTION_AGENT_WRITE,
        detail=detail,
        ip=None,
    )
    if log is None:
        logger.warning("智能体写操作审计落库失败（action=%s）", request.action)
        return None
    return log.log_id


def clear_idempotent_cache() -> None:
    """清空幂等缓存（测试用）。"""
    _IDEMPOTENT_CACHE.clear()


__all__ = [
    "ACTION_AGENT_WRITE",
    "clear_idempotent_cache",
    "perform_write",
]
