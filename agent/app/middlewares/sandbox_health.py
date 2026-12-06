"""沙箱健康检查与熔断。

**为什么需要熔断**：某个 skill 的脚本可能一直失败（依赖缺失、逻辑 bug）。
每次都真跑一遍，会在**每一轮对话**里都浪费时间（脚本超时 30 秒）。
连续失败 N 次后就**短路**该 skill 的脚本执行，直接返回失败提示。

**熔断后能恢复吗**：不能自动恢复 —— 需要人工改脚本。
但**重启服务会清空熔断状态**，因为那是内存态。

**为什么熔断状态放内存而不放数据库**：熔断是「当前进程的观察」，
持久化它会带来「服务重启后是否该继续熔断」的语义纠结，
而且价值不大（重启本来就清掉了所有运行时状态）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from langchain.agents.middleware import AgentMiddleware

from app.graph.state import HarnessState

logger = logging.getLogger(__name__)


@dataclass
class BreakerState:
    """熔断器状态。

    Attributes:
        failures: 各 key 的连续失败次数。
        threshold: 熔断阈值。
        tripped: 各 key 是否已熔断。
    """

    threshold: int = 5
    failures: dict[str, int] = field(default_factory=dict)
    tripped: dict[str, bool] = field(default_factory=dict)

    def record_success(self, key: str) -> None:
        """记录一次成功。

        Args:
            key: 熔断键。
        """
        self.failures.pop(key, None)
        self.tripped[key] = False

    def record_failure(self, key: str) -> bool:
        """记录一次失败，返回是否因此熔断。

        Args:
            key: 熔断键。

        Returns:
            是否已熔断。
        """
        count = self.failures.get(key, 0) + 1
        self.failures[key] = count
        if count >= self.threshold:
            self.tripped[key] = True
            logger.warning("沙箱熔断已触发 (key=%s, failures=%s)", key, count)
        return self.tripped[key]

    def is_tripped(self, key: str) -> bool:
        """某个键是否已熔断。

        Args:
            key: 熔断键。

        Returns:
            是否熔断。
        """
        return self.tripped.get(key, False)

    def reset(self) -> None:
        """清空熔断状态。"""
        self.failures.clear()
        self.tripped.clear()


class SandboxHealthMiddleware(AgentMiddleware[HarnessState]):
    """沙箱健康中间件。

    **它不直接执行脚本** —— 脚本执行由 ``SkillScriptRunner`` 负责。
    本中间件提供的是「熔断状态」的持有者，供脚本执行路径查询。

    Attributes:
        breaker: 熔断器状态。
    """

    def __init__(self, threshold: int = 5) -> None:
        """初始化中间件。

        Args:
            threshold: 连续失败多少次后熔断。
        """
        self.breaker = BreakerState(threshold=threshold)
        self.tools = []

    @property
    def name(self) -> str:
        """中间件名。"""
        return "SandboxHealthMiddleware"

    def is_available(self, key: str) -> bool:
        """某个脚本当前是否可执行。

        Args:
            key: 熔断键（通常是 ``skill_name:script_name``）。

        Returns:
            是否可执行。
        """
        return not self.breaker.is_tripped(key)

    def record(self, key: str, ok: bool) -> None:
        """记录一次执行结果。

        Args:
            key: 熔断键。
            ok: 是否成功。
        """
        if ok:
            self.breaker.record_success(key)
        else:
            self.breaker.record_failure(key)


__all__ = ["BreakerState", "SandboxHealthMiddleware"]
