"""存量表 → per_doc 表的字段映射规则。

本模块只放**纯函数**：输入一行源数据，输出一个中间字典（尚未落库）。
落库由 ``runner`` 负责，ORM 细节不进入这里。

映射要点：

===========  ==================================================
源表          目标表
===========  ==================================================
members      members
books        spaces
documents    documents
document_history  document_history
attachment   attachments
options      options
logs         logs
===========  ==================================================

几处口径差异在此统一处理：

1. ``md_books.item_id`` 是外键，per_doc 降级为字符串字段 ``group_name``，
   需查 ``md_itemsets`` 拿名称
2. ``md_books.book_password`` 存明文，per_doc 存 Argon2id 哈希
3. ``md_documents.version`` / ``md_document_history.version`` 存 Unix 时间戳，
   per_doc 是不递增版本号（乐观锁依据），需按时间顺序重编号
4. 存量没有 per_doc 的「库根节点」，需补一个 ``identify = root`` 的挂载点，
   原 ``parent_id = 0`` 的文档改挂到根节点下
5. 存量 ``md_documents.release`` 存渲染后的 HTML，per_doc 统一为
   「Markdown 源码 + 渲染 HTML」两列
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.core.security import hash_password

# 存量库的时间字段格式
_LEGACY_DATETIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%d",
)


def to_datetime(value: Any) -> datetime | None:
    """把源库的时间值规范化为 ``datetime``。

    存量库用 SQLite 存时间，读出来是字符串（形如 ``2026-01-01 10:00:00``），
    而目标表的列是 ``DateTime``，直接写字符串会触发类型错误。

    Args:
        value: 源值，可能是 ``datetime``、字符串或 ``None``。

    Returns:
        解析后的 ``datetime``；无法解析时返回 ``None``。
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    for fmt in _LEGACY_DATETIME_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


# 存量用户角色：0 超级管理员 / 1 管理员 / 2 普通用户 / 3 只读用户
LEGACY_ROLE_SUPER = 0
LEGACY_ROLE_ADMIN = 1

# 存量文档库状态：0 正常 / 1 已删除
LEGACY_BOOK_STATUS_NORMAL = 0

# per_doc 的库根节点标识，与 ``space_service`` 建库时写入的保持一致
ROOT_DOCUMENT_IDENTIFY = "root"

# 存量配置键 → per_doc 配置键
#
# 未列出的键（ENABLE_DOCUMENT_HISTORY / ENABLED_CAPTCHA / ENABLE_ANONYMOUS /
# site_beian / language）在 per_doc 没有对应配置项，直接丢弃 ——
# 否则它们会以「未知键」的形式出现在后台配置列表里，只读不可编辑。
OPTION_KEY_MAP: dict[str, str] = {
    "ENABLED_REGISTER": "allow_register",
    "SITE_NAME": "site_name",
    "site_description": "site_description",
}

# 存量日志类别 → per_doc 操作名
LOG_CATEGORY_MAP: dict[str, str] = {
    "operate": "操作日志",
    "system": "系统日志",
    "exception": "异常日志",
    "document": "文档操作",
}


def map_member(row: dict[str, Any]) -> dict[str, Any]:
    """映射用户行。

    密码**原样保留**存量哈希：per_doc 的 ``verify_password`` 已兼容该格式，
    用户首次登录时由 ``auth_service`` 自动升级为 Argon2id。
    """
    return {
        "account": row.get("account") or "",
        "real_name": row.get("real_name") or "",
        "password": row.get("password") or "",
        "email": row.get("email") or None,
        "phone": row.get("phone") or None,
        "avatar": row.get("avatar") or None,
        # 存量 status：0 启用 / 1 禁用，与 per_doc 口径一致
        "status": int(row.get("status") or 0),
        "create_time": to_datetime(row.get("create_time")),
        "last_login_time": to_datetime(row.get("last_login_time")),
    }


def is_admin_member(row: dict[str, Any]) -> bool:
    """判断存量用户是否应进入 per_doc 的管理员白名单。

    per_doc 已裁剪角色矩阵（只有「登录 / 游客」两种身份），
    后台准入靠 ``md_options.admin_accounts`` 白名单实现。
    存量角色 0 / 1（超管 / 管理员）映射为白名单成员。
    """
    return int(row.get("role") or 0) in {LEGACY_ROLE_SUPER, LEGACY_ROLE_ADMIN}


def map_space(
    row: dict[str, Any],
    group_name: str,
    cover: str | None,
) -> dict[str, Any]:
    """映射文档库行。

    Args:
        row: 源 ``md_books`` 行。
        group_name: 由 ``item_id`` 查 ``md_itemsets`` 得到的分组名。
        cover: 已重写后的封面路径（可能为 ``None``）。

    Returns:
        待写入 ``md_spaces`` 的字段字典。
    """
    is_private = 1 if int(row.get("privately_owned") or 0) == 1 else 0
    plain_password = (row.get("book_password") or "").strip()

    return {
        "space_name": row.get("book_name") or "",
        "identify": row.get("identify") or "",
        "group_name": group_name,
        "description": row.get("description") or "",
        "cover": cover,
        "editor": row.get("editor") or "markdown",
        "theme": row.get("theme") or "default",
        "is_private": is_private,
        # 存量存明文，per_doc 存 Argon2id 哈希；迁移后用户用原密码即可访问
        "password": hash_password(plain_password) if plain_password else None,
        "auto_save": 1 if int(row.get("auto_save") or 0) == 1 else 0,
        "history_count": int(row.get("history_count") or 0),
        "order_index": int(row.get("order_index") or 0),
        "member_id": int(row.get("member_id") or 0),
        "create_time": to_datetime(row.get("create_time")),
        "modify_time": to_datetime(row.get("modify_time")),
    }


def map_document(
    row: dict[str, Any],
    space_id: int,
    markdown: str,
    content: str,
) -> dict[str, Any]:
    """映射文档行。

    Args:
        row: 源 ``md_documents`` 行。
        space_id: 目标文档库 id。
        markdown: 迁移后的 Markdown 源码。
        content: 迁移后的渲染 HTML。

    Returns:
        待写入 ``md_documents`` 的字段字典。
    """
    return {
        "document_name": row.get("document_name") or "",
        "identify": row.get("identify") or "",
        "space_id": space_id,
        "parent_id": int(row.get("parent_id") or 0),
        "order_sort": int(row.get("order_sort") or 0),
        "markdown": markdown,
        "content": content,
        "markdown_theme": row.get("markdown_theme") or "theme__light",
        "view_count": int(row.get("view_count") or 0),
        "create_time": to_datetime(row.get("create_time")),
        "member_id": int(row.get("member_id") or 0),
        "modify_time": to_datetime(row.get("modify_time")),
        "modify_at": int(row.get("modify_at") or 0),
        "is_open": int(row.get("is_open") or 0),
    }


def map_history(row: dict[str, Any], document_id: int, version: int) -> dict[str, Any]:
    """映射历史版本行。

    Args:
        row: 源 ``md_document_history`` 行。
        document_id: 目标文档 id。
        version: 重编号后的版本号（从 1 开始递增）。

    Returns:
        待写入 ``md_document_history`` 的字段字典。
    """
    return {
        "document_id": document_id,
        "document_name": row.get("document_name") or None,
        "parent_id": int(row.get("parent_id") or 0),
        "markdown": row.get("markdown") or None,
        "content": row.get("content") or None,
        "action": row.get("action") or "modify",
        "action_name": row.get("action_name") or None,
        "member_id": int(row.get("member_id") or 0),
        "modify_time": to_datetime(row.get("modify_time")),
        "modify_at": int(row.get("modify_at") or 0),
        "version": version,
        "is_open": int(row.get("is_open") or 0),
    }


def map_attachment(row: dict[str, Any], space_id: int, document_id: int | None) -> dict[str, Any]:
    """映射附件行。

    Args:
        row: 源 ``md_attachment`` 行。
        space_id: 目标文档库 id。
        document_id: 目标文档 id；``None`` 表示库级附件。

    Returns:
        待写入 ``md_attachments`` 的字段字典。
    """
    return {
        "space_id": space_id,
        "document_id": document_id,
        "file_name": row.get("file_name") or "",
        "file_path": row.get("file_path") or "",
        "file_size": float(row.get("file_size") or 0),
        "file_ext": row.get("file_ext") or None,
        "create_time": to_datetime(row.get("create_time")),
        "create_at": int(row.get("create_at") or 0),
    }


def map_option(row: dict[str, Any]) -> tuple[str, str] | None:
    """映射配置项。

    Args:
        row: 源 ``md_options`` 行。

    Returns:
        ``(目标键, 目标值)``；该键无对应配置项时返回 ``None``。
    """
    source_key = row.get("option_name") or ""
    target_key = OPTION_KEY_MAP.get(source_key)
    if target_key is None:
        return None
    value = row.get("option_value")
    return target_key, "" if value is None else str(value)


def map_log(row: dict[str, Any], username: str | None) -> dict[str, Any]:
    """映射操作日志行。

    存量 ``category`` 是类别（operate / system / exception），
    ``content`` 是描述文本，per_doc 对应 ``action`` / ``detail``。
    """
    category = (row.get("category") or "system").strip().lower()
    content = row.get("content") or ""
    action = LOG_CATEGORY_MAP.get(category, "操作日志")
    if content:
        action = f"{action}·{content[:60]}"
    return {
        "user_id": int(row.get("member_id") or 0),
        "username": username,
        "action": action,
        "detail": content or None,
        "ip": row.get("ip_address") or None,
        "create_time": to_datetime(row.get("create_time")),
    }


def is_book_alive(row: dict[str, Any]) -> bool:
    """判断存量文档库是否需要迁移。

    存量 ``status = 1`` 表示已删除，per_doc 无对应状态位（删除即删除），
    故跳过并计入报告的「跳过」列。
    """
    return int(row.get("status") or 0) == LEGACY_BOOK_STATUS_NORMAL
