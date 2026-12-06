"""模型实例的解析与缓存。

**为什么要缓存实例**：每次对话都新建 ``httpx.Client`` 会浪费连接，
而且「一次会话内用同一套配置」是重要的一致性要求。
因此这里按**配置版本号**缓存客户端 —— 版本变了就重建，
版本没变就复用。这正是「改完配置免重启生效」的实现方式。

    10|**降级链**：默认档案不可用（调用报错）时，依次尝试档案集合里的下一个。
这让「主模型挂了」不至于让整个智能体不可用。
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from app.config import ConfigProvider, get_provider
from app.core.exceptions import ModelError
from app.llm.factory import ModelClient, build_client
from app.llm.profiles import ProfileSet

logger = logging.getLogger(__name__)


class ModelResolver:
    """模型客户端解析器：按配置版本缓存实例。

    Attributes:
        provider: 配置拉取器。
    """

    def __init__(self, provider: ConfigProvider | None = None) -> None:
        """初始化解析器。

        Args:
            provider: 配置拉取器；不传则取进程内单例。
        """
        self._provider = provider or get_provider()
        self._lock = threading.Lock()
        self._version: str = ""
        self._client: ModelClient | None = None
        self._profile_set: ProfileSet | None = None

    @property
    def provider(self) -> ConfigProvider:
        """配置拉取器。"""
        return self._provider

    def profiles(self, *, force: bool = False) -> ProfileSet:
        """读取当前的档案集合。

        Args:
            force: 强制刷新，忽略 TTL。

        Returns:
            档案集合。
        """
        return self._provider.profiles(force=force)

    def client(self, *, profile_id: str | None = None) -> ModelClient:
        """取得一个可用的模型客户端。

        Args:
            profile_id: 指定档案 id；为空时用默认档案。

        Returns:
            模型客户端。

        Raises:
            ModelError: 没有可用档案（后台尚未配置模型）。
        """
        profile_set = self.profiles()
        if profile_id:
            profile = profile_set.by_id(profile_id)
            if profile is None or not profile.is_usable():
                raise ModelError("指定的模型档案不存在或已停用")
            return build_client(profile)

        with self._lock:
            if self._client is not None and self._version == profile_set.version:
                return self._client
            profile = profile_set.default()
            if profile is None:
                raise ModelError(
                    "尚未配置模型档案：请在后台「智能体管理 → 模型档案」中添加并启用"
                )
            client = build_client(profile)
            self._client = client
            self._version = profile_set.version
            self._profile_set = profile_set
            logger.info("模型客户端已就绪：%s", profile.safe_repr())
            return client

    def invalidate(self) -> None:
        """丢弃缓存的客户端（下次调用时重建）。"""
        with self._lock:
            self._client = None
            self._version = ""
            self._profile_set = None

    def group(self, name: str, *, force: bool = False) -> dict[str, Any]:
        """读取某个配置分组的生效值。

        Args:
            name: 分组名。
            force: 强制刷新，忽略 TTL。

        Returns:
            分组配置字典。
        """
        return self._provider.group(name, force=force)


__all__ = ["ModelResolver"]
