"""用户私有 Skill：数据载体 + 拉取器。

**为什么用户 Skill 存数据库而不是磁盘**（方案 §3.6.5）：

- 系统 Skill 随代码走版本管理 —— 可 review、可回滚；
- 用户 Skill 是**运行时数据**，随时可能被改或删，且需要**按账号隔离**
  与**在线编辑** —— 存库天然满足。

**因此 agent 侧需要「叠加」两种来源**：

| 来源 | 存储 | 加载方式 |
|---|---|---|
| 系统 / 市场 Skill | 磁盘（``agent/skills/``） | 启动时扫描 |
| 用户私有 Skill | per_doc 库（``md_agent_skills``） | **每次装配时按账号拉取** |

「叠加」而不是「合并进注册表」的原因：用户 Skill 是**按账号**的，
而磁盘注册表是**进程级**的。把用户 Skill 塞进进程级注册表，
就会让 A 用户的 Skill 出现在 B 用户的会话里 —— 权限事故。

**同名冲突的处理**：磁盘 Skill **优先**。用户不能用一个同名 Skill
覆盖系统 Skill（那等于用一条 prompt 注入替换掉系统的安全规则）。

**拉取为什么带 TTL 缓存**：每次对话都打一次内部通道会拖慢首字响应。
TTL 30 秒与模型配置的 TTL 一致 —— 「写完 skill 立即可用」的上界是 30 秒。
另有一条**主动失效通道**：per_doc 在 Skill 增删改后主动通知 agent 清缓存，
那条路径是即时的。
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.core.exceptions import UpstreamError
from app.integrations.per_doc_client import PerDocClient

logger = logging.getLogger(__name__)

# 内部通道的拉取路径
USER_SKILLS_PATH = "/api/internal/agent/skills"

# 缓存 TTL（秒）—— 与模型配置一致
DEFAULT_TTL = 30

# 单个账号最多缓存的 Skill 数
MAX_SKILLS_PER_ACCOUNT = 200


@dataclass(frozen=True)
class UserSkill:
    """一个用户私有 Skill。

    Attributes:
        name: Skill 名（小写字母 / 数字 / 连字符）。
        description: 描述（模型判断相关性的唯一依据）。
        allowed_tools: 声明允许使用的工具名。
        body: ``SKILL.md`` 正文（不含 frontmatter）。
    """

    name: str
    description: str = ""
    allowed_tools: tuple[str, ...] = ()
    body: str = ""

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> UserSkill:
        """从内部通道的载荷构造。

        Args:
            payload: 单条记录的字典。

        Returns:
            用户 Skill。

        Note:
            **字段类型全部做防御性转换** —— 这是外部输入，
            缺字段 / 类型不对时用默认值而不是抛错，
            免得一条脏数据让整个会话装配失败。
        """
        raw_tools = payload.get("allowed_tools")
        tools: tuple[str, ...] = ()
        if isinstance(raw_tools, list):
            tools = tuple(str(item).strip() for item in raw_tools if str(item).strip())
        elif isinstance(raw_tools, str):
            tools = tuple(
                part.strip() for part in raw_tools.split(",") if part.strip()
            )

        return cls(
            name=str(payload.get("name", "")).strip(),
            description=str(payload.get("description", "")),
            allowed_tools=tools,
            body=str(payload.get("body", "")),
        )


class UserSkillProvider(Protocol):
    """用户 Skill 拉取器契约。"""

    def load(self, account: str, *, force: bool = False) -> list[UserSkill]:
        """拉取某账号的用户私有 Skill。

        Args:
            account: 账号。
            force: 强制刷新，忽略 TTL。

        Returns:
            Skill 列表；拉取失败时返回空列表。
        """
        ...

    def invalidate(self, account: str | None = None) -> None:
        """清空缓存。

        **为什么必须有它**：per_doc 在 Skill 增删改后主动通知 agent，
        让「写完立即可用」不必等 TTL 自然过期。

        Args:
            account: 指定账号；为空时清空全部。
        """
        ...


class PerDocUserSkillProvider:
    """从 per_doc 内部通道拉取用户私有 Skill。

    **线程安全**：FastAPI 的同步路由跑在线程池里，
    缓存读写用锁保护。
    """

    def __init__(
        self,
        *,
        client: PerDocClient | None = None,
        ttl: int = DEFAULT_TTL,
    ) -> None:
        """初始化拉取器。

        Args:
            client: per_doc 客户端；不传则按配置创建（带服务密钥）。
            ttl: 缓存有效期（秒）。
        """
        self._client = client or PerDocClient(with_service_token=True)
        self._ttl = ttl
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, list[UserSkill]]] = {}

    @property
    def ttl(self) -> int:
        """缓存有效期（秒）。"""
        return self._ttl

    def load(self, account: str, *, force: bool = False) -> list[UserSkill]:
        """拉取某账号的用户私有 Skill。

        Args:
            account: 账号。
            force: 强制刷新，忽略 TTL。

        Returns:
            Skill 列表；拉取失败时返回**空列表**（不抛错）——
            拉不到用户 Skill 不该让对话失败。
        """
        key = (account or "guest").strip() or "guest"

        with self._lock:
            if not force:
                cached = self._cache.get(key)
                if cached is not None and self._is_fresh(cached[0]):
                    return cached[1]

        try:
            payload = self._client.post_json(
                USER_SKILLS_PATH,
                json_body={"account": key},
            )
        except UpstreamError:
            logger.warning("拉取用户 Skill 失败，本轮按「无用户 Skill」处理")
            return []
        except Exception:  # noqa: BLE001 - 拉不到就当没有
            logger.warning("拉取用户 Skill 异常，本轮按「无用户 Skill」处理", exc_info=True)
            return []

        skills = _parse_payload(payload)

        with self._lock:
            self._cache[key] = (time.monotonic(), skills)
        return skills

    def invalidate(self, account: str | None = None) -> None:
        """清空缓存。

        Args:
            account: 指定账号；为空时清空全部。
        """
        with self._lock:
            if account is None:
                self._cache.clear()
                return
            self._cache.pop((account or "guest").strip() or "guest", None)

    def _is_fresh(self, fetched_at: float) -> bool:
        """缓存是否仍在有效期内。"""
        if self._ttl <= 0:
            return False
        return (time.monotonic() - fetched_at) < self._ttl


def _parse_payload(payload: Any) -> list[UserSkill]:
    """解析内部通道的响应。

    Args:
        payload: 响应体。

    Returns:
        Skill 列表（已去重、已截断）。
    """
    if not isinstance(payload, dict):
        return []
    items = payload.get("skills")
    if not isinstance(items, list):
        return []

    result: list[UserSkill] = []
    seen: set[str] = set()
    for item in items[:MAX_SKILLS_PER_ACCOUNT]:
        if not isinstance(item, dict):
            continue
        skill = UserSkill.from_payload(item)
        if not skill.name or skill.name in seen:
            continue
        seen.add(skill.name)
        result.append(skill)
    return result


@dataclass
class UserSkillCache:
    """用户 Skill 缓存（供测试与显式管理使用）。

    Attributes:
        _entries: 账号 → (时间戳, Skill 列表)。
    """

    _entries: dict[str, tuple[float, list[UserSkill]]] = field(default_factory=dict)

    def get(self, account: str) -> list[UserSkill]:
        """取某账号的缓存内容。"""
        entry = self._entries.get(account)
        return list(entry[1]) if entry else []

    def put(self, account: str, skills: list[UserSkill], now: float) -> None:
        """写入缓存。"""
        self._entries[account] = (now, list(skills))

    def clear(self) -> None:
        """清空缓存。"""
        self._entries.clear()


__all__ = [
    "DEFAULT_TTL",
    "MAX_SKILLS_PER_ACCOUNT",
    "USER_SKILLS_PATH",
    "PerDocUserSkillProvider",
    "UserSkill",
    "UserSkillCache",
    "UserSkillProvider",
]
