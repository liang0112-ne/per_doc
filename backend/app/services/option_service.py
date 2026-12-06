"""系统配置（Option）业务逻辑。

职责边界：
- 声明可配置项清单（键名、标题、类型、默认值、是否公开）
- 读取配置值（缺省时回落到 ``settings``，即环境变量）
- 写入配置值（仅允许白名单键，按类型校验）
- 供其它模块在运行时查询「生效值」（如注册开关、上传限制）

本模块不感知 HTTP（不抛 ``HTTPException``、不 import ``Depends``），
响应组装由 ``app.api.options`` 与 ``app.api.admin`` 完成。

设计要点：

1. **``md_options`` 是运行时配置的权威源，``settings`` 只提供默认值**。
   后台改「允许注册 / 附件大小上限 / 上传后缀」必须立即改变行为，
   否则配置页就只是一个「看得见改不动」的摆设。
2. **配置项只允许白名单键写入**，避免前端传入任意键污染配置表。
3. **不缓存查询结果**：配置读取发生在注册、上传等低频路径上，
   直接查库可保证「改完立即生效」且多进程部署下不会读到陈旧值。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ValidationError
from app.models.option import Option

logger = logging.getLogger(__name__)

# 配置值类型
VALUE_TYPE_STRING = "string"
VALUE_TYPE_INT = "int"
VALUE_TYPE_BOOL = "bool"
VALUE_TYPE_LIST = "list"

# 布尔值的合法书写形式
_TRUE_VALUES = {"true", "1", "yes", "on"}
_FALSE_VALUES = {"false", "0", "no", "off"}


@dataclass(frozen=True)
class OptionSpec:
    """一个配置项的声明。

    Attributes:
        key: 配置键名（``md_options.option_key``）。
        title: 面向用户的中文标题。
        value_type: 值类型，决定校验与解析方式。
        default_factory: 默认值工厂，惰性求值以便读到当前配置。
        is_public: 是否允许匿名读取（公开接口只暴露公开项）。
    """

    key: str
    title: str
    value_type: str
    default_factory: Callable[[], str]
    is_public: bool = False


# 站点名称（公开）
def _default_site_name() -> str:
    return settings.site_name


def _default_site_description() -> str:
    return ""


def _default_logo() -> str:
    return ""


def _default_default_cover() -> str:
    return settings.default_cover


def _default_allow_register() -> str:
    return "true" if settings.allow_register else "false"


def _default_markdown_theme() -> str:
    return "theme__light"


def _default_max_upload_size() -> str:
    return str(settings.max_upload_size)


def _default_upload_extensions() -> str:
    return ",".join(settings.upload_extensions)


def _default_admin_accounts() -> str:
    return ""


def _default_export_font() -> str:
    """PDF 导出的中文字体文件路径。

    留空表示「按系统常见路径自动探测」，由导出器插件负责降级。
    """
    return settings.export_font or ""


# 配置项清单：新增配置项只改这里一处
OPTION_SPECS: tuple[OptionSpec, ...] = (
    OptionSpec(
        "site_name",
        "站点名称",
        VALUE_TYPE_STRING,
        _default_site_name,
        is_public=True,
    ),
    OptionSpec(
        "site_description",
        "首页公告",
        VALUE_TYPE_STRING,
        _default_site_description,
        is_public=True,
    ),
    OptionSpec(
        "logo",
        "站点 Logo",
        VALUE_TYPE_STRING,
        _default_logo,
        is_public=True,
    ),
    OptionSpec(
        "default_cover",
        "默认封面",
        VALUE_TYPE_STRING,
        _default_default_cover,
        is_public=True,
    ),
    OptionSpec(
        "allow_register",
        "允许注册",
        VALUE_TYPE_BOOL,
        _default_allow_register,
        is_public=True,
    ),
    OptionSpec(
        "markdown_theme",
        "Markdown 主题",
        VALUE_TYPE_STRING,
        _default_markdown_theme,
        is_public=True,
    ),
    OptionSpec(
        "max_upload_size",
        "附件大小上限（字节）",
        VALUE_TYPE_INT,
        _default_max_upload_size,
    ),
    OptionSpec(
        "upload_extensions",
        "允许上传的后缀",
        VALUE_TYPE_LIST,
        _default_upload_extensions,
    ),
    OptionSpec(
        "admin_accounts",
        "管理员账号",
        VALUE_TYPE_LIST,
        _default_admin_accounts,
    ),
    OptionSpec(
        "export_font",
        "PDF 导出字体路径",
        VALUE_TYPE_STRING,
        _default_export_font,
    ),
)


def spec_map() -> dict[str, OptionSpec]:
    """返回「配置键 → 配置声明」映射。"""
    return {spec.key: spec for spec in OPTION_SPECS}


def get_raw_value(db: Session, key: str) -> str | None:
    """读取配置的原始字符串值；未配置时返回 ``None``。"""
    option = db.scalar(select(Option).where(Option.option_key == key))
    if option is None:
        return None
    return option.option_value


def get_value(db: Session, key: str) -> str:
    """读取配置值；未配置时返回声明中的默认值。"""
    raw = get_raw_value(db, key)
    if raw is not None:
        return raw
    spec = spec_map().get(key)
    if spec is None:
        return ""
    return spec.default_factory()


def get_bool(db: Session, key: str) -> bool:
    """读取布尔型配置值。"""
    raw = get_value(db, key).strip().lower()
    if raw in _TRUE_VALUES:
        return True
    if raw in _FALSE_VALUES:
        return False
    spec = spec_map().get(key)
    if spec is None:
        return False
    return spec.default_factory().strip().lower() in _TRUE_VALUES


def get_int(db: Session, key: str) -> int:
    """读取整型配置值；非法时回落默认值。"""
    raw = get_value(db, key).strip()
    try:
        return int(raw)
    except ValueError:
        spec = spec_map().get(key)
        if spec is None:
            return 0
        try:
            return int(spec.default_factory().strip())
        except ValueError:
            return 0


def get_list(db: Session, key: str) -> list[str]:
    """读取列表型配置值（逗号分隔）。"""
    raw = get_value(db, key)
    return [item.strip() for item in raw.split(",") if item.strip()]


def is_register_allowed(db: Session) -> bool:
    """判定站点当前是否开放注册。

    注册开关的权威源是 ``md_options.allow_register``（后台可改），
    ``settings.allow_register`` 只是初始默认值。

    Args:
        db: 数据库会话。

    Returns:
        允许注册返回 True。
    """
    return get_bool(db, "allow_register")


def is_admin_account(db: Session, account: str) -> bool:
    """判定账号是否在管理员白名单中。

    per_doc 已裁剪角色矩阵，后台准入靠「管理员账号白名单」这一轻量机制，
    避免任何注册用户都能禁用他人、重置他人密码。

    Args:
        db: 数据库会话。
        account: 账号名。

    Returns:
        在白名单中返回 True。
    """
    if not account:
        return False
    allowed = {item.lower() for item in get_list(db, "admin_accounts")}
    return account.lower() in allowed


def list_option_values(db: Session) -> list[dict[str, object]]:
    """列出全部配置项及其当前值。

    除声明过的配置项外，表中可能存在存量遗留的键（迁移导入产生），
    这些键会被一并返回以便查看，但不允许通过接口修改。

    Returns:
        配置项描述列表，每项含 ``option_key`` / ``option_value`` / ``title``
        / ``value_type`` / ``is_public`` / ``editable``。
    """
    rows = {option.option_key: option for option in db.scalars(select(Option)).all()}
    specs = spec_map()

    items: list[dict[str, object]] = []
    for spec in OPTION_SPECS:
        row = rows.get(spec.key)
        items.append(
            {
                "option_key": spec.key,
                "option_value": row.option_value if row is not None else spec.default_factory(),
                "title": spec.title,
                "value_type": spec.value_type,
                "is_public": spec.is_public,
                "editable": True,
            }
        )

    for key, row in rows.items():
        if key in specs:
            continue
        items.append(
            {
                "option_key": key,
                "option_value": row.option_value,
                "title": key,
                "value_type": VALUE_TYPE_STRING,
                "is_public": False,
                "editable": False,
            }
        )
    return items


def public_options(db: Session) -> dict[str, object]:
    """返回公开配置项（匿名可读）。

    只暴露与展示相关的项；管理员账号白名单、上传限制等属于内部配置，
    不允许匿名读取。
    """
    result: dict[str, object] = {}
    for spec in OPTION_SPECS:
        if not spec.is_public:
            continue
        result[spec.key] = _typed_value(db, spec)
    return result


def update_options(db: Session, values: dict[str, str]) -> list[dict[str, object]]:
    """批量更新配置项。

    只接受声明过的键；每个值按声明的类型校验，非法值直接拒绝，
    避免把脏数据写进配置表导致后续读取行为不可预期。

    Args:
        db: 数据库会话。
        values: ``配置键 → 配置值``。

    Returns:
        更新后的全部配置项列表。

    Raises:
        ValidationError: 包含未知配置键或值非法。
    """
    specs = spec_map()
    normalized: dict[str, str] = {}
    for key, value in values.items():
        spec = specs.get(key)
        if spec is None:
            raise ValidationError(f"未知配置项：{key}")
        normalized[key] = _normalize_value(spec, value)

    for key, value in normalized.items():
        option = db.scalar(select(Option).where(Option.option_key == key))
        if option is None:
            db.add(Option(option_key=key, option_value=value))
        else:
            option.option_value = value
    db.commit()
    logger.info("系统配置已更新 (keys=%s)", ",".join(sorted(normalized)))
    return list_option_values(db)


def ensure_default_options(db: Session) -> int:
    """写入缺失的默认配置项。

    只补齐缺失项，不覆盖已有配置（避免初始化脚本把后台改过的值刷回去）。

    Args:
        db: 数据库会话。

    Returns:
        新增的配置项条数。
    """
    created = 0
    for spec in OPTION_SPECS:
        exists = db.scalar(select(Option.option_id).where(Option.option_key == spec.key))
        if exists is not None:
            continue
        db.add(Option(option_key=spec.key, option_value=spec.default_factory()))
        created += 1
    if created:
        db.commit()
        logger.info("默认配置项写入完成，新增 %s 条", created)
    return created


def _typed_value(db: Session, spec: OptionSpec) -> object:
    """按声明类型读取配置值。"""
    if spec.value_type == VALUE_TYPE_BOOL:
        return get_bool(db, spec.key)
    if spec.value_type == VALUE_TYPE_INT:
        return get_int(db, spec.key)
    if spec.value_type == VALUE_TYPE_LIST:
        return get_list(db, spec.key)
    return get_value(db, spec.key)


def _normalize_value(spec: OptionSpec, value: str) -> str:
    """按声明类型校验并归一化配置值。

    Raises:
        ValidationError: 值不符合该配置项的类型要求。
    """
    text = (value or "").strip()
    if spec.value_type == VALUE_TYPE_BOOL:
        lowered = text.lower()
        if lowered in _TRUE_VALUES:
            return "true"
        if lowered in _FALSE_VALUES:
            return "false"
        raise ValidationError(f"「{spec.title}」只能是 true 或 false")
    if spec.value_type == VALUE_TYPE_INT:
        try:
            number = int(text)
        except ValueError as exc:
            raise ValidationError(f"「{spec.title}」必须是整数") from exc
        if number < 0:
            raise ValidationError(f"「{spec.title}」不能为负数")
        return str(number)
    if spec.value_type == VALUE_TYPE_LIST:
        items = [item.strip() for item in text.split(",") if item.strip()]
        return ",".join(items)
    return text
