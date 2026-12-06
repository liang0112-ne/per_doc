"""Harness 编排的结构化状态。

**为什么阶段是「状态字段」而不是「文本猜测」**：原 MVP 用正则从模型输出里
猜「现在到哪一步了」，那既脆弱又不可观测。改成 graph state 里的显式字段后：

- 阶段可被 **checkpoint 持久化**（恢复后仍知道自己在哪）
- 阶段可被 **values 流读取**（前端能显示「正在检索…」）
- 阶段是 **强类型**的，不存在「解析失败」的中间态

**为什么不驱动不同的图分支**：Harness 的四个阶段是**同一条循环里的状态**，
不是四条不同的边。用 state 表达阶段、用边表达流转，比「每个阶段一个节点」
简单得多，也让「阶段 → 边」的映射不需要维护。
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, NotRequired

from langchain.agents.middleware.types import AgentState
from typing_extensions import TypedDict


class Phase(StrEnum):
    """Harness 工作流阶段。

    **为什么用 ``StrEnum``**：成员本身就是字符串，
    ``str(Phase.PLANNING) == "planning"`` —— 不需要额外的 ``__str__`` 覆写。

    Attributes:
        PLANNING: 规划 —— 拆解任务、选技能、定检索范围。
        EXECUTING: 执行 —— 模型与工具的循环。
        REVIEWING: 评审 —— 检查产物是否达标。
        RESULT: 结果 —— 终态。
    """

    PLANNING = "planning"
    EXECUTING = "executing"
    REVIEWING = "reviewing"
    RESULT = "result"


class PlanStep(TypedDict):
    """规划中的一个步骤。

    Attributes:
        id: 步骤标识。
        content: 步骤描述。
        status: 步骤状态（``pending`` / ``in_progress`` / ``completed``）。
    """

    id: str
    content: str
    status: str


class HarnessState(AgentState):
    """Harness 扩展状态：在 ``AgentState`` 基础上增加阶段与评审字段。

    Attributes:
        phase: 当前阶段。
        plan: 结构化任务规划。
        review_result: 结构化评审结果。
        citations: 引用来源列表。
        agent_name: 本轮实际使用的智能体名。
        routing_reason: 路由判定理由（给人看）。
    """

    phase: NotRequired[str]
    plan: NotRequired[dict[str, Any]]
    review_result: NotRequired[dict[str, Any]]
    citations: NotRequired[list[dict[str, Any]]]
    agent_name: NotRequired[str]
    routing_reason: NotRequired[str]
    context_block: NotRequired[str]
    warm_block: NotRequired[str]
    skills_block: NotRequired[str]
    #: 本轮挂起的审批单（写审批中间件产出）。
    #:
    #: **为什么要走 state 而不是自定义事件**：见 ``app/middlewares/citation_trace.py``
    #: 的说明 —— Python 3.10 的 async 模式下 ``stream_mode="custom"`` 发不出事件
    #: （contextvar 不跨 Task 传播，RK19）。state 回传是**实测可行**的那条路。
    pending_approvals: NotRequired[list[dict[str, Any]]]
    #: 本轮的 token 用量（可观测性中间件产出）。
    usage: NotRequired[dict[str, Any]]


def build_plan(todos: list[Any] | None) -> dict[str, Any] | None:
    """把框架的 todos 转换成结构化 Plan。

    **为什么要做这层转换**：LangChain 的 ``TodoListMiddleware`` 产出的 todos
    是 ``{"content": str, "status": str}`` —— 够用但不够可读，
    而且没有稳定 id。转成带 id 的 Plan 后，前端可以稳定地追踪「当前在第几步」。

    Args:
        todos: 框架产出的 todos。

    Returns:
        Plan 字典；todos 为空时返回 ``None``。
    """
    if not todos:
        return None

    steps: list[PlanStep] = []
    current_step: str | None = None
    for index, todo in enumerate(todos):
        if not isinstance(todo, dict):
            continue
        content = str(todo.get("content", ""))
        status = str(todo.get("status", "pending"))
        step_id = f"step-{index}"
        steps.append({"id": step_id, "content": content, "status": status})
        if status == "in_progress" and current_step is None:
            current_step = step_id

    if not steps:
        return None
    return {"steps": steps, "current_step": current_step}


__all__ = ["HarnessState", "Phase", "PlanStep", "build_plan"]
