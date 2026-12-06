"""操作日志中间件。

职责边界：
- 在请求结束时把「写操作」记入 ``md_logs``
- 把请求方法与路径翻译成中文操作名

本模块属于横切关注（与 ``app.core.session`` / ``app.core.security`` 同层），
因此放在 ``core`` 而非 ``services``：它不产出业务结果，只做旁路记录。

为什么用中间件而不是在每个 service 里写日志：

1. **不侵入业务代码** —— service 层保持纯粹，无需到处埋点
2. **覆盖完整** —— 任何写操作都逃不掉，包括后台新增的接口
3. **口径统一** —— 操作名由同一张映射表决定，不会出现「同一个动作两种叫法」

代价：中间件无法拿到业务层的细节（如「删掉了哪篇文档」），
只能记录到路径粒度。这对审计足够；需要业务细节时由 service 层单独补一条。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings
from app.core.security import unsign_session
from app.db.session import SessionLocal
from app.services import log_service

logger = logging.getLogger(__name__)

# 会记录日志的 HTTP 方法
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# 不记录日志的路径（高频且无审计价值）
_IGNORED_PATHS = frozenset({"/api/auth/csrf", "/api/health", "/api/plugins"})

# 内部通道路径 —— 用量上报**本身就是**一条审计记录，
# 中间件再自动记一条就是重复。这里显式排除，而不是靠前缀匹配。
_INTERNAL_AGENT_PATH = "/api/internal/agent/usage"

# 登录 / 登出由 api 层显式记录：
# 这两个动作发生时，会话 Cookie 还没写入（登录）或刚被清除（登出），
# 中间件从请求 Cookie 里读不到操作者，只能记出 user_id=0 的无用日志
_EXPLICIT_LOG_PATHS = frozenset({"/api/auth/login", "/api/auth/logout"})

# 后台路径 → 操作名。后台路径前缀明确（/api/admin），单独一组，
# 且**优先**匹配 —— 否则 /api/admin/users 会被通用的 /users 片段抢先命中。
_ADMIN_PREFIXES: tuple[tuple[str, str], ...] = (
    ("/api/admin/users", "管理用户"),
    ("/api/admin/spaces", "管理文档库"),
    ("/api/admin/options", "修改配置"),
    ("/api/admin/logs", "管理日志"),
    ("/api/admin/search-index", "重建索引"),
)

# 路径中的特征片段 → 操作名。
#
# 这些片段比前缀更具区分度（如「文档」与「文档库」都落在 /api/spaces 前缀下），
# 因此在后台路径之后按片段匹配，匹配不到再退回通用前缀。
_PATH_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("/password/reset", "重置用户密码"),
    ("/history", "历史版本"),
    ("/attachments", "附件"),
    ("/documents", "文档"),
)

# 路径前缀 → 操作名。片段匹配不到时的兜底。
_ACTION_PREFIXES: tuple[tuple[str, str], ...] = (
    ("/api/auth/password", "修改密码"),
    ("/api/auth/register", "注册账号"),
    ("/api/auth/login", "登录"),
    ("/api/auth/logout", "登出"),
    ("/api/attachments", "附件"),
    ("/api/export", "导出文档"),
    ("/api/search", "搜索"),
    ("/api/render", "渲染预览"),
    ("/api/admin", "后台操作"),
    ("/api/spaces", "文档库操作"),
)


class AuditLoggingMiddleware(BaseHTTPMiddleware):
    """把成功的写操作记入操作日志。

    日志写入失败绝不影响请求结果（审计不是业务主链路），
    因此异常只记录日志，不向上抛出。
    """

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """执行请求并在结束后补记一条日志。"""
        response = await call_next(request)

        if not _should_log(request, response):
            return response

        try:
            _record(request)
        except Exception:  # noqa: BLE001 - 日志失败不阻断请求
            logger.exception("记录操作日志失败 (path=%s)", request.url.path)
        return response


def resolve_action(method: str, path: str) -> str:
    """把请求方法与路径翻译成中文操作名。

    Args:
        method: HTTP 方法。
        path: 请求路径（不含查询串）。

    Returns:
        中文操作名。
    """
    action = (
        _match_keyword(path)
        or _match_prefix(path, _ADMIN_PREFIXES)
        or _match_prefix(path, _ACTION_PREFIXES)
        or "写入数据"
    )
    return _refine(method, action, path)


def _match_keyword(path: str) -> str | None:
    """按路径中的特征片段匹配操作名；未命中返回 ``None``。"""
    for keyword, action in _PATH_KEYWORDS:
        if keyword in path:
            return action
    return None


def _match_prefix(path: str, prefixes: tuple[tuple[str, str], ...]) -> str | None:
    """按路径前缀匹配操作名；未命中返回 ``None``。"""
    for prefix, action in prefixes:
        if path.startswith(prefix):
            return action
    return None


def _refine(method: str, action: str, path: str) -> str:
    """按方法细化操作名。"""
    if method == "DELETE":
        return f"删除·{action}" if not action.startswith("删除") else action
    if method in {"PUT", "PATCH"}:
        if path.endswith("/rename"):
            return "重命名文档"
        return f"更新·{action}" if not action.startswith("更新") else action
    if method == "POST":
        if path.endswith("/restore"):
            return "恢复历史版本"
        if path.endswith("/move"):
            return "移动文档"
        if path.endswith("/open"):
            return "设置展开状态"
        if path.endswith("/publish"):
            return "发布文档"
        if path.endswith("/download"):
            return "下载附件"
        return action
    return action


def _should_log(request: Request, response: Response) -> bool:
    """判定该请求是否需要记录日志。"""
    if request.method.upper() not in WRITE_METHODS:
        return False
    path = request.url.path
    if path in _IGNORED_PATHS or path in _EXPLICIT_LOG_PATHS:
        return False
    if path == _INTERNAL_AGENT_PATH:
        return False
    # 只记录成功的写操作；失败请求的错误信息由异常处理器与日志文件承担
    return response.status_code < 400


def _record(request: Request) -> None:
    """写一条操作日志。

    优先复用请求自身的 Session（``request.state.db``）：审计日志与业务操作
    因此落在同一个数据库、同一个事务语义下 —— 在测试里也落在同一个测试库中，
    不会出现「接口返回成功但日志查不到」的割裂。

    取不到时退回独立 Session（此时请求没有走 ``get_db`` 依赖）。

    刻意**不**复用业务 Session 做提交决策：service 层已各自提交，
    这里再提交一次是无害的空提交；而若 service 层未提交就失败返回，
    中间件也不会把未提交的数据写进日志表。
    """
    path = request.url.path
    action = resolve_action(request.method.upper(), path)
    user_id, username = _resolve_user(request)
    ip = resolve_client_ip(request)

    db = getattr(request.state, "db", None)
    if db is None:
        db = SessionLocal()
        try:
            log_service.write_log(
                db,
                user_id=user_id,
                username=username,
                action=action,
                detail=path,
                ip=ip,
            )
        finally:
            db.close()
        return

    log_service.write_log(
        db,
        user_id=user_id,
        username=username,
        action=action,
        detail=path,
        ip=ip,
    )


def _resolve_user(request: Request) -> tuple[int, str | None]:
    """从会话 Cookie 解析操作者。"""
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        return 0, None
    payload = unsign_session(token)
    if not payload:
        return 0, None
    member_id = payload.get("member_id")
    if not isinstance(member_id, int):
        return 0, None
    return member_id, None


def resolve_client_ip(request: Request) -> str | None:
    """取客户端 IP。

    优先取 ``X-Forwarded-For`` 的第一段（反向代理场景），
    取不到时退回直连地址。

    Args:
        request: 当前请求。

    Returns:
        客户端 IP；无法解析时返回 ``None``。
    """
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first[:64]
    client = request.client
    return client.host[:64] if client is not None else None
