"""智能体配置的拉取与缓存。

本包是**规则 A12**（模型配置的唯一权威源是 per_doc 数据库）在 agent 侧的落点：
档案从 per_doc 拉取，**不读环境变量**。

对外只暴露 ``get_provider``（进程内单例）与 ``ConfigProvider``。
"""

from __future__ import annotations

from functools import lru_cache

from app.config.provider import ConfigProvider
from app.core.config import settings


@lru_cache(maxsize=1)
def get_provider() -> ConfigProvider:
    """返回进程内唯一的配置拉取器。

    单例的理由：TTL 缓存必须跨请求共享，否则「30 秒生效一次」
    会退化成「每个请求都拉一次」。
    """
    return ConfigProvider(ttl=settings.config_ttl)


__all__ = ["ConfigProvider", "get_provider"]
