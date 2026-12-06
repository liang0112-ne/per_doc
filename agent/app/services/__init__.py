"""服务层：模型解析与智能体运行时装配。

**分层**：

| 模块 | 职责 |
|---|---|
| ``model_service`` | 模型档案 → 客户端（按版本缓存） |
| ``runtime_service`` | 装配一次对话所需的全部依赖 |

**为什么「装配」单独成服务而不是散在 API 层**：
API 层只做「参数解析 → 调 service → 组装响应」。
装配逻辑涉及定义、工具、中间件、记忆、技能六七个模块 ——
放在 API 层会让路由变成一个 200 行的函数，且无法被测试。
"""

from __future__ import annotations

import logging
import threading

from app.agents.registry import registry as agents_registry
from app.config import get_provider
from app.services.model_service import ModelResolver
from app.services.runtime_service import AgentRuntimeService, PreparedRun, RuntimeRequest
from app.skills.registry import registry as skills_registry
from app.tools.registry import registry as tools_registry

logger = logging.getLogger(__name__)

# 进程级运行时服务单例
_service: AgentRuntimeService | None = None
_service_lock = threading.Lock()


def get_runtime_service() -> AgentRuntimeService:
    """取得运行时服务单例。

    **为什么是单例**：它持有模型实例缓存（按配置版本失效）、
    路由器与 Harness 配置 —— 这些跨请求复用有意义。
    而**请求相关的东西（Cookie、账号、记忆管家）不进单例**，
    它们在 ``assemble`` 里按请求创建。

    Returns:
        运行时服务实例。
    """
    global _service
    with _service_lock:
        if _service is None:
            from app.backends.store_registry import get_store
            from app.skills.user_store import PerDocUserSkillProvider

            _service = AgentRuntimeService(
                agents=agents_registry,
                tools=tools_registry,
                skills=skills_registry,
                config=get_provider(),
                store=get_store(),
                user_skills=PerDocUserSkillProvider(),
            )
            logger.info("智能体运行时服务已就绪")
        return _service


def reset_runtime_service() -> None:
    """丢弃运行时服务单例（测试用）。"""
    global _service
    with _service_lock:
        _service = None


__all__ = [
    "AgentRuntimeService",
    "ModelResolver",
    "PreparedRun",
    "RuntimeRequest",
    "get_runtime_service",
    "reset_runtime_service",
]
