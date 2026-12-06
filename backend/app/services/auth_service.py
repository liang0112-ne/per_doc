"""认证业务逻辑。

职责边界：
- 校验账号密码、锁定策略、存量密码升级
- 账号注册与密码修改
- 事务边界（``commit`` / ``rollback``）统一在本模块

本模块不感知 HTTP（不抛 ``HTTPException``、不 import ``Depends``），
Cookie 的写入由 ``app.core.session`` 与 api 层配合完成。

项目边界：不包含验证码、第三方登录与邮件找回密码。
"""

from __future__ import annotations

import logging

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.exceptions import AuthError, ConflictError, ValidationError
from app.core.identity import validate_password_strength
from app.core.security import (
    hash_password,
    is_legacy_hash,
    login_limiter,
    needs_rehash,
    verify_password,
)
from app.models.member import Member
from app.services import option_service

logger = logging.getLogger(__name__)


def find_member_by_account(db: Session, account: str) -> Member | None:
    """按账号查询用户；不存在返回 ``None``。"""
    return db.scalar(select(Member).where(Member.account == account))


def authenticate(db: Session, account: str, password: str) -> Member:
    """校验账号密码并返回用户。

    业务规则：
    1. 账号被锁定时直接拒绝，提示剩余锁定时间
    2. 密码错误计入失败次数，连续 5 次失败锁定 15 分钟
    3. 存量密码校验通过后自动升级为 Argon2id

    Args:
        db: 数据库会话。
        account: 登录名。
        password: 明文密码。

    Returns:
        校验通过的会员记录。

    Raises:
        AuthError: 账号不存在、密码错误、账号被禁用或账号被锁定。
    """
    if login_limiter.is_locked(account):
        remaining = login_limiter.remaining_seconds(account)
        raise AuthError(f"登录失败次数过多，请 {remaining} 秒后再试")

    member = find_member_by_account(db, account)
    # 账号不存在与密码错误返回同一提示，避免暴露账号是否存在
    if member is None or not verify_password(member.password, password):
        login_limiter.record_failure(account)
        raise AuthError("账号或密码错误")

    if not member.is_active:
        raise AuthError("账号已被禁用，请联系管理员")

    login_limiter.reset(account)
    _upgrade_password_hash(db, member, password)
    return member


def register_member(
    db: Session,
    account: str,
    password: str,
    password_confirm: str,
    email: str | None,
    real_name: str,
) -> Member:
    """注册新账号。

    Args:
        db: 数据库会话。
        account: 登录名。
        password: 明文密码。
        password_confirm: 确认密码。
        email: 邮箱，可为空。
        real_name: 昵称。

    Returns:
        新建的会员记录。

    Raises:
        ValidationError: 两次密码不一致或密码强度不足。
        ConflictError: 账号或邮箱已被占用。
    """
    if not option_service.is_register_allowed(db):
        raise ValidationError("站点当前未开放注册")

    if password != password_confirm:
        raise ValidationError("两次输入的密码不一致")

    problems = validate_password_strength(password)
    if problems:
        raise ValidationError(problems[0])

    if find_member_by_account(db, account) is not None:
        raise ConflictError("该账号已被注册")

    if email:
        existing_email = db.scalar(select(Member).where(Member.email == email))
        if existing_email is not None:
            raise ConflictError("该邮箱已被注册")

    # 首个账号判定必须在插入**之前**做：插入后再数，
    # 并发注册时双方都可能数到 2，导致谁都不是管理员。
    #
    # 本判定是**兜底**：管理员名单的正规来源是
    # ``scripts/init_db --admin`` 初始化，或后台「设为管理员」按钮。
    # 当部署方跳过 init_db 直接开放注册时，库里一个账号都没有，
    # 若不兜底就会出现「谁都不是管理员、谁也进不了后台、谁也改不了内容」的死局。
    is_first_account = _is_first_account(db)

    member = Member(
        account=account,
        real_name=real_name or account,
        password=hash_password(password),
        email=email,
        status=0,
    )
    db.add(member)
    db.commit()
    db.refresh(member)
    logger.info("新账号注册成功 (member_id=%s)", member.member_id)

    if is_first_account:
        option_service.update_options(db, {"admin_accounts": member.account})
        logger.info("首个注册账号已自动加入管理员白名单 (account=%s)", member.account)
    return member


def _is_first_account(db: Session) -> bool:
    """库中是否还没有任何账号。

    用计数而非「自增 id 是否为 1」判定 —— 迁移导入的存量数据会让 id 不连续，
    用 id 判定会把「迁移后建的第一个账号」误判为首个账号。
    """
    existing = db.scalar(select(func.count(Member.member_id)))
    return existing == 0


def change_password(
    db: Session,
    member: Member,
    old_password: str,
    new_password: str,
    new_password_confirm: str,
) -> None:
    """修改当前登录用户的密码。

    Args:
        db: 数据库会话。
        member: 当前用户。
        old_password: 原密码。
        new_password: 新密码。
        new_password_confirm: 确认新密码。

    Raises:
        AuthError: 原密码错误。
        ValidationError: 两次新密码不一致或新密码强度不足。
    """
    if not verify_password(member.password, old_password):
        raise AuthError("原密码错误")

    if new_password != new_password_confirm:
        raise ValidationError("两次输入的新密码不一致")

    problems = validate_password_strength(new_password)
    if problems:
        raise ValidationError(problems[0])

    if new_password == old_password:
        raise ValidationError("新密码不能与原密码相同")

    member.password = hash_password(new_password)
    db.commit()
    logger.info("用户 %s 修改了密码", member.account)


def update_profile(
    db: Session,
    member: Member,
    real_name: str | None,
    email: str | None,
    phone: str | None,
) -> Member:
    """更新当前登录用户的个人资料。

    只开放昵称 / 邮箱 / 手机三项 —— 账号与状态属于管理字段，
    用户不应自行修改（账号改了会导致历史数据的归属漂移）。

    字段语义：传 ``None`` 表示「清空该字段」，不传（与传 ``None`` 相同）
    也表示清空。因此调用方若要「保持原值」，需在 api 层先把当前值读出来传回。
    邮箱唯一性在此校验 —— 数据库的唯一约束在并发下才报错，
    用户体验上应在此处给出明确提示。

    Args:
        db: 数据库会话。
        member: 当前用户。
        real_name: 新昵称；``None`` 表示清空。
        email: 新邮箱；``None`` 表示清空。
        phone: 新手机号；``None`` 表示清空。

    Returns:
        更新后的用户记录。

    Raises:
        ConflictError: 邮箱已被其他账号占用。
    """
    if email:
        existing = db.scalar(
            select(Member).where(Member.email == email, Member.member_id != member.member_id)
        )
        if existing is not None:
            raise ConflictError("该邮箱已被占用")

    member.real_name = real_name or ""
    member.email = email or None
    member.phone = phone or None
    db.commit()
    db.refresh(member)
    logger.info("用户 %s 更新了个人资料", member.account)
    return member


def touch_last_login(db: Session, member: Member) -> None:
    """更新最后登录时间。

    时间由数据库的 ``func.now()`` 产生，与表上 ``create_time`` /
    ``modify_time`` 的 server_default 完全一致；若在 Python 侧用
    ``datetime.now()`` 写入本地时间，会出现「最后登录时间早于创建时间」的倒挂。
    """
    db.execute(
        update(Member)
        .where(Member.member_id == member.member_id)
        .values(last_login_time=func.now())
    )
    db.commit()
    db.refresh(member)


def _upgrade_password_hash(db: Session, member: Member, plain_password: str) -> None:
    """存量密码或参数过期的哈希升级为 Argon2id。

    存量用户首次登录时用旧算法校验，
    校验成功后立即改写为 Argon2id，旧哈希不再保留。

    哈希不可逆，明文只能在「刚校验通过」的那一次调用里拿到，
    因此这里由调用方透传明文，而不是从库里反查。
    """
    if not is_legacy_hash(member.password) and not needs_rehash(member.password):
        return

    member.password = hash_password(plain_password)
    db.commit()
    logger.info("用户 %s 的密码哈希已升级为 Argon2id", member.account)
