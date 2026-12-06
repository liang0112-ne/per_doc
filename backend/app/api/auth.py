"""认证接口。

只做「参数解析 → 校验 → 调 service → 组装响应」，
ORM 查询与事务边界都在 ``app.services.auth_service`` 中。

接口清单：
- ``POST /api/auth/login`` 登录
- ``POST /api/auth/logout`` 登出
- ``GET  /api/auth/me`` 当前用户信息
- ``POST /api/auth/register`` 注册
- ``PUT  /api/auth/password`` 修改密码
- ``PUT  /api/auth/profile`` 更新个人资料（昵称 / 邮箱 / 手机）
- ``POST /api/auth/avatar`` 上传头像
- ``GET  /api/auth/avatar/{id}`` 读取头像图片
- ``DELETE /api/auth/avatar`` 清除头像
- ``GET  /api/auth/csrf`` 获取 CSRF Token
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile, status
from fastapi.responses import Response as FileResponse
from sqlalchemy.orm import Session

from app.core.audit import resolve_client_ip
from app.core.config import settings
from app.core.deps import (
    current_user,
    get_db,
    issue_csrf_token,
    read_session,
    require_csrf,
    require_csrf_if_present,
)
from app.core.exceptions import NotFoundError
from app.core.session import (
    CSRF_TOKEN_KEY,
    build_session_payload,
    clear_session_cookie,
    write_session_cookie,
)
from app.models.member import Member
from app.schemas.auth import (
    AvatarResponse,
    CsrfResponse,
    LoginRequest,
    LoginResponse,
    MemberOut,
    PasswordChangeRequest,
    ProfileUpdateRequest,
    RegisterRequest,
)
from app.services import auth_service, avatar_service, log_service, option_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> LoginResponse:
    """登录并写入会话 Cookie。"""
    member = auth_service.authenticate(db, payload.account, payload.password)
    auth_service.touch_last_login(db, member)

    csrf_token = issue_csrf_token()
    session_payload = build_session_payload(member.member_id, csrf_token)
    write_session_cookie(response, session_payload, persistent=payload.remember)

    # 登录日志由 api 层显式记录：此时会话 Cookie 还没写入，
    # 中间件无法从请求里解析出操作者
    log_service.write_log(
        db,
        user_id=member.member_id,
        username=member.account,
        action="登录",
        ip=resolve_client_ip(request),
    )

    logger.info("用户 %s 登录成功", member.account)
    data = MemberOut.model_validate(member).model_dump()
    data["is_admin"] = option_service.is_admin_account(db, member.account)
    return LoginResponse(user=MemberOut(**data), csrf_token=csrf_token)


@router.post("/logout", status_code=status.HTTP_200_OK)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    session: dict[str, object] = Depends(read_session),
    _csrf: None = Depends(require_csrf_if_present),
) -> dict[str, bool]:
    """登出并清除会话 Cookie。

    会话已失效时也允许登出（幂等），因此此处不强制校验 CSRF。
    """
    member_id = session.get("member_id")
    log_service.write_log(
        db,
        user_id=member_id if isinstance(member_id, int) else 0,
        action="登出",
        ip=resolve_client_ip(request),
    )
    clear_session_cookie(response)
    return {"success": True}


@router.get("/me", response_model=MemberOut)
def me(
    db: Session = Depends(get_db),
    user: Member = Depends(current_user),
) -> MemberOut:
    """返回当前登录用户信息。

    ``is_admin`` 由当前管理员白名单回填 —— 管理员身份不是用户表的一列，
    而是「账号是否在 ``md_options.admin_accounts`` 里」。
    前端用它决定是否展示「后台管理」入口。
    """
    data = MemberOut.model_validate(user).model_dump()
    data["is_admin"] = option_service.is_admin_account(db, user.account)
    return MemberOut(**data)


@router.post("/register", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    db: Session = Depends(get_db),
    _csrf: None = Depends(require_csrf),
) -> MemberOut:
    """注册新账号。

    注册成功后不自动登录，前端需再调一次登录接口。
    """
    member = auth_service.register_member(
        db=db,
        account=payload.account,
        password=payload.password,
        password_confirm=payload.password_confirm,
        email=payload.email,
        real_name=payload.real_name,
    )
    return MemberOut.model_validate(member)


@router.put("/password", status_code=status.HTTP_200_OK)
def change_password(
    payload: PasswordChangeRequest,
    db: Session = Depends(get_db),
    user: Member = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> dict[str, bool]:
    """修改当前登录用户的密码。"""
    auth_service.change_password(
        db=db,
        member=user,
        old_password=payload.old_password,
        new_password=payload.new_password,
        new_password_confirm=payload.new_password_confirm,
    )
    return {"success": True}


@router.put("/profile", response_model=MemberOut)
def update_profile(
    payload: ProfileUpdateRequest,
    db: Session = Depends(get_db),
    user: Member = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> MemberOut:
    """更新当前登录用户的个人资料。

    只开放昵称 / 邮箱 / 手机三项；账号与状态是管理字段，不可自改。
    """
    member = auth_service.update_profile(
        db=db,
        member=user,
        real_name=payload.real_name,
        email=payload.email,
        phone=payload.phone,
    )
    data = MemberOut.model_validate(member).model_dump()
    data["is_admin"] = option_service.is_admin_account(db, member.account)
    return MemberOut(**data)


@router.post("/avatar", response_model=AvatarResponse, status_code=status.HTTP_201_CREATED)
async def upload_avatar(
    request: Request,
    file: UploadFile = File(description="头像图片文件"),
    db: Session = Depends(get_db),
    user: Member = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> AvatarResponse:
    """上传当前登录用户的头像。"""
    data = await file.read()
    avatar_service.save_avatar(db, user, file.filename or "", data)
    log_service.write_log(
        db,
        user_id=user.member_id,
        username=user.account,
        action="修改个人资料",
        ip=resolve_client_ip(request),
    )
    return AvatarResponse(avatar=user.avatar or "")


@router.get("/avatar/{member_id}")
def download_avatar(member_id: int, db: Session = Depends(get_db)) -> FileResponse:
    """读取头像图片。

    头像是公开信息（要显示在页面各处），因此不要求登录；
    但仍走本接口而非静态目录 —— 静态目录会暴露落盘名，
    且无法做「未设头像时返回 404」这类语义处理。
    """
    try:
        content, extension = avatar_service.read_avatar(db, member_id)
    except NotFoundError as exc:
        raise NotFoundError(str(exc)) from exc
    media_type = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
    }.get(extension, "application/octet-stream")
    return FileResponse(content=content, media_type=media_type)


@router.delete("/avatar", status_code=status.HTTP_200_OK)
def delete_avatar(
    db: Session = Depends(get_db),
    user: Member = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> dict[str, bool]:
    """清除当前登录用户的头像。"""
    avatar_service.delete_avatar(db, user)
    return {"success": True}


@router.get("/csrf", response_model=CsrfResponse)
def csrf(
    response: Response,
    session: dict[str, object] = Depends(read_session),
) -> CsrfResponse:
    """下发 CSRF Token。

    已登录会话沿用原 Token（保证同一页面多个写请求都通过校验）；
    无会话或 Token 缺失时生成新的，并写入匿名会话 Cookie。
    """
    token = str(session.get(CSRF_TOKEN_KEY, ""))
    if not token:
        token = issue_csrf_token()
        write_session_cookie(
            response,
            build_session_payload(None, token),
            persistent=False,
        )
    return CsrfResponse(csrf_token=token, header_name=settings.csrf_header_name)
