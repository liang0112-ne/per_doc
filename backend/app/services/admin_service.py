"""后台管理业务逻辑。

职责边界：
- 统计概览（用户 / 文档库 / 文档 / 附件 / 存储 / 日志 / 索引）
- 用户管理（列表、新建、启用禁用、重置密码）
- 文档库管理（后台视角的列表与删除）
- 事务边界（``commit`` / ``rollback``）统一在本模块

本模块不感知 HTTP（不抛 ``HTTPException``、不 import ``Depends``），
响应组装由 ``app.api.admin`` 完成。

权限模型（per_doc 已裁剪角色矩阵）：

后台准入靠「管理员账号白名单」（``md_options.admin_accounts``），
而非「登录即可进后台」。理由：后台接口包含禁用账号、重置他人密码、
删除任意文档库等不可逆操作，若放任注册用户进入等于把站点交出去。

本模块**不判定**调用者是不是管理员（那属于鉴权依赖的职责），
只负责业务动作本身；鉴权在 ``app.core.deps`` 的 ``require_admin`` 中完成。
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.core.exceptions import (
    ConflictError,
    NotFoundError,
    StorageError,
    ValidationError,
)
from app.core.identity import validate_password_strength
from app.core.security import hash_password
from app.db import fts
from app.models.attachment import Attachment
from app.models.document import Document
from app.models.history import DocumentHistory
from app.models.log import Log
from app.models.member import Member
from app.models.space import Space
from app.services import log_service, option_service, search_service, space_service

logger = logging.getLogger(__name__)


def collect_stats(db: Session) -> dict[str, object]:
    """收集后台首页的统计概览。

    所有计数都是实时统计，不做缓存 —— 后台数据量小，
    缓存带来的不一致风险大于性能收益。

    Returns:
        统计字典。
    """
    connection = db.connection()
    index_count = 0
    if fts.is_sqlite(connection) and fts.fts5_available(connection):
        index_count = fts.count_all(connection)

    storage_bytes = float(
        db.scalar(select(func.coalesce(func.sum(Attachment.file_size), 0.0))) or 0.0
    )

    month_start = _month_start()

    return {
        "user_count": _count(db, Member),
        "active_user_count": _count(db, Member, Member.status == 0),
        "space_count": _count(db, Space),
        "private_space_count": _count(db, Space, Space.is_private == 1),
        "document_count": _count(db, Document),
        "history_count": _count(db, DocumentHistory),
        "attachment_count": _count(db, Attachment),
        "storage_bytes": storage_bytes,
        "log_count": log_service.count_logs(db),
        "index_count": index_count,
        # 本月新增：用户 / 文档库 / 文档三项，口径统一为「本月 1 日 00:00 至今」
        "new_user_count": _count(db, Member, Member.create_time >= month_start),
        "new_space_count": _count(db, Space, Space.create_time >= month_start),
        "new_document_count": _count(db, Document, Document.create_time >= month_start),
    }


def _month_start() -> datetime:
    """本月 1 日 00:00:00（本地时区）。

    「本月新增」的口径必须与用户直觉一致 —— 按自然月，
    而不是「最近 30 天」。因此从当前时间截断到当月 1 日零点。
    """
    now = datetime.now()
    return datetime(now.year, now.month, 1, 0, 0, 0)


def rebuild_search_index(db: Session) -> int:
    """重建全文索引。

    索引是派生数据，丢失或与正文不一致时可通过重建恢复。

    Args:
        db: 数据库会话。

    Returns:
        写入的索引条数。
    """
    count = search_service.rebuild_index(db)
    logger.info("后台触发全文索引重建 (documents=%s)", count)
    return count


def list_users(
    db: Session,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Member], int]:
    """分页列出用户。

    Args:
        db: 数据库会话。
        keyword: 按账号 / 昵称 / 邮箱模糊匹配；``None`` 表示不过滤。
        page: 页码，从 1 开始。
        page_size: 每页条数。

    Returns:
        ``(用户列表, 总数)``。
    """
    conditions = []
    if keyword:
        pattern = f"%{keyword.strip()}%"
        conditions.append(
            Member.account.like(pattern)
            | Member.real_name.like(pattern)
            | Member.email.like(pattern)
        )

    total = int(db.scalar(select(func.count()).select_from(Member).where(*conditions)) or 0)
    stmt = (
        select(Member)
        .where(*conditions)
        .order_by(Member.member_id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(db.scalars(stmt).all()), total


def create_member(
    db: Session,
    account: str,
    password: str,
    email: str | None = None,
    real_name: str = "",
    operator: Member | None = None,
) -> Member:
    """后台新建用户。

    与公开注册的区别：不受「允许注册」开关限制（管理员显式操作），
    且密码强度由管理员自行把关，但仍做基本校验。

    Args:
        db: 数据库会话。
        account: 登录名。
        password: 明文密码。
        email: 邮箱，可为空。
        real_name: 昵称。
        operator: 操作者；用于写操作日志。

    Returns:
        新建的会员记录。

    Raises:
        ValidationError: 账号格式非法、密码强度不足。
        ConflictError: 账号或邮箱已被占用。
    """
    from app.core.identity import is_valid_account, is_valid_email

    if not is_valid_account(account):
        raise ValidationError("账号格式不正确")
    if email and not is_valid_email(email):
        raise ValidationError("邮箱格式不正确")

    problems = validate_password_strength(password)
    if problems:
        raise ValidationError(problems[0])

    if db.scalar(select(Member).where(Member.account == account)) is not None:
        raise ConflictError("该账号已存在")
    if email and db.scalar(select(Member).where(Member.email == email)) is not None:
        raise ConflictError("该邮箱已被使用")

    member = Member(
        account=account,
        real_name=real_name or account,
        password=hash_password(password),
        email=email or None,
        status=0,
    )
    db.add(member)
    db.commit()
    db.refresh(member)
    logger.info(
        "后台创建用户成功 (member_id=%s, operator=%s)", member.member_id, _account(operator)
    )
    return member


def update_member_status(
    db: Session,
    member_id: int,
    status: int,
    operator: Member,
) -> Member:
    """启用 / 禁用用户。

    禁止禁用自己的账号 —— 否则操作者会立刻失去后台入口，
    只能靠改数据库恢复，属于把自己锁死。

    Args:
        db: 数据库会话。
        member_id: 目标用户 id。
        status: 0 启用 / 1 禁用。
        operator: 操作者。

    Returns:
        更新后的会员记录。

    Raises:
        NotFoundError: 用户不存在。
        ValidationError: 状态值非法或试图禁用自己的账号。
    """
    if status not in (0, 1):
        raise ValidationError("状态只能是 0（启用）或 1（禁用）")
    if member_id == operator.member_id:
        raise ValidationError("不能禁用自己的账号")

    member = db.get(Member, member_id)
    if member is None:
        raise NotFoundError("用户不存在")

    member.status = status
    db.commit()
    db.refresh(member)
    logger.info(
        "用户状态变更 (member_id=%s, status=%s, operator=%s)",
        member_id,
        status,
        operator.account,
    )
    return member


def reset_member_password(
    db: Session,
    member_id: int,
    new_password: str,
    operator: Member,
) -> Member:
    """重置指定用户的密码。

    Args:
        db: 数据库会话。
        member_id: 目标用户 id。
        new_password: 新密码明文。
        operator: 操作者。

    Returns:
        密码已更新的会员记录。

    Raises:
        NotFoundError: 用户不存在。
        ValidationError: 密码强度不足。
    """
    problems = validate_password_strength(new_password)
    if problems:
        raise ValidationError(problems[0])

    member = db.get(Member, member_id)
    if member is None:
        raise NotFoundError("用户不存在")

    member.password = hash_password(new_password)
    db.commit()
    db.refresh(member)
    logger.info("用户密码被重置 (member_id=%s, operator=%s)", member_id, operator.account)
    return member


def list_admin_spaces(
    db: Session,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Space], int]:
    """后台视角的文档库列表。

    与面向游客的 ``space_service.list_spaces`` 不同：后台看得到全部库，
    包括他人创建与私有的库。

    Args:
        db: 数据库会话。
        keyword: 按名称 / 标识模糊匹配；``None`` 表示不过滤。
        page: 页码，从 1 开始。
        page_size: 每页条数。

    Returns:
        ``(文档库列表, 总数)``。
    """
    conditions = []
    if keyword:
        pattern = f"%{keyword.strip()}%"
        conditions.append(Space.space_name.like(pattern) | Space.identify.like(pattern))

    total = int(db.scalar(select(func.count()).select_from(Space).where(*conditions)) or 0)
    stmt = (
        select(Space)
        .where(*conditions)
        .order_by(Space.space_id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(db.scalars(stmt).all()), total


def delete_admin_space(db: Session, space_id: int, operator: Member) -> None:
    """后台删除任意文档库。

    与 ``space_service.delete_space`` 的差异：后者要求「创建者本人」，
    后台删除不要求 —— 管理员需要能清理任何遗留的库。

    Args:
        db: 数据库会话。
        space_id: 目标文档库 id。
        operator: 操作者。

    Raises:
        NotFoundError: 文档库不存在。
    """
    space = db.get(Space, space_id)
    if space is None:
        raise NotFoundError("文档库不存在")
    # 复用 B5 的删除逻辑（级联清理文档 / 索引 / 附件），
    # 只把「创建者校验」换成后台口径
    space_service.delete_space(db, space, operator, require_owner=False)
    logger.info("后台删除文档库 (space_id=%s, operator=%s)", space_id, operator.account)


def delete_member(db: Session, member_id: int, operator: Member) -> dict[str, int]:
    """后台删除用户。

    删除用户比「禁用」影响大得多：被删用户创建的文档库、文档、
    历史版本会失去归属。因此这里**不级联删除内容**，而是把归属改挂到
    操作者名下（``member_id = operator.member_id``）——
    这样内容不会变成孤儿数据，也不会因为删一个人而丢掉整库文档。

    清理策略：
    - 文档库 / 文档 / 历史版本的归属字段改指操作者
    - 日志保留（审计日志不能因删人而丢失），但用户名回填为「已删除用户」
    - 头像物理文件清理

    禁止删除自己 —— 与「禁止禁用自己的账号」同源：否则操作者立刻失去后台入口。

    Args:
        db: 数据库会话。
        member_id: 目标用户 id。
        operator: 操作者。

    Returns:
        受影响的记录数统计 ``{"spaces": n, "documents": n, "histories": n, "logs": n}``。

    Raises:
        NotFoundError: 用户不存在。
        ValidationError: 试图删除自己的账号。
    """
    if member_id == operator.member_id:
        raise ValidationError("不能删除自己的账号")

    member = db.get(Member, member_id)
    if member is None:
        raise NotFoundError("用户不存在")

    # 归属改挂：内容保留，操作者成为新的责任人
    spaces = db.execute(
        update(Space)
        .where(Space.member_id == member_id)
        .values(member_id=operator.member_id)
    )
    space_count = int(getattr(spaces, "rowcount", 0) or 0)

    documents = db.execute(
        update(Document)
        .where(Document.member_id == member_id)
        .values(member_id=operator.member_id)
    )
    document_count = int(getattr(documents, "rowcount", 0) or 0)

    histories = db.execute(
        update(DocumentHistory)
        .where(DocumentHistory.member_id == member_id)
        .values(member_id=operator.member_id)
    )
    history_count = int(getattr(histories, "rowcount", 0) or 0)

    # 日志保留审计痕迹，但把用户名标记为已删除，避免指向不存在的用户
    logs = db.execute(
        update(Log)
        .where(Log.user_id == member_id)
        .values(username="已删除用户")
    )
    log_count = int(getattr(logs, "rowcount", 0) or 0)

    # 头像物理文件清理
    avatar_path = member.avatar_path
    member.avatar = None
    member.avatar_path = None

    db.delete(member)
    db.commit()

    if avatar_path:
        _delete_avatar_file(avatar_path)

    logger.info(
        "后台删除用户 (member_id=%s, operator=%s, spaces=%s, documents=%s)",
        member_id,
        operator.account,
        space_count,
        document_count,
    )
    return {
        "spaces": space_count,
        "documents": document_count,
        "histories": history_count,
        "logs": log_count,
    }


def _delete_avatar_file(file_path: str) -> None:
    """删除头像的物理文件；失败只记日志。"""
    from app.plugins import registry

    backend = registry.get_default_storage()
    if backend is None:
        return
    try:
        backend.delete(file_path)
    except StorageError:
        logger.exception("头像物理文件删除失败 (file_path=%s)", file_path)


def set_member_admin(
    db: Session,
    member_id: int,
    is_admin: bool,
    operator: Member,
) -> Member:
    """授予 / 撤销管理员资格。

    管理员白名单存放在 ``md_options.admin_accounts``（逗号分隔的账号列表）。
    本函数是**唯一**改写该白名单的入口 —— 界面入口与脚本
    （``scripts/add_test_admin.py``）走同一条路径，避免两套逻辑漂移。

    禁止撤销自己的管理员资格 —— 否则操作者立刻失去后台入口，
    与「禁止禁用自己的账号」同源。

    Args:
        db: 数据库会话。
        member_id: 目标用户 id。
        is_admin: ``True`` 授予资格，``False`` 撤销。
        operator: 操作者。

    Returns:
        目标用户记录。

    Raises:
        NotFoundError: 用户不存在。
        ValidationError: 试图撤销自己的管理员资格。
    """
    member = db.get(Member, member_id)
    if member is None:
        raise NotFoundError("用户不存在")

    if not is_admin and member_id == operator.member_id:
        raise ValidationError("不能撤销自己的管理员资格")

    accounts = [item for item in option_service.get_list(db, "admin_accounts")]
    # 去掉同名项（大小写不敏感），避免重复写入
    accounts = [item for item in accounts if item.lower() != member.account.lower()]

    if is_admin:
        accounts.append(member.account)
        accounts.sort(key=str.lower)

    option_service.update_options(db, {"admin_accounts": ",".join(accounts)})
    logger.info(
        "管理员资格变更 (member_id=%s, is_admin=%s, operator=%s)",
        member_id,
        is_admin,
        operator.account,
    )
    return member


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

    转调 ``log_service``，让后台接口不直接依赖日志模块。

    Args:
        db: 数据库会话。
        user_id: 按操作者过滤；``None`` 表示不过滤。
        action: 按操作名称模糊匹配；``None`` 表示不过滤。
        start_time: 起始时间（含）；``None`` 表示不限。
        end_time: 结束时间（含）；``None`` 表示不限。
        page: 页码，从 1 开始。
        page_size: 每页条数。

    Returns:
        ``(日志列表, 总数)``。
    """
    return log_service.list_logs(
        db,
        user_id=user_id,
        action=action,
        start_time=start_time,
        end_time=end_time,
        page=page,
        page_size=page_size,
    )


def cleanup_logs(db: Session, before: datetime, dry_run: bool = False) -> int:
    """清理指定时间之前的操作日志。

    日志表随写操作持续增长，需要一个受控的清理入口（§5.4 A-5）。

    设计上刻意保守：

    - 只按「时间下界」清理，不提供「全表清空」或「按 id 区间」——
      日志是审计流水，误删无法恢复，接口应让误操作难以发生；
    - 支持 ``dry_run``：先返回将被删除的条数，管理员确认后再实删；
    - 清理动作本身也会被审计中间件记录（``DELETE /api/admin/logs``），
      因此「谁在什么时候清了日志」是可追溯的。

    Args:
        db: 数据库会话。
        before: 时间下界，该时间之前的日志会被删除。
        dry_run: 为 ``True`` 时只统计不删除。

    Returns:
        被删除（或将被删除）的日志条数。
    """
    if dry_run:
        count = log_service.count_logs_before(db, before)
        logger.info("日志清理试运行 (before=%s, count=%s)", before, count)
        return count

    deleted = log_service.delete_logs_before(db, before)
    logger.info("日志清理完成 (before=%s, deleted=%s)", before, deleted)
    return deleted


def _count(db: Session, entity: type, *conditions: ColumnElement[bool]) -> int:
    """统计某张表的行数。"""
    return int(db.scalar(select(func.count()).select_from(entity).where(*conditions)) or 0)


def _account(operator: Member | None) -> str | None:
    """取操作者账号，便于写日志。"""
    return operator.account if operator is not None else None


__all__ = [
    "cleanup_logs",
    "collect_stats",
    "create_member",
    "delete_admin_space",
    "delete_member",
    "list_admin_spaces",
    "list_users",
    "rebuild_search_index",
    "reset_member_password",
    "set_member_admin",
    "update_member_status",
]
