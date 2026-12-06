"""Skill 管理服务：用户私有 Skill 的 CRUD + 市场安装的转发与审计。

**职责边界**：

- **用户私有 Skill** 的增删改查 —— 内容存在 ``md_agent_skills``；
- **市场安装** —— 转发给 agent 服务（落盘在 agent 侧），本模块只做审计记录；
- **对外输出** —— 永远不含「系统 Skill 的正文」（正文的权威源在磁盘）。

**为什么市场安装要转发给 agent**：落盘在 agent 的 ``skills/`` 目录 ——
**只有 agent 进程有那个目录的写权限**（架构分层 §3.1：per_doc 不直连文件系统）。
校验也依赖 agent 侧的 ``ast_guard`` —— 同一套白名单，不两处各写一份。

**为什么用户 Skill 存在 per_doc 库里而不是 agent 侧**：
- 需要**在线编辑**（后台页直接写正文）；
- 需要**按账号隔离**；
- 需要**随文档库一起备份**（规则 B4：数据永远在 per_doc 库）。

agent 侧在装配对话时按账号从内部通道拉取，**不直连数据库**（规则 A3）。

**本模块不感知 HTTP**：不抛 ``HTTPException``、不 import ``Depends``。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationError
from app.models.agent_skill import (
    SCOPE_COMMON,
    SCOPE_USER,
    SOURCE_BUILTIN,
    SOURCE_MARKET,
    SOURCE_USER,
    AgentSkill,
)

logger = logging.getLogger(__name__)

# skill 名允许的字符（小写字母 / 数字 / 连字符）
_NAME_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

# skill 名长度上限（与 Agent Skills 规范一致）
MAX_NAME_LENGTH = 64

# 描述长度上限
MAX_DESCRIPTION_LENGTH = 1024

# 正文长度上限（字符）—— 100K
MAX_BODY_LENGTH = 100_000

# 允许的工具名长度上限
MAX_TOOL_NAME_LENGTH = 64

# scope 允许的取值：公共池、用户私有、智能体名
_SCOPE_PATTERN = re.compile(r"^[a-z0-9]+([_-][a-z0-9]+)*$")


# --------------------------------------------------------------------------
# 查询
# --------------------------------------------------------------------------


def list_skills(db: Session, *, account: str | None = None) -> list[dict[str, Any]]:
    """列出 Skill。

    **可见范围**：公共记录 + 该账号自己的用户 Skill。
    别人的用户 Skill **不可见** —— 用户私有 Skill 是账号隔离的。

    Args:
        db: 数据库会话。
        account: 当前账号；为空时只返回公共记录。

    Returns:
        Skill 列表（不含系统 Skill 的正文）。
    """
    statement = select(AgentSkill)
    if account:
        statement = statement.where(
            (AgentSkill.account.is_(None)) | (AgentSkill.account == account)
        )
    else:
        statement = statement.where(AgentSkill.account.is_(None))

    rows = db.scalars(statement.order_by(AgentSkill.skill_id)).all()
    return [_public(row) for row in rows]


def get_skill(db: Session, name: str, *, account: str | None = None) -> dict[str, Any]:
    """读取一个 Skill 的详情（含正文）。

    Args:
        db: 数据库会话。
        name: Skill 名。
        account: 当前账号；为空时只能读公共记录。

    Returns:
        Skill 详情字典。

    Raises:
        NotFoundError: Skill 不存在或当前账号不可见。
    """
    row = _find(db, name, account=account)
    if row is None:
        raise NotFoundError("Skill 不存在")
    return _public(row, with_body=True)


def _find(
    db: Session,
    name: str,
    *,
    account: str | None = None,
) -> AgentSkill | None:
    """按名查找一条记录。

    **查公共记录优先**：公共记录与用户记录可能同名，
    此时**公共的赢** —— 与 agent 侧「磁盘优先」的规则保持一致，
    避免「管理页看到的是用户那份，实际生效的是公共那份」。

    Args:
        db: 数据库会话。
        name: Skill 名。
        account: 当前账号。

    Returns:
        记录；找不到时返回 ``None``。
    """
    public = db.scalar(
        select(AgentSkill).where(
            AgentSkill.account.is_(None),
            AgentSkill.name == name,
        )
    )
    if public is not None:
        return public
    if not account:
        return None
    return db.scalar(
        select(AgentSkill).where(
            AgentSkill.account == account,
            AgentSkill.name == name,
        )
    )


# --------------------------------------------------------------------------
# 用户私有 Skill
# --------------------------------------------------------------------------


def create_user_skill(
    db: Session,
    payload: dict[str, Any],
    *,
    account: str,
) -> dict[str, Any]:
    """新建一个用户私有 Skill。

    Args:
        db: 数据库会话。
        payload: Skill 字段。
        account: 归属账号。

    Returns:
        创建后的 Skill 详情。

    Raises:
        ValidationError: 字段非法或同名已存在。
    """
    name = _validate_name(payload.get("name"))
    description = _validate_description(payload.get("description"))
    body = _validate_body(payload.get("body"))
    allowed_tools = _validate_tools(payload.get("allowed_tools"))

    existing = db.scalar(
        select(AgentSkill).where(
            AgentSkill.account == account,
            AgentSkill.name == name,
        )
    )
    if existing is not None:
        raise ValidationError(f"Skill「{name}」已存在")

    row = AgentSkill(
        account=account,
        scope=SCOPE_USER,
        name=name,
        description=description,
        version=str(payload.get("version") or "1.0.0")[:50],
        allowed_tools=json.dumps(allowed_tools, ensure_ascii=False),
        body=body,
        content_hash=_hash(body),
        source=SOURCE_USER,
        source_url=None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    logger.info("用户 Skill 已创建 (account=%s, name=%s)", account, name)
    _notify_changed(account)
    return _public(row, with_body=True)


def update_user_skill(
    db: Session,
    name: str,
    payload: dict[str, Any],
    *,
    account: str,
) -> dict[str, Any]:
    """修改一个用户私有 Skill。

    **只能改自己的**：公共记录（系统 / 市场 Skill）的正文在磁盘上，
    数据库里改它没有意义 —— 那种情况直接拒绝。

    Args:
        db: 数据库会话。
        name: Skill 名。
        payload: 要更新的字段。
        account: 当前账号。

    Returns:
        更新后的 Skill 详情。

    Raises:
        NotFoundError: Skill 不存在。
        ValidationError: 字段非法或试图修改公共 Skill。
    """
    row = db.scalar(
        select(AgentSkill).where(
            AgentSkill.account == account,
            AgentSkill.name == name,
        )
    )
    if row is None:
        raise NotFoundError("Skill 不存在")

    if "description" in payload:
        row.description = _validate_description(payload.get("description"))
    if "body" in payload:
        body = _validate_body(payload.get("body"))
        row.body = body
        row.content_hash = _hash(body)
    if "allowed_tools" in payload:
        row.allowed_tools = json.dumps(
            _validate_tools(payload.get("allowed_tools")), ensure_ascii=False
        )
    if "version" in payload and payload.get("version"):
        row.version = str(payload["version"])[:50]

    db.commit()
    db.refresh(row)
    logger.info("用户 Skill 已更新 (account=%s, name=%s)", account, name)
    _notify_changed(account)
    return _public(row, with_body=True)


def delete_user_skill(db: Session, name: str, *, account: str) -> None:
    """删除一个用户私有 Skill。

    Args:
        db: 数据库会话。
        name: Skill 名。
        account: 当前账号。

    Raises:
        NotFoundError: Skill 不存在。
    """
    row = db.scalar(
        select(AgentSkill).where(
            AgentSkill.account == account,
            AgentSkill.name == name,
        )
    )
    if row is None:
        raise NotFoundError("Skill 不存在")
    db.delete(row)
    db.commit()
    logger.info("用户 Skill 已删除 (account=%s, name=%s)", account, name)
    _notify_changed(account)


def list_user_skills_for_account(db: Session, account: str) -> list[dict[str, Any]]:
    """列出某账号的用户私有 Skill（内部通道用）。

    **只返回该账号自己的** —— 内部通道按账号取，
    不做「能不能看别人」的判断（那是调用方的责任）。

    Args:
        db: 数据库会话。
        account: 账号。

    Returns:
        Skill 列表（含正文）。
    """
    rows = db.scalars(
        select(AgentSkill)
        .where(AgentSkill.account == account)
        .order_by(AgentSkill.name)
    ).all()
    return [
        {
            "name": row.name,
            "description": row.description,
            "allowed_tools": _parse_tools(row.allowed_tools),
            "body": row.body,
        }
        for row in rows
    ]


# --------------------------------------------------------------------------
# 市场安装（转发 + 审计）
# --------------------------------------------------------------------------


def record_market_install(
    db: Session,
    *,
    name: str,
    description: str,
    scope: str,
    source_url: str,
    allowed_tools: list[str] | None = None,
) -> dict[str, Any]:
    """记录一次市场安装（审计）。

    **不存正文** —— 市场 Skill 的正文在 agent 的磁盘目录里。
    这里只记「装了什么、从哪装的」，供后台展示与追溯。

    **同名覆盖**：已存在同名公共记录时**更新**它而不是新增 ——
    否则每次重装都会留下一条重复记录，且公共记录的名字唯一约束会拦住。

    Args:
        db: 数据库会话。
        name: Skill 名。
        description: 描述。
        scope: 安装到的 scope。
        source_url: 来源地址。
        allowed_tools: 声明的工具白名单。

    Returns:
        记录后的 Skill 详情。
    """
    row = db.scalar(
        select(AgentSkill).where(
            AgentSkill.account.is_(None),
            AgentSkill.name == name,
        )
    )
    if row is None:
        row = AgentSkill(
            account=None,
            scope=scope or SCOPE_COMMON,
            name=name,
            description=description[:MAX_DESCRIPTION_LENGTH],
            version="1.0.0",
            allowed_tools=json.dumps(allowed_tools or [], ensure_ascii=False),
            body="",
            content_hash="",
            source=SOURCE_MARKET,
            source_url=source_url[:500],
        )
        db.add(row)
    else:
        row.scope = scope or row.scope
        row.description = description[:MAX_DESCRIPTION_LENGTH]
        row.source = SOURCE_MARKET
        row.source_url = source_url[:500]
        row.allowed_tools = json.dumps(allowed_tools or [], ensure_ascii=False)

    db.commit()
    db.refresh(row)
    logger.info("已记录市场安装 (name=%s, scope=%s)", name, scope)
    return _public(row)


def delete_market_skill(db: Session, name: str) -> None:
    """删除一条市场安装记录。

    **只删记录，不删磁盘文件** —— 磁盘文件由 agent 服务负责删除。
    记录与文件不一致时，以磁盘为准（agent 侧会在启动时重新扫描）。

    Args:
        db: 数据库会话。
        name: Skill 名。

    Raises:
        NotFoundError: 记录不存在。
    """
    row = db.scalar(
        select(AgentSkill).where(
            AgentSkill.account.is_(None),
            AgentSkill.name == name,
        )
    )
    if row is None:
        raise NotFoundError("Skill 不存在")
    db.delete(row)
    db.commit()
    logger.info("市场安装记录已删除 (name=%s)", name)


def list_builtin_skills(db: Session) -> list[dict[str, Any]]:
    """列出系统自带 Skill 的记录（``source=builtin``）。

    这些记录由启动时的扫描登记 —— 磁盘上有什么，库里就有什么。

    Args:
        db: 数据库会话。

    Returns:
        Skill 列表。
    """
    rows = db.scalars(
        select(AgentSkill)
        .where(AgentSkill.source == SOURCE_BUILTIN)
        .order_by(AgentSkill.name)
    ).all()
    return [_public(row) for row in rows]


def register_builtin(
    db: Session,
    *,
    name: str,
    description: str,
    scope: str = SCOPE_COMMON,
    allowed_tools: list[str] | None = None,
) -> None:
    """登记一个系统自带 Skill。

    **幂等**：已存在同名公共记录时更新描述，不新增。

    Args:
        db: 数据库会话。
        name: Skill 名。
        description: 描述。
        scope: scope。
        allowed_tools: 工具白名单。
    """
    row = db.scalar(
        select(AgentSkill).where(
            AgentSkill.account.is_(None),
            AgentSkill.name == name,
        )
    )
    if row is None:
        row = AgentSkill(
            account=None,
            scope=scope or SCOPE_COMMON,
            name=name,
            source=SOURCE_BUILTIN,
        )
        db.add(row)
    row.description = description[:MAX_DESCRIPTION_LENGTH]
    row.scope = scope or row.scope
    row.allowed_tools = json.dumps(allowed_tools or [], ensure_ascii=False)
    db.commit()


# --------------------------------------------------------------------------
# 校验
# --------------------------------------------------------------------------


def _validate_name(raw: Any) -> str:
    """校验 Skill 名。

    Args:
        raw: 原始值。

    Returns:
        归一化后的名字。

    Raises:
        ValidationError: 名字非法。
    """
    name = str(raw or "").strip()
    if not name:
        raise ValidationError("Skill 名称不能为空")
    if len(name) > MAX_NAME_LENGTH:
        raise ValidationError(f"Skill 名称长度不能超过 {MAX_NAME_LENGTH}")
    if not _NAME_PATTERN.match(name):
        raise ValidationError(
            "Skill 名称只能包含小写字母、数字与连字符，且连字符不能位于首尾"
        )
    return name


def _validate_description(raw: Any) -> str:
    """校验描述。

    Args:
        raw: 原始值。

    Returns:
        归一化后的描述。

    Raises:
        ValidationError: 描述过长。
    """
    text = str(raw or "").strip()
    if len(text) > MAX_DESCRIPTION_LENGTH:
        raise ValidationError(f"描述长度不能超过 {MAX_DESCRIPTION_LENGTH}")
    return text


def _validate_body(raw: Any) -> str:
    """校验正文。

    Args:
        raw: 原始值。

    Returns:
        正文文本。

    Raises:
        ValidationError: 正文过长。
    """
    text = str(raw or "")
    if len(text) > MAX_BODY_LENGTH:
        raise ValidationError(f"正文长度不能超过 {MAX_BODY_LENGTH} 字符")
    return text


def _validate_tools(raw: Any) -> list[str]:
    """校验工具白名单。

    Args:
        raw: 原始值（列表或逗号分隔字符串）。

    Returns:
        工具名列表。

    Raises:
        ValidationError: 类型非法或名字过长。
    """
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = [item.strip() for item in raw.split(",")]
    elif isinstance(raw, list):
        parts = [str(item).strip() for item in raw]
    else:
        raise ValidationError("工具白名单必须是列表或逗号分隔的字符串")

    result: list[str] = []
    seen: set[str] = set()
    for part in parts:
        if not part:
            continue
        if len(part) > MAX_TOOL_NAME_LENGTH:
            raise ValidationError(f"工具名过长：{part[:20]}…")
        if part in seen:
            continue
        seen.add(part)
        result.append(part)
    return result


def _parse_tools(raw: str | None) -> list[str]:
    """解析存储的工具白名单。

    Args:
        raw: JSON 文本。

    Returns:
        工具名列表；内容损坏时返回空列表。
    """
    if not raw:
        return []
    try:
        loaded = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(loaded, list):
        return []
    return [str(item) for item in loaded]


def _hash(text: str) -> str:
    """计算正文的 sha256。

    Args:
        text: 正文。

    Returns:
        十六进制摘要。
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _notify_changed(account: str) -> None:
    """通知 agent 侧该账号的用户 Skill 缓存失效。

    **失败不抛错**：Skill 已经落库了，通知失败只意味着
    「生效稍慢」（最多等一个 TTL），不是「写失败」。

    Args:
        account: 账号。
    """
    from app.clients.agent_client import AgentClient

    try:
        AgentClient().notify_skill_changed(account)
    except Exception:  # noqa: BLE001 - 通知失败不该让写操作失败
        logger.warning("通知 agent 用户 skill 变更失败（缓存将靠 TTL 自然过期）")


def _public(row: AgentSkill, *, with_body: bool = False) -> dict[str, Any]:
    """把记录转成对外字典。

    Args:
        row: 记录。
        with_body: 是否带上正文。

    Returns:
        对外字典。
    """
    result: dict[str, Any] = {
        "name": row.name,
        "description": row.description,
        "version": row.version,
        "scope": row.scope,
        "source": row.source,
        "source_url": row.source_url or "",
        "allowed_tools": _parse_tools(row.allowed_tools),
        "is_user": row.account is not None,
        "has_body": bool(row.body),
    }
    if with_body:
        result["body"] = row.body
    return result


__all__ = [
    "MAX_BODY_LENGTH",
    "MAX_DESCRIPTION_LENGTH",
    "MAX_NAME_LENGTH",
    "create_user_skill",
    "delete_market_skill",
    "delete_user_skill",
    "get_skill",
    "list_builtin_skills",
    "list_skills",
    "list_user_skills_for_account",
    "record_market_install",
    "register_builtin",
    "update_user_skill",
]
