"""后台管理接口。

只做「参数解析 → 校验 → 调 service → 组装响应」，
ORM 查询与事务边界都在 ``app.services.admin_service`` 中。

接口清单：
- ``GET    /api/admin/stats``                     统计概览
- ``GET    /api/admin/options``                   读取全部配置
- ``PUT    /api/admin/options``                   修改配置
- ``GET    /api/admin/users``                     用户列表
- ``POST   /api/admin/users``                     新建用户
- ``PUT    /api/admin/users/{id}/status``         启用 / 禁用用户
- ``POST   /api/admin/users/{id}/password/reset`` 重置用户密码
- ``PUT    /api/admin/users/{id}/admin``          授予 / 撤销管理员资格
- ``DELETE /api/admin/users/{id}``               删除用户（归属改挂到操作者）
- ``GET    /api/admin/spaces``                    文档库列表
- ``DELETE /api/admin/spaces/{id}``               删除文档库
- ``GET    /api/admin/logs``                      操作日志
- ``POST   /api/admin/logs/cleanup``              清理指定时间之前的操作日志
- ``POST   /api/admin/search-index/rebuild``      重建全文索引

鉴权：全部接口要求「已登录 + 在管理员白名单中」（``require_admin``）；
写操作额外要求 CSRF Token。
"""

from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_admin, require_csrf
from app.models.member import Member
from app.schemas.admin import (
    AdminLogCleanup,
    AdminLogCleanupOut,
    AdminLogListOut,
    AdminLogOut,
    AdminOptionOut,
    AdminOptionsOut,
    AdminOptionsUpdate,
    AdminPasswordReset,
    AdminSpaceListOut,
    AdminSpaceOut,
    AdminStatsOut,
    AdminUserAdminUpdate,
    AdminUserCreate,
    AdminUserListOut,
    AdminUserOut,
    AdminUserStatusUpdate,
)
from app.services import admin_service, option_service, space_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/stats", response_model=AdminStatsOut)
def read_stats(
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
) -> AdminStatsOut:
    """后台统计概览。"""
    return AdminStatsOut(**admin_service.collect_stats(db))


@router.get("/options", response_model=AdminOptionsOut)
def read_options(
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
) -> AdminOptionsOut:
    """读取全部系统配置。"""
    items = option_service.list_option_values(db)
    return AdminOptionsOut(items=[_to_option_out(item) for item in items])


@router.put("/options", response_model=AdminOptionsOut)
def update_options(
    payload: AdminOptionsUpdate,
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> AdminOptionsOut:
    """修改系统配置。

    配置保存后立即生效：注册开关、上传限制等在下次请求即按新值判定。
    """
    items = option_service.update_options(db, payload.values)
    return AdminOptionsOut(items=[_to_option_out(item) for item in items])


@router.get("/users", response_model=AdminUserListOut)
def list_users(
    keyword: str | None = Query(default=None, max_length=100, description="账号 / 昵称 / 邮箱"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
) -> AdminUserListOut:
    """分页列出用户。"""
    members, total = admin_service.list_users(db, keyword=keyword, page=page, page_size=page_size)
    admin_accounts = {item.lower() for item in option_service.get_list(db, "admin_accounts")}
    items: list[AdminUserOut] = []
    for member in members:
        data = AdminUserOut.model_validate(member).model_dump()
        data["is_admin"] = member.account.lower() in admin_accounts
        items.append(AdminUserOut(**data))
    return AdminUserListOut(total=total, page=page, page_size=page_size, items=items)


@router.post("/users", response_model=AdminUserOut, status_code=201)
def create_user(
    payload: AdminUserCreate,
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> AdminUserOut:
    """后台新建用户。"""
    member = admin_service.create_member(
        db,
        account=payload.account,
        password=payload.password,
        email=payload.email,
        real_name=payload.real_name,
    )
    return AdminUserOut.model_validate(member)


@router.put("/users/{member_id}/status", response_model=AdminUserOut)
def update_user_status(
    member_id: int,
    payload: AdminUserStatusUpdate,
    db: Session = Depends(get_db),
    admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> AdminUserOut:
    """启用 / 禁用用户。"""
    member = admin_service.update_member_status(db, member_id, payload.status, admin)
    return AdminUserOut.model_validate(member)


@router.post("/users/{member_id}/password/reset", response_model=AdminUserOut)
def reset_user_password(
    member_id: int,
    payload: AdminPasswordReset,
    db: Session = Depends(get_db),
    admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> AdminUserOut:
    """重置指定用户的密码。"""
    member = admin_service.reset_member_password(db, member_id, payload.password, admin)
    return AdminUserOut.model_validate(member)


@router.put("/users/{member_id}/admin", response_model=AdminUserOut)
def set_user_admin(
    member_id: int,
    payload: AdminUserAdminUpdate,
    db: Session = Depends(get_db),
    admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> AdminUserOut:
    """授予 / 撤销管理员资格。

    管理员白名单是后台准入的唯一依据，这个接口就是它的界面入口。
    """
    member = admin_service.set_member_admin(db, member_id, payload.is_admin, admin)
    # 重新组装，让 is_admin 反映刚写入的白名单
    data = AdminUserOut.model_validate(member).model_dump()
    data["is_admin"] = payload.is_admin
    return AdminUserOut(**data)


@router.delete("/users/{member_id}")
def delete_user(
    member_id: int,
    db: Session = Depends(get_db),
    admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> dict[str, object]:
    """删除指定用户。

    被删用户创建的文档库 / 文档 / 历史版本会改挂到操作者名下，
    不会级联删除 —— 账号注销不该连带丢掉整库内容。
    """
    affected = admin_service.delete_member(db, member_id, admin)
    return {"success": True, "affected": affected}


@router.get("/spaces", response_model=AdminSpaceListOut)
def list_spaces(
    keyword: str | None = Query(default=None, max_length=100, description="名称 / 标识"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
) -> AdminSpaceListOut:
    """后台视角的文档库列表（可见全部库）。"""
    spaces, total = admin_service.list_admin_spaces(
        db, keyword=keyword, page=page, page_size=page_size
    )
    items: list[AdminSpaceOut] = []
    for space in spaces:
        data = AdminSpaceOut.model_validate(space).model_dump()
        data["doc_count"] = space_service.count_documents(db, space.space_id)
        items.append(AdminSpaceOut(**data))
    return AdminSpaceListOut(total=total, page=page, page_size=page_size, items=items)


@router.delete("/spaces/{space_id}")
def delete_space(
    space_id: int,
    db: Session = Depends(get_db),
    admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> dict[str, object]:
    """删除任意文档库（管理员口径，不要求是创建者）。"""
    admin_service.delete_admin_space(db, space_id, admin)
    return {"success": True, "space_id": space_id}


@router.get("/logs", response_model=AdminLogListOut)
def list_logs(
    user_id: int | None = Query(default=None, ge=1, description="按操作者过滤"),
    action: str | None = Query(default=None, max_length=100, description="按操作名匹配"),
    start_time: datetime | None = Query(default=None, description="起始时间"),
    end_time: datetime | None = Query(default=None, description="结束时间"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
) -> AdminLogListOut:
    """分页查询操作日志。"""
    logs, total = admin_service.list_logs(
        db,
        user_id=user_id,
        action=action,
        start_time=start_time,
        end_time=end_time,
        page=page,
        page_size=page_size,
    )
    return AdminLogListOut(
        total=total,
        page=page,
        page_size=page_size,
        items=[AdminLogOut.model_validate(log) for log in logs],
    )


@router.post("/logs/cleanup", response_model=AdminLogCleanupOut)
def cleanup_logs(
    payload: AdminLogCleanup,
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> AdminLogCleanupOut:
    """清理指定时间之前的操作日志。

    只按时间下界清理，不支持全表清空 —— 日志是审计流水，
    误删无法恢复。支持 ``dry_run`` 先看条数再决定是否真删。
    """
    deleted = admin_service.cleanup_logs(db, payload.before, dry_run=payload.dry_run)
    return AdminLogCleanupOut(deleted=deleted, before=payload.before, dry_run=payload.dry_run)


@router.post("/search-index/rebuild")
def rebuild_search_index(
    db: Session = Depends(get_db),
    _admin: Member = Depends(require_admin),
    _csrf: None = Depends(require_csrf),
) -> dict[str, object]:
    """重建全文索引。

    索引是派生数据，丢失或与正文不一致时可通过重建恢复。
    """
    count = admin_service.rebuild_search_index(db)
    return {"success": True, "count": count}


def _to_option_out(item: dict[str, object]) -> AdminOptionOut:
    """把配置项字典转为响应对象。"""
    return AdminOptionOut(
        option_key=str(item.get("option_key", "")),
        option_value=str(item.get("option_value"))
        if item.get("option_value") is not None
        else None,
        title=str(item.get("title", "")),
        value_type=str(item.get("value_type", "string")),
        is_public=bool(item.get("is_public", False)),
        editable=bool(item.get("editable", False)),
    )
