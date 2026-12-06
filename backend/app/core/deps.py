"""依赖注入。

本模块是 FastAPI 与业务层之间唯一的装配点：
- 数据库 Session 由 ``get_db`` 提供
- 会话身份由 ``read_session`` 解析 Cookie
- 写操作由 ``require_csrf`` 校验 CSRF Token
- 登录用户由 ``current_user`` / ``current_user_optional`` 提供

服务层不感知 FastAPI，依赖只在本模块与 ``app.api`` 中出现。
"""

from __future__ import annotations

from collections.abc import Generator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AuthError, PermissionError
from app.core.security import new_csrf_token, unsign_session
from app.core.session import CSRF_TOKEN_KEY, is_current_instance
from app.db.session import SessionLocal
from app.models.member import Member

__all__ = [
    "get_db",
    "read_session",
    "read_csrf_token",
    "verify_csrf",
    "issue_csrf_token",
    "require_csrf",
    "require_csrf_if_present",
    "current_user",
    "current_user_optional",
    "require_admin",
    "require_writer",
    "require_login_if_configured",
]


def get_db(request: Request) -> Generator[Session, None, None]:
    """FastAPI 依赖：提供一个请求级 Session。

    异常时回滚，正常结束时提交；service 层若已自行提交，这里是无害的空提交。

    同时把 Session 挂到 ``request.state.db`` 上，供操作日志中间件复用 ——
    中间件在响应生成后、依赖清理前执行，此时 Session 仍然可用，
    借此让审计日志与业务操作落在同一个事务与同一个数据库连接里。
    """
    db = SessionLocal()
    request.state.db = db
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def read_session(request: Request) -> dict[str, object]:
    """解析会话 Cookie，返回会话负载；无有效会话时返回空字典。

    会话由「服务重启前的旧进程」签发时（实例 ID 不匹配）同样按未登录处理 ——
    这是「每次重启都要重新登录」的落地点。旧 Cookie 的签名本身仍然有效，
    但它属于一个已经不存在的进程，不能继续代表当前登录态。
    """
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        return {}
    payload = unsign_session(token)
    if not payload:
        return {}
    if not is_current_instance(payload):
        return {}
    return payload


def read_csrf_token(request: Request) -> str:
    """读取请求头中的 CSRF Token。"""
    return request.headers.get(settings.csrf_header_name, "")


def issue_csrf_token() -> str:
    """生成一个新的 CSRF Token。"""
    return new_csrf_token()


def verify_csrf(request: Request, session: dict[str, object]) -> None:
    """校验写操作的 CSRF Token。

    Args:
        request: 当前请求，用于读取请求头中的 CSRF Token。
        session: 已解析的会话负载，会话内保存期望的 CSRF Token。

    Raises:
        PermissionError: Token 缺失或不匹配。
    """
    expected = str(session.get("csrf_token", ""))
    actual = read_csrf_token(request)
    if not expected or not actual or actual != expected:
        raise PermissionError("CSRF 校验失败，请刷新页面后重试")


def require_csrf(
    request: Request,
    session: dict[str, object] = Depends(read_session),
) -> None:
    """写操作依赖：校验请求头中的 CSRF Token。

    Token 由 ``GET /api/auth/csrf`` 下发并存入会话负载，
    前端在每次写请求的 ``X-CSRF-Token`` 头中原样回传。
    """
    verify_csrf(request, session)


def require_csrf_if_present(
    request: Request,
    session: dict[str, object] = Depends(read_session),
) -> None:
    """会话存在时才校验 CSRF Token。

    用于登出这类「即便会话已失效也应放行」的写操作：
    没有会话说明本就没有可被 CSRF 利用的登录态。
    """
    if not session.get(CSRF_TOKEN_KEY):
        return
    verify_csrf(request, session)


def current_user(
    db: Session = Depends(get_db),
    session: dict[str, object] = Depends(read_session),
) -> Member:
    """当前登录用户；未登录或账号不可用时抛 ``AuthError``。

    Raises:
        AuthError: 会话无效、用户不存在或账号被禁用。
    """
    member = _resolve_member(db, session)
    if member is None:
        raise AuthError()
    if not member.is_active:
        raise AuthError("账号已被禁用，请联系管理员")
    return member


def current_user_optional(
    db: Session = Depends(get_db),
    session: dict[str, object] = Depends(read_session),
) -> Member | None:
    """当前登录用户；未登录返回 ``None``（供游客可访问的接口使用）。"""
    return _resolve_member(db, session)


def require_login_if_configured(
    db: Session = Depends(get_db),
    session: dict[str, object] = Depends(read_session),
) -> Member | None:
    """按配置决定是否强制登录。

    配置项 ``PER_DOC_REQUIRE_LOGIN`` 为 true（默认）时，未登录一律拒绝；
    为 false 时退化为「游客可读公开内容」的旧行为。

    该依赖用于「内容读取类」接口（文档库列表 / 文档树 / 文档 / 搜索 / 导出），
    这些接口原本允许游客浏览公开库。开启强制登录后，游客连公开库也看不到，
    也就无需再区分「公开 / 私有」两级可见性。

    Returns:
        当前登录用户；允许游客访问时为 ``None``。

    Raises:
        AuthError: 开启了强制登录但当前未登录。
    """
    if not settings.require_login:
        return _resolve_member(db, session)
    member = _resolve_member(db, session)
    if member is None:
        raise AuthError()
    if not member.is_active:
        raise AuthError("账号已被禁用，请联系管理员")
    return member


def _resolve_member(db: Session, session: dict[str, object]) -> Member | None:
    """按会话负载中的 member_id 查用户。"""
    member_id = session.get("member_id")
    if member_id is None:
        return None
    if not isinstance(member_id, int | str):
        return None
    try:
        resolved_id = int(member_id)
    except (TypeError, ValueError):
        return None
    return db.get(Member, resolved_id)


def require_admin(
    db: Session = Depends(get_db),
    user: Member = Depends(current_user),
) -> Member:
    """后台管理接口的准入依赖。

    per_doc 已裁剪角色矩阵，后台准入靠「管理员账号白名单」
    （``md_options.admin_accounts``）。后台接口包含禁用账号、重置他人密码、
    删除任意文档库等不可逆操作，若放任所有登录用户进入等于把站点交出去。

    鉴权放在依赖层而非 service 层：service 只管业务动作，
    不知道调用者是谁（见 ``app.services.admin_service`` 的模块说明）。

    Args:
        db: 数据库会话。
        user: 当前登录用户。

    Returns:
        当前登录用户（确认在白名单中）。

    Raises:
        PermissionError: 当前账号不在管理员白名单中。
    """
    from app.services import option_service

    if not option_service.is_admin_account(db, user.account):
        raise PermissionError("没有后台管理权限")
    return user


def require_writer(
    db: Session = Depends(get_db),
    user: Member = Depends(current_user),
) -> Member:
    """内容写操作的准入依赖：仅管理员可写。

    per_doc 的身份模型只有两级 —— **管理员**（可读写全部内容）与
    **普通用户**（只读全部内容，仅可修改自己的账号资料）。
    所有内容写操作（文档增删改移、文档库增删改、附件、历史版本）
    一律要求管理员资格。

    与 ``require_admin`` 的区别：两者判定口径相同（同一份白名单），
    但语义不同 —— ``require_admin`` 管的是「后台管理入口」，
    本依赖管的是「内容写入」。分开命名是为了让接口层一眼看出
    自己在声明哪一类权限，避免误用。

    鉴权放在依赖层而非 service 层：service 只管业务动作，
    不知道调用者是谁（见 ``app.services.admin_service`` 的模块说明）。

    Args:
        db: 数据库会话。
        user: 当前登录用户。

    Returns:
        当前登录用户（确认在白名单中）。

    Raises:
        PermissionError: 当前账号不在管理员白名单中。
    """
    from app.services import option_service

    if not option_service.is_admin_account(db, user.account):
        raise PermissionError("只有管理员可以修改内容")
    return user
