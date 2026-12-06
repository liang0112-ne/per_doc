"""智能体配置服务：模型档案 + 其它分组的读写、校验与脱敏。

**职责边界**：
- 模型档案的增删改查、连通性测试数据准备；
- 其它分组（检索 / 智能体 / 记忆 / 沙箱 / 联网搜索）的默认值与校验；
- 对外输出时的**脱敏**（规则 A13）；
- 为内部通道生成**带明文 Key** 的配置快照。

本模块不感知 HTTP（不抛 ``HTTPException``、不 import ``Depends``），
响应组装由 ``app.api.admin_agent`` 与 ``app.api.internal_agent`` 完成。

**为什么 Key 的加密放在 service 层**：加解密是业务规则的一部分
（密钥派生、脱敏口径、「空值表示不修改」的语义），
放在 api 层会让同一套规则散落在多个入口。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import secret
from app.core.exceptions import NotFoundError, ValidationError
from app.models.agent_setting import AgentSetting

logger = logging.getLogger(__name__)

# 配置分组键
GROUP_MODEL_PROFILES = "model_profiles"
GROUP_RETRIEVAL = "retrieval"
GROUP_AGENT = "agent"
GROUP_MEMORY = "memory"
GROUP_SANDBOX = "sandbox"
GROUP_WEB_SEARCH = "web_search"

# 需要透传给 agent 服务的分组（顺序即下发顺序，便于人工核对）
EXPORTED_GROUPS = (
    GROUP_RETRIEVAL,
    GROUP_AGENT,
    GROUP_MEMORY,
    GROUP_SANDBOX,
    GROUP_WEB_SEARCH,
)

# 档案 id 允许的字符：字母、数字、连字符、下划线
_PROFILE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,100}$")

# 脱敏值的固定前缀（与 ``app.core.secret.mask`` 输出一致）
_MASK_PREFIX = "****"


@dataclass(frozen=True)
class SettingSpec:
    """一个分组内单个配置项的声明。

    Attributes:
        key: 配置键名。
        title: 面向用户的中文标题。
        value_type: 值类型（``bool`` / ``int`` / ``float`` / ``str`` / ``list``）。
        default: 默认值。
        minimum: 数值型下界；非数值型为 ``None``。
        maximum: 数值型上界；非数值型为 ``None``。
        secret: 该项是否为**机密**（API Key 一类）。
        purpose: 机密项的密钥派生用途标签；非机密项为 ``None``。
    """

    key: str
    title: str
    value_type: str
    default: Any
    minimum: float | None = None
    maximum: float | None = None
    secret: bool = False
    purpose: str | None = None


@dataclass(frozen=True)
class GroupSpec:
    """一个配置分组的声明。

    Attributes:
        name: 分组键名。
        title: 分组中文标题。
        specs: 组内配置项清单。
        editable: 是否允许通过管理接口修改（``model_profiles`` 走独立接口）。
    """

    name: str
    title: str
    specs: tuple[SettingSpec, ...] = field(default_factory=tuple)
    editable: bool = True


def _spec(
    key: str,
    title: str,
    value_type: str,
    default: Any,
    minimum: float | None = None,
    maximum: float | None = None,
    secret: bool = False,
    purpose: str | None = None,
) -> SettingSpec:
    """构造配置项声明的便捷函数。"""
    return SettingSpec(
        key=key,
        title=title,
        value_type=value_type,
        default=default,
        minimum=minimum,
        maximum=maximum,
        secret=secret,
        purpose=purpose,
    )


# 各分组的配置项清单（新增配置项只改这里一处）
GROUP_SPECS: tuple[GroupSpec, ...] = (
    GroupSpec(
        name=GROUP_RETRIEVAL,
        title="检索",
        specs=(
            _spec("enable_vector", "启用向量检索", "bool", True),
            _spec("embedding_provider", "嵌入提供方", "str", "local"),
            _spec("embedding_model", "嵌入模型", "str", "BAAI/bge-small-zh-v1.5"),
            _spec("embedding_base_url", "嵌入 API 地址", "str", ""),
            _spec(
                "embedding_api_key",
                "嵌入 API Key",
                "str",
                "",
                secret=True,
                purpose=secret.PURPOSE_EMBEDDING_API_KEY,
            ),
            _spec("chunk_strategy", "切片策略", "str", "structure"),
            _spec("chunk_size", "切片长度", "int", 600, minimum=64, maximum=8000),
            _spec("chunk_overlap", "切片重叠", "int", 100, minimum=0, maximum=4000),
            _spec("separators", "自定义分隔符", "list", ["\n## ", "\n\n"]),
            _spec("top_k", "召回条数", "int", 8, minimum=1, maximum=100),
            _spec("rrf_k", "RRF 平滑常数", "int", 60, minimum=1, maximum=1000),
            _spec("min_score", "降权阈值", "float", 0.0, minimum=0.0, maximum=1.0),
            _spec(
                "vector_index_max_mb",
                "向量索引内存上限（MB）",
                "int",
                256,
                minimum=16,
                maximum=8192,
            ),
        ),
    ),
    GroupSpec(
        name=GROUP_AGENT,
        title="智能体",
        specs=(
            _spec("write_mode_default", "写模式默认", "str", "manual"),
            _spec("approval_ttl", "审批超时（秒）", "int", 3600, minimum=60, maximum=86400),
            _spec("max_tool_steps", "单轮工具调用上限", "int", 8, minimum=1, maximum=64),
            _spec("max_model_calls", "单轮模型调用上限", "int", 12, minimum=1, maximum=64),
            _spec("max_context_documents", "最大上下文文档数", "int", 8, minimum=1, maximum=64),
        ),
    ),
    GroupSpec(
        name=GROUP_MEMORY,
        title="记忆",
        specs=(
            _spec("enabled", "启用记忆", "bool", True),
            _spec("warm_char_limit", "WARM 字符上限", "int", 4000, minimum=0, maximum=100000),
            _spec("forget_threshold", "遗忘阈值", "float", 0.2, minimum=0.0, maximum=1.0),
            _spec("retention_days", "记忆保留天数", "int", 90, minimum=1, maximum=3650),
        ),
    ),
    GroupSpec(
        name=GROUP_SANDBOX,
        title="沙箱",
        specs=(
            _spec("enabled", "启用沙箱", "bool", True),
            _spec("timeout", "脚本超时（秒）", "int", 30, minimum=1, maximum=600),
            _spec("max_memory_mb", "内存上限（MB）", "int", 256, minimum=32, maximum=4096),
            _spec("max_output_bytes", "输出上限（字节）", "int", 1048576, minimum=1024),
            _spec("breaker_threshold", "熔断阈值", "int", 5, minimum=1, maximum=100),
        ),
    ),
    GroupSpec(
        name=GROUP_WEB_SEARCH,
        title="联网搜索",
        specs=(
            _spec("provider", "搜索后端", "str", "builtin"),
            _spec(
                "external_api_key",
                "外部搜索 API Key",
                "str",
                "",
                secret=True,
                purpose=secret.PURPOSE_WEB_SEARCH_API_KEY,
            ),
            _spec("timeout", "搜索超时（秒）", "int", 20, minimum=1, maximum=300),
            _spec("max_calls", "单轮调用上限", "int", 3, minimum=1, maximum=20),
        ),
    ),
)


def group_spec_map() -> dict[str, GroupSpec]:
    """返回「分组名 → 分组声明」映射。"""
    return {spec.name: spec for spec in GROUP_SPECS}


# 机密项落库时的密文前缀
#
# **为什么要前缀**：分组是「扁平 KV JSON」，同一个键可能被不同来源写入
# （后台表单、脚本、迁移）。加前缀后可以**无歧义地**判断某个值是密文还是
# 明文，从而做到「加密存、明文取」，同时兼容历史上已落库的明文值
# （没有前缀 → 视为明文，不去解密，也不报错）。
_SECRET_PREFIX = "enc:"  # noqa: S105 - 这是密文标记前缀，不是口令


def _is_ciphertext(value: str) -> bool:
    """判断一个值是否为带前缀的密文。"""
    return value.startswith(_SECRET_PREFIX)


def _encrypt_secret(spec: SettingSpec, value: str) -> str:
    """把机密项的明文转成待落库的密文。

    Args:
        spec: 配置项声明。
        value: 用户提交的明文（可能已是密文或脱敏值）。

    Returns:
        待落库的值；空串保持为空串，明文转密文，其余原样返回。
    """
    if not spec.secret or value == "":
        return value
    if _is_ciphertext(value):
        return value
    if value.startswith(_MASK_PREFIX):
        # 脱敏值回传（形如 ``****abcd``）—— 视为「不修改」，交由调用方保留原值
        return value
    purpose = spec.purpose or secret.PURPOSE_MODEL_API_KEY
    try:
        return _SECRET_PREFIX + secret.encrypt(value, purpose=purpose)
    except ValidationError:
        # 主密钥未配置时**不允许**把明文落库（fail-closed）
        logger.error("机密配置项 %s 未能加密（主密钥未配置），已拒绝写入", spec.key)
        raise


def _decrypt_secret(spec: SettingSpec, value: str) -> str:
    """把机密项的密文还原成明文。

    Args:
        spec: 配置项声明。
        value: 落库的值。

    Returns:
        明文；非机密项、历史明文值原样返回。
    """
    if not spec.secret or not _is_ciphertext(value):
        return value
    purpose = spec.purpose or secret.PURPOSE_MODEL_API_KEY
    try:
        return secret.decrypt(value[len(_SECRET_PREFIX) :], purpose=purpose)
    except ValidationError:
        logger.warning("机密配置项 %s 的密文无法解密", spec.key)
        return ""


def _resolve_group_secret(spec: SettingSpec, stored: Any, raw: Any) -> str:
    """解析机密项的入参，返回**待落库的密文**。

    Args:
        spec: 配置项声明。
        stored: 库里已有的值（密文或历史明文）。
        raw: 请求里的值。

    Returns:
        待落库的值。

    Raises:
        ValidationError: 主密钥未配置导致无法加密。
    """
    current = str(stored or "")
    if raw is None:
        return current
    trimmed = str(raw).strip()
    if trimmed == "":
        # 空串 → 清空（管理员显式清空密钥）
        return ""
    if trimmed.startswith(_MASK_PREFIX):
        # 脱敏值回传 → 保留原值
        return current
    if _is_ciphertext(trimmed):
        return trimmed
    return _encrypt_secret(spec, trimmed)


# --------------------------------------------------------------------------
# 底层存取
# --------------------------------------------------------------------------


def _load_row(db: Session, group: str) -> AgentSetting | None:
    """读取分组的数据库行。"""
    return db.scalar(select(AgentSetting).where(AgentSetting.setting_key == group))


def read_group_raw(db: Session, group: str) -> dict[str, Any]:
    """读取分组的原始内容（不做默认值回落）。

    Args:
        db: 数据库会话。
        group: 分组名。

    Returns:
        分组内容字典；未配置或内容非法时返回空字典。
    """
    row = _load_row(db, group)
    if row is None or not row.setting_value:
        return {}
    try:
        payload = json.loads(row.setting_value)
    except (TypeError, ValueError):
        # 内容损坏时按「未配置」处理，而不是让整页配置打不开
        logger.warning("智能体配置分组 %s 的内容不是合法 JSON，已忽略", group)
        return {}
    if not isinstance(payload, dict):
        return {}
    return payload


def write_group_raw(db: Session, group: str, values: dict[str, Any]) -> None:
    """写入分组的原始内容（不校验）。

    Args:
        db: 数据库会话。
        group: 分组名。
        values: 分组内容。
    """
    row = _load_row(db, group)
    payload = json.dumps(values, ensure_ascii=False)
    if row is None:
        db.add(AgentSetting(setting_key=group, setting_value=payload))
    else:
        row.setting_value = payload


# --------------------------------------------------------------------------
# 模型档案
# --------------------------------------------------------------------------


def _profile_id(payload_id: str | None, name: str) -> str:
    """生成或校验档案标识。

    新增时用「名称 slug + 短随机后缀」生成 —— 加随机后缀是为了
    允许存在两个同名档案（不同提供方），slug 相同也不冲突。
    """
    if payload_id:
        trimmed = payload_id.strip()
        if not _PROFILE_ID_PATTERN.fullmatch(trimmed):
            raise ValidationError("档案标识只能包含字母、数字、连字符与下划线")
        return trimmed
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-").lower() or "profile"
    return f"{slug[:60]}-{uuid.uuid4().hex[:6]}"


def list_profiles(db: Session) -> list[dict[str, Any]]:
    """列出全部模型档案（**Key 已脱敏**）。

    Args:
        db: 数据库会话。

    Returns:
        档案列表；``api_key`` 字段被替换为脱敏串，另带 ``has_api_key`` 标记。
    """
    profiles = read_group_raw(db, GROUP_MODEL_PROFILES).get("profiles", [])
    result: list[dict[str, Any]] = []
    for item in profiles:
        if not isinstance(item, dict):
            continue
        result.append(_masked(item))
    return result


def _public_profile(item: dict[str, Any]) -> dict[str, Any]:
    """把档案原始字典转成可对外的形态（去掉密文）。"""
    return {
        "id": str(item.get("id", "")),
        "name": str(item.get("name", "")),
        "base_url": str(item.get("base_url", "")),
        "model": str(item.get("model", "")),
        "provider": str(item.get("provider", "openai_compat")),
        "temperature": float(item.get("temperature", 0.3)),
        "max_tokens": int(item.get("max_tokens", 4096)),
        "timeout": int(item.get("timeout", 60)),
        "supports_tools": bool(item.get("supports_tools", True)),
        "is_default": bool(item.get("is_default", False)),
        "is_active": bool(item.get("is_active", True)),
    }


def get_profile(db: Session, profile_id: str) -> dict[str, Any]:
    """读取单个模型档案（含**明文** API Key）。

    仅供内部通道下发与连通性测试使用 —— 调用方不得把明文 Key 返回给前端。

    Args:
        db: 数据库会话。
        profile_id: 档案标识。

    Returns:
        档案字典，``api_key`` 为明文。

    Raises:
        NotFoundError: 档案不存在。
    """
    profiles = read_group_raw(db, GROUP_MODEL_PROFILES).get("profiles", [])
    for item in profiles:
        if isinstance(item, dict) and str(item.get("id")) == profile_id:
            encrypted = str(item.get("api_key", ""))
            plain = ""
            if encrypted:
                try:
                    plain = secret.decrypt(encrypted)
                except ValidationError:
                    logger.warning("模型档案 %s 的 API Key 无法解密", profile_id)
            return {**_public_profile(item), "api_key": plain}
    raise NotFoundError("模型档案不存在")


def upsert_profile(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """保存一个模型档案（新增或更新）。

    **API Key 的三种入参语义**（见 ``app.schemas.agent_settings`` 顶部说明）：

    - ``None`` / 空串 → 保留原 Key；
    - 以 ``****`` 开头 → 脱敏值，同样保留原 Key；
    - 其它 → 视为新 Key，加密后覆盖。

    Args:
        db: 数据库会话。
        payload: 档案字段（已通过 schema 校验）。

    Returns:
        脱敏后的档案字典。

    Raises:
        ValidationError: 档案 id 冲突、Key 缺失等。
    """
    profiles = list(read_group_raw(db, GROUP_MODEL_PROFILES).get("profiles", []))
    profile_id = _profile_id(payload.get("id"), str(payload.get("name", "")))
    index = next(
        (i for i, item in enumerate(profiles) if isinstance(item, dict) and item.get("id") == profile_id),
        None,
    )
    existing = profiles[index] if index is not None else None
    if existing is None and payload.get("id"):
        # 显式给了 id 但库里没有 —— 可能是拼错，也可能是想改 id。
        # 统一按「新增」处理更安全：不允许静默改 id（会让 agent 侧的引用失效）。
        raise NotFoundError("模型档案不存在")

    new_key = _resolve_api_key(payload.get("api_key"), existing)
    if new_key is None:
        raise ValidationError("该档案尚未配置 API Key")

    record = {
        "id": profile_id,
        "name": str(payload["name"]),
        "base_url": str(payload["base_url"]),
        "api_key": new_key,
        "model": str(payload["model"]),
        "provider": str(payload.get("provider", "openai_compat")),
        "temperature": float(payload.get("temperature", 0.3)),
        "max_tokens": int(payload.get("max_tokens", 4096)),
        "timeout": int(payload.get("timeout", 60)),
        "supports_tools": bool(payload.get("supports_tools", True)),
        "is_default": bool(payload.get("is_default", False)),
        "is_active": bool(payload.get("is_active", True)),
    }
    if index is None:
        profiles.append(record)
    else:
        profiles[index] = record
    write_group_raw(db, GROUP_MODEL_PROFILES, {"profiles": profiles})
    _normalize_default(db, profiles, keep_id=profile_id)
    db.commit()
    logger.info("模型档案已保存 (id=%s)", profile_id)
    return _masked(record)


def _masked(record: dict[str, Any]) -> dict[str, Any]:
    """把内部档案记录转为脱敏输出。"""
    plain = ""
    if record.get("api_key"):
        try:
            plain = secret.decrypt(str(record["api_key"]))
        except ValidationError:
            plain = ""
    return {**_public_profile(record), "api_key_masked": secret.mask(plain), "has_api_key": bool(plain)}


def _resolve_api_key(raw: str | None, existing: dict[str, Any] | None) -> str | None:
    """解析 API Key 入参，返回**待落库的密文**。

    Args:
        raw: 请求里的 Key。
        existing: 已存在的档案记录（新增时为 ``None``）。

    Returns:
        密文；「不修改」时返回原密文；新增且未提供 Key 时返回 ``None``。
    """
    original = str(existing.get("api_key", "")) if existing else ""
    if raw is None:
        return original or None
    trimmed = raw.strip()
    if not trimmed:
        return original or None
    if trimmed.startswith("****"):
        # 脱敏值回传 —— 视为「不修改」
        return original or None
    return secret.encrypt(trimmed)


def _normalize_default(db: Session, profiles: list[Any], keep_id: str | None = None) -> None:
    """保证「默认档案」至多一个。

    多个默认档案会让「用哪个模型」变得不确定（规则：配置必须能唯一确定行为）。
    因此把**刚保存的**档案提为唯一默认，其余降级。

    Args:
        db: 数据库会话。
        profiles: 档案列表。
        keep_id: 需要保留默认标记的档案标识；为空时保留最后一个默认档案。
    """
    defaults = [
        item
        for item in profiles
        if isinstance(item, dict) and item.get("is_default")
    ]
    if len(defaults) <= 1:
        return
    keep: dict[str, Any] | None = None
    if keep_id:
        keep = next(
            (item for item in defaults if item.get("id") == keep_id),
            None,
        )
    if keep is None:
        keep = defaults[-1]
    for item in defaults:
        if item is not keep:
            item["is_default"] = False
    keep["is_default"] = True
    write_group_raw(db, GROUP_MODEL_PROFILES, {"profiles": profiles})


def delete_profile(db: Session, profile_id: str) -> None:
    """删除一个模型档案。

    Args:
        db: 数据库会话。
        profile_id: 档案标识。

    Raises:
        NotFoundError: 档案不存在。
    """
    profiles = read_group_raw(db, GROUP_MODEL_PROFILES).get("profiles", [])
    remaining = [
        item
        for item in profiles
        if not (isinstance(item, dict) and item.get("id") == profile_id)
    ]
    if len(remaining) == len(profiles):
        raise NotFoundError("模型档案不存在")
    write_group_raw(db, GROUP_MODEL_PROFILES, {"profiles": remaining})
    db.commit()
    logger.info("模型档案已删除 (id=%s)", profile_id)


# --------------------------------------------------------------------------
# 其它分组
# --------------------------------------------------------------------------


def get_group_values(db: Session, group: str, *, reveal: bool = False) -> dict[str, Any]:
    """读取一个分组的生效配置（默认值 + 已保存值）。

    **机密项的处理**（``embedding_api_key`` / ``external_api_key``）：

    - ``reveal=False``（默认）→ 返回**脱敏值**（``****abcd``），用于后台展示；
    - ``reveal=True`` → 返回**明文**，只允许内部通道下发时使用（规则 A13）。

    历史明文值（没有加密前缀）会被原样当作明文处理，因此升级不需要数据迁移。

    Args:
        db: 数据库会话。
        group: 分组名。
        reveal: 是否返回机密项的明文。

    Returns:
        分组配置字典；未知分组返回空字典。

    Raises:
        NotFoundError: 分组不存在。
    """
    spec = group_spec_map().get(group)
    if spec is None:
        raise NotFoundError("配置分组不存在")
    stored = read_group_raw(db, group)
    values: dict[str, Any] = {}
    for item in spec.specs:
        raw = stored.get(item.key, item.default)
        if item.secret:
            plain = _decrypt_secret(item, str(raw or ""))
            values[item.key] = plain if reveal else secret.mask(plain)
        else:
            values[item.key] = raw
    return values


def update_group_values(db: Session, group: str, values: dict[str, Any]) -> dict[str, Any]:
    """更新一个分组的配置。

    **机密项的入参语义**（与模型档案的 ``api_key`` 一致）：

    - 以 ``****`` 开头（脱敏值）→ 保留原值，不修改；
    - 空串 → **清空**该机密项；
    - 其它 → 视为新值，加密后覆盖。

    Args:
        db: 数据库会话。
        group: 分组名。
        values: 待写入的键值对；只接受该分组声明过的键。

    Returns:
        更新后的完整分组配置。

    Raises:
        NotFoundError: 分组不存在。
        ValidationError: 含未知键或值类型 / 范围非法。
    """
    spec = group_spec_map().get(group)
    if spec is None:
        raise NotFoundError("配置分组不存在")
    declared = {item.key: item for item in spec.specs}
    existing = read_group_raw(db, group)
    normalized: dict[str, Any] = {}
    for key, value in values.items():
        item = declared.get(key)
        if item is None:
            raise ValidationError(f"未知配置项：{key}")
        if item.secret:
            normalized[key] = _resolve_group_secret(item, existing.get(key, ""), value)
            continue
        normalized[key] = _normalize_value(item, value)
    merged = {**existing, **normalized}
    write_group_raw(db, group, merged)
    db.commit()
    logger.info("智能体配置分组已更新 (group=%s keys=%s)", group, ",".join(sorted(normalized)))
    return get_group_values(db, group)


def _normalize_value(spec: SettingSpec, value: Any) -> Any:
    """按声明校验并归一化配置值。

    Args:
        spec: 配置项声明。
        value: 待校验的值。

    Returns:
        归一化后的值。

    Raises:
        ValidationError: 类型不匹配或超出取值范围。
    """
    if spec.value_type == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"true", "1", "yes", "on"}:
                return True
            if lowered in {"false", "0", "no", "off"}:
                return False
        raise ValidationError(f"「{spec.title}」只能是布尔值")
    if spec.value_type == "int":
        try:
            int_value = int(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"「{spec.title}」必须是整数") from exc
        return _check_range(spec, int_value)
    if spec.value_type == "float":
        try:
            float_value = float(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"「{spec.title}」必须是数字") from exc
        return _check_range(spec, float_value)
    if spec.value_type == "list":
        if isinstance(value, list):
            return [str(item) for item in value]
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        raise ValidationError(f"「{spec.title}」必须是列表")
    if value is None:
        return ""
    return str(value)


def _check_range(spec: SettingSpec, number: int | float) -> int | float:
    """校验数值是否落在声明的取值范围内。

    Args:
        spec: 配置项声明。
        number: 待校验的数值。

    Returns:
        校验通过的数值（保持原类型）。

    Raises:
        ValidationError: 超出取值范围。
    """
    if spec.minimum is not None and number < spec.minimum:
        raise ValidationError(f"「{spec.title}」不能小于 {spec.minimum}")
    if spec.maximum is not None and number > spec.maximum:
        raise ValidationError(f"「{spec.title}」不能大于 {spec.maximum}")
    return number


# --------------------------------------------------------------------------
# 内部通道下发
# --------------------------------------------------------------------------


def compute_version(db: Session) -> str:
    """计算配置版本号。

    版本号由**所有分组的内容哈希**拼成 —— 内容不变则版本不变，
    这样 agent 侧可以靠比较版本号判断「要不要重建模型实例」，
    不必逐字段比对。

    Args:
        db: 数据库会话。

    Returns:
        版本号（16 位十六进制）。
    """
    payload: list[str] = []
    for group in (GROUP_MODEL_PROFILES, *EXPORTED_GROUPS):
        if group == GROUP_MODEL_PROFILES:
            # 用**明文**参与哈希 —— 否则同一把 Key 重新加密后密文变化，
            # 会让版本号跟着抖，agent 侧会无谓地重建模型实例。
            items: list[dict[str, Any]] = []
            for item in read_group_raw(db, group).get("profiles", []):
                if not isinstance(item, dict):
                    continue
                record = dict(item)
                encrypted = str(record.get("api_key", ""))
                if encrypted:
                    try:
                        record["api_key"] = secret.decrypt(encrypted)
                    except ValidationError:
                        record["api_key"] = ""
                items.append(record)
            payload.append(f"{group}={json.dumps(items, ensure_ascii=False, sort_keys=True)}")
            continue
        # 其它分组：用「解密后的生效值」参与哈希，理由同上
        payload.append(f"{group}={json.dumps(get_group_values(db, group, reveal=True), ensure_ascii=False, sort_keys=True)}")
    digest = hashlib.sha256("|".join(payload).encode("utf-8")).hexdigest()
    return digest[:16]


def export_config(db: Session) -> dict[str, Any]:
    """生成下发给 agent 服务的配置快照。

    **含明文 API Key** —— 只允许经内部通道（共享密钥鉴权）调用（规则 A13）。

    Args:
        db: 数据库会话。

    Returns:
        配置快照字典。
    """
    profiles: list[dict[str, Any]] = []
    raw_profiles = read_group_raw(db, GROUP_MODEL_PROFILES).get("profiles", [])
    for item in raw_profiles:
        if not isinstance(item, dict):
            continue
        encrypted = str(item.get("api_key", ""))
        plain = ""
        if encrypted:
            try:
                plain = secret.decrypt(encrypted)
            except ValidationError:
                logger.warning("模型档案 %s 的 API Key 无法解密，跳过下发", item.get("id"))
                continue
        profiles.append({**_public_profile(item), "api_key": plain})

    result: dict[str, Any] = {
        "version": compute_version(db),
        "model_profiles": profiles,
    }
    for group in EXPORTED_GROUPS:
        # 机密项（嵌入 Key / 外部搜索 Key）下发**明文** —— agent 侧只在内存中短暂持有
        result[group] = get_group_values(db, group, reveal=True)
    return result


__all__ = [
    "EXPORTED_GROUPS",
    "GROUP_AGENT",
    "GROUP_MEMORY",
    "GROUP_MODEL_PROFILES",
    "GROUP_RETRIEVAL",
    "GROUP_SANDBOX",
    "GROUP_SPECS",
    "GROUP_WEB_SEARCH",
    "GroupSpec",
    "SettingSpec",
    "compute_version",
    "delete_profile",
    "export_config",
    "get_group_values",
    "get_profile",
    "group_spec_map",
    "list_profiles",
    "read_group_raw",
    "update_group_values",
    "upsert_profile",
]
