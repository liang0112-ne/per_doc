"""智能体配置拉取器（agent → per_doc）。

**规则 A12 的实现**：模型配置的唯一权威源是 per_doc 数据库。
agent 服务通过内部通道 ``POST /api/internal/agent/config`` 拉取，
**不读环境变量**取 ``base_url`` / ``api_key`` / ``model``。

**为什么拉取而不是推送**（决策见 ``AGENT_REBUILD_PLAN.md`` §5.2）：

1. Key 只在**一条链路**（agent → per_doc）上传输，per_doc 不必向 agent 广播明文；
2. agent 重启后能自动拿到最新配置，不需要 per_doc 感知 agent 的生死；
3. 配置「改了立即生效」的延迟 ≤ TTL，对个人场景完全够用。

**为什么加 TTL 缓存**：每次对话都拉一次数据库没意义；而且 agent 侧
**不直连 per_doc 数据库**（规则 A3），只能走 HTTP，拉取有成本。

**TTL 的默认值取 30 秒**：这是「改完配置多久生效」的延迟上界。
要更实时可以调小，但要平衡 per_doc 的请求压力。

**缓存里放什么**：明文 API Key 存在内存中（规则 A13）。
进程退出即消失，不落盘、不进日志。
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from app.core.exceptions import UpstreamError
from app.integrations.per_doc_client import PerDocClient
from app.llm.profiles import ProfileSet

logger = logging.getLogger(__name__)

# 内部通道的拉取路径
CONFIG_PATH = "/api/internal/agent/config"

# 配置缓存的默认 TTL（秒）
DEFAULT_TTL = 30


class ConfigProvider:
    """配置拉取器：带 TTL 缓存的内部通道客户端。

    **线程安全**：FastAPI 的同步路由会跑在线程池里，
    缓存的读写用锁保护，避免「两个请求同时发现过期 → 同时打 per_doc」。
    """

    def __init__(
        self,
        *,
        client: PerDocClient | None = None,
        ttl: int = DEFAULT_TTL,
    ) -> None:
        """初始化拉取器。

        Args:
            client: per_doc 客户端；不传则按配置创建。
            ttl: 缓存有效期（秒）。
        """
        self._client = client or PerDocClient(with_service_token=True)
        self._ttl = ttl
        self._lock = threading.Lock()
        self._payload: dict[str, Any] | None = None
        self._fetched_at: float = 0.0

    @property
    def ttl(self) -> int:
        """缓存有效期（秒）。"""
        return self._ttl

    def fetch(self, *, force: bool = False) -> dict[str, Any]:
        """拉取配置快照（命中缓存则直接返回）。

        Args:
            force: 强制刷新，忽略 TTL。

        Returns:
            配置快照字典。

        Raises:
            UpstreamError: per_doc 不可达或返回异常。
        """
        with self._lock:
            if not force and self._is_fresh():
                assert self._payload is not None
                return self._payload
            payload = self._client.post_json(CONFIG_PATH)
            if not isinstance(payload, dict):
                raise UpstreamError("配置接口返回了非法响应")
            self._payload = payload
            self._fetched_at = time.monotonic()
            logger.info("已拉取智能体配置 (version=%s)", payload.get("version", ""))
            return payload

    def profiles(self, *, force: bool = False) -> ProfileSet:
        """拉取模型档案集合。

        Args:
            force: 强制刷新，忽略 TTL。

        Returns:
            档案集合。
        """
        return ProfileSet.from_payload(self.fetch(force=force))

    def group(self, name: str, *, force: bool = False) -> dict[str, Any]:
        """拉取某个配置分组的生效值。

        Args:
            name: 分组名（``retrieval`` / ``agent`` / ``memory`` / ``sandbox`` / ``web_search``）。
            force: 强制刷新，忽略 TTL。

        Returns:
            分组配置字典；分组不存在时返回空字典。
        """
        payload = self.fetch(force=force)
        value = payload.get(name)
        return value if isinstance(value, dict) else {}

    def version(self, *, force: bool = False) -> str:
        """拉取当前配置版本号。

        Args:
            force: 强制刷新，忽略 TTL。

        Returns:
            版本号；无配置时为空串。
        """
        return str(self.fetch(force=force).get("version", ""))

    def invalidate(self) -> None:
        """清空缓存（强制下次调用重新拉取）。

        用于「刚刚发生了写操作」的路径 —— 例如用户提交审批后，
        立即需要最新配置时，不必等 TTL 自然过期。
        """
        with self._lock:
            self._payload = None
            self._fetched_at = 0.0

    def _is_fresh(self) -> bool:
        """缓存是否仍在有效期内。"""
        if self._payload is None:
            return False
        if self._ttl <= 0:
            return False
        return (time.monotonic() - self._fetched_at) < self._ttl


__all__ = ["CONFIG_PATH", "DEFAULT_TTL", "ConfigProvider"]
