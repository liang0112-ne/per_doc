"""操作日志（Log）业务逻辑。

职责边界：
- 写入一条操作日志
- 分页查询操作日志（支持按用户与时间范围筛选）

本模块不感知 HTTP（不抛 ``HTTPException``、不 import ``Depends``），
响应组装由 ``app.api.admin`` 完成。

与存量实现（``mindoc-master/models/Logs.go``）的差异：

- 存量实现用「channel + goroutine」异步批量写日志，进程退出可能丢日志；
  per_doc 在请求结束时同步写，写入失败只记日志不影响主流程
- 存量实现的日志表有 ``category`` / ``content`` / ``user_agent`` /
  ``original_data`` / ``present_data`` 等字段，per_doc 精简为
  ``action`` / ``detail`` / ``ip``，够后台审计使用
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.log import Log
from app.models.member import Member

logger = logging.getLogger(__name__)


def write_log(
    db: Session,
    user_id: int,
    action: str,
    detail: str | None = None,
    username: str | None = None,
    ip: str | None = None,
) -> Log | None:
    """写入一条操作日志。

    日志写入失败不得影响主业务（写日志是为了审计，不是业务主链路），
    因此异常只记录日志并返回 ``None``。

    Args:
        db: 数据库会话。
        user_id: 操作者 id；未知操作者时传 0。
        action: 操作名称，如「登录」「创建文档」。
        detail: 补充说明。
        username: 操作者账号；``None`` 时按 ``user_id`` 反查。
        ip: 客户端 IP。

    Returns:
        新建的日志对象；写入失败时返回 ``None``。
    """
    try:
        log = Log(
            user_id=user_id,
            username=username or _resolve_username(db, user_id),
            action=action,
            detail=detail,
            ip=ip,
        )
        db.add(log)
        db.commit()
        db.refresh(log)
        return log
    except Exception:  # noqa: BLE001 - 日志失败不阻断主流程
        db.rollback()
        logger.exception("写入操作日志失败 (action=%s)", action)
        return None


def list_logs(
    db: Session,
    user_id: int | None = None,
    action: str | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Log], int]:
    """分页查询操作日志。

    Args:
        db: 数据库会话。
        user_id: 按操作者过滤；``None`` 表示不过滤。
        action: 按操作名称模糊匹配；``None`` 表示不过滤。
        start_time: 起始时间（含）；``None`` 表示不限。
        end_time: 结束时间（含）；``None`` 表示不限。
        page: 页码，从 1 开始。
        page_size: 每页条数。

    Returns:
        ``(日志列表, 总数)``，按时间倒序。
    """
    conditions = []
    if user_id is not None:
        conditions.append(Log.user_id == user_id)
    if action:
        conditions.append(Log.action.like(f"%{action.strip()}%"))
    if start_time is not None:
        conditions.append(Log.create_time >= start_time)
    if end_time is not None:
        conditions.append(Log.create_time <= end_time)

    total = int(db.scalar(select(func.count()).select_from(Log).where(*conditions)) or 0)
    stmt = (
        select(Log)
        .where(*conditions)
        .order_by(Log.log_id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(db.scalars(stmt).all()), total


def count_logs(db: Session) -> int:
    """统计日志总条数。"""
    return int(db.scalar(select(func.count()).select_from(Log)) or 0)


def count_logs_before(db: Session, before: datetime) -> int:
    """统计指定时间之前的日志条数。

    用于日志清理的「试运行」：先告诉管理员会删多少，再让他决定是否真删。

    Args:
        db: 数据库会话。
        before: 时间下界。

    Returns:
        将被清理的日志条数。
    """
    return int(
        db.scalar(select(func.count()).select_from(Log).where(Log.create_time < before)) or 0
    )


def delete_logs_before(db: Session, before: datetime) -> int:
    """删除指定时间之前的日志。

    用于日志清理（如只保留最近 N 天），避免日志表无限增长。

    Args:
        db: 数据库会话。
        before: 时间下界，该时间之前的日志会被删除。

    Returns:
        删除的日志条数。
    """
    result = db.execute(delete(Log).where(Log.create_time < before))
    db.commit()
    # ``rowcount`` 只在 DML 的 Result 上可用，这里做一次防御性取值
    rowcount = getattr(result, "rowcount", 0)
    return int(rowcount or 0)
def _resolve_username(db: Session, user_id: int) -> str | None:
    """按 id 反查账号；用户可能已被删除，此时返回 ``None``。"""
    if not user_id:
        return None
    member = db.get(Member, user_id)
    return member.account if member is not None else None
