"""写审批中间件：拦截写工具，改为挂起等人决策。

**为什么在中间件而不是在工具里**：工具是「执行动作」的地方，
而「要不要执行」是**策略**。放进中间件后，
工具实现完全不知道自己可能被拦截 —— 新增写工具时不会漏掉审批。

**三种写模式**（规则 A10，最终裁决权在 per_doc 侧）：

| 模式 | 行为 |
|---|---|
| ``auto`` | 直接执行，只记审计 |
| ``manual`` | 每一次写操作挂起，出审批卡片 |
| ``mixed`` | 白名单工具自动执行，其余挂起 |

**「挂起」怎么实现**：中断（interrupt）图，把审批单落库，
然后抛出一个由上层捕获的中断信号。图状态由 checkpointer 持久化，
用户决策后用同一 ``thread_id`` 恢复。

**为什么审批单先落库再中断**：如果先中断再落库，
进程在两步之间崩溃，审批单就丢了 —— 用户看到的是「说要审批但没有卡片」。
先落库保证「**要么有卡片，要么没有挂起**」。
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage

from app.approvals.payload import build_approval_payload
from app.approvals.repository import ApprovalStore
from app.approvals.store import ApprovalRecord
from app.graph.state import HarnessState
from app.tools.base import SideEffect
from app.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

# 写模式
MODE_AUTO = "auto"
MODE_MANUAL = "manual"
MODE_MIXED = "mixed"


@dataclass
class WriteApprovalMiddleware(AgentMiddleware[HarnessState]):
    """写审批中间件。

    Attributes:
        approvals: 审批仓储。
        tools_registry: 工具注册表（用于查副作用级别）。
        write_mode: 当前写模式。
        auto_tools: ``mixed`` 模式下自动放行的工具名。
        ttl: 审批超时（秒）。
        account: 发起者账号。
        conversation_id: 会话标识。
        _pending: 本轮已挂起的审批单号。
    """

    state_schema = HarnessState
    approvals: ApprovalStore = field(default_factory=lambda: ApprovalStore(None))
    tools_registry: ToolRegistry | None = None
    write_mode: str = MODE_MANUAL
    auto_tools: list[str] = field(default_factory=list)
    ttl: int = 3600
    account: str = "guest"
    conversation_id: str = ""
    _pending: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        """中间件名。"""
        return "WriteApprovalMiddleware"

    def needs_approval(self, tool_name: str) -> bool:
        """某个工具是否需要审批。

        Args:
            tool_name: 工具名。

        Returns:
            是否需要审批。
        """
        if self.write_mode == MODE_AUTO:
            return False
        if self.write_mode == MODE_MIXED and tool_name in self.auto_tools:
            return False
        if self.tools_registry is None:
            # 没有注册表信息时按「需要审批」处理 —— 保守优先
            return True
        return self.tools_registry.side_effect(tool_name) is SideEffect.WRITE

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        """工具调用前判断是否挂起审批（同步）。

        Args:
            request: 工具调用请求。
            handler: 下游处理函数。

        Returns:
            工具结果消息。
        """
        prepared = self._prepare(request)
        if prepared is not None:
            return prepared
        return handler(request)

    async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
        """工具调用前判断是否挂起审批（异步）。

        **为什么必须有这个方法**：LangChain 的中间件基类里，
        ``awrap_tool_call`` 默认抛 ``NotImplementedError``，
        并明确提示「只实现同步版却在 async 上下文调用会炸」。

        而**本服务跑的正是 async**（``agent.astream``）——
        只实现同步版的话，**每一次写操作都会崩**，
        审批功能等于完全不可用。

        **为什么不直接复用同步版**：``handler`` 在异步上下文里是
        **协程函数**，直接调用拿到的是协程对象而不是结果。
        必须 ``await`` 它。

        Args:
            request: 工具调用请求。
            handler: 下游处理函数（异步）。

        Returns:
            工具结果消息。
        """
        prepared = self._prepare(request)
        if prepared is not None:
            return prepared
        return await handler(request)

    def _prepare(self, request: Any) -> ToolMessage | None:
        """判断这次工具调用是否需要挂起审批。

        **为什么抽出来**：同步与异步两个入口的判定逻辑**必须完全一致** ——
        两份实现迟早会漂移，而漂移的表现是「同步能审批、异步不能」，
        极难排查。

        Args:
            request: 工具调用请求。

        Returns:
            挂起时的工具结果消息；不需要审批时返回 ``None``。
        """
        call = getattr(request, "tool_call", None)
        if not isinstance(call, dict):
            return None

        tool_name = str(call.get("name", ""))
        if not self.needs_approval(tool_name):
            return None

        args = call.get("args")
        if not isinstance(args, dict):
            args = {}
        approval_id = f"ap_{uuid.uuid4().hex[:16]}"

        record = ApprovalRecord(
            approval_id=approval_id,
            account=self.account,
            conversation_id=self.conversation_id,
            tool=tool_name,
            args=dict(args),
            description=f"执行写操作 {tool_name}",
            write_mode=self.write_mode,
            expires_at=time.time() + max(60, self.ttl),
        )
        self.approvals.create(record)
        self._pending.append(approval_id)

        logger.info("写操作已挂起审批 (id=%s, tool=%s)", approval_id, tool_name)

        # 返回一条「已挂起」的工具结果，让模型知道当前状态；
        # 上层（API 层）检测到 pending 审批后会向前端推审批卡片。
        return ToolMessage(
            content=(
                "该写操作需要人工确认，已挂起等待审批。"
                f"（审批单号 {approval_id}）在获批前不要重复调用本工具。"
            ),
            tool_call_id=str(call.get("id", "")),
            name=tool_name,
            status="error",
        )

    @property
    def pending(self) -> list[str]:
        """本轮挂起的审批单号。"""
        return list(self._pending)

    def clear_pending(self) -> None:
        """清空挂起记录。"""
        self._pending.clear()

    def after_agent(self, state: HarnessState, runtime: Any) -> dict[str, Any] | None:
        """一轮结束时把挂起的审批单写进 state。

        **为什么必须在这里写**：前端要收到 ``approval_required`` 事件
        才会渲染审批卡片。而审批单是在**工具调用时**挂起的 ——
        那时图还在跑，没有「一轮结束」的时机。

        **为什么走 state 而不是自定义事件**：Python 3.10 的 async 模式下
        LangGraph 用独立 asyncio Task 跑节点，``contextvar`` **不跨 Task 传播** ——
        ``stream_mode="custom"`` 这条路发不出事件（实测结论，见 RK19）。
        state 回传是**实测可行**的那条路（引用溯源走的就是它）。

        **为什么在 ``after_agent`` 而不是 ``after_model``**：写工具调用
        发生在「模型 → 工具 → 模型」的循环里，可能在 ``after_model``
        之后还有几轮。用 ``after_agent`` 能覆盖**整轮**的所有挂起。

        Args:
            state: 当前状态。
            runtime: 运行时（未使用，签名对齐框架）。

        Returns:
            状态更新；没有挂起的审批时返回 ``None``。
        """
        if not self._pending:
            return None

        payloads: list[dict[str, Any]] = []
        for approval_id in self._pending:
            record = self.approvals.get(self.account, approval_id)
            if record is None:
                # 审批单读不到（存储异常）：宁可漏发也不发半截数据 ——
                # 前端拿到残缺的卡片会做出错误的决策。
                logger.warning("挂起的审批单读不到 (id=%s)，跳过推送", approval_id)
                continue
            payloads.append(build_approval_payload(record))

        if not payloads:
            return None
        return {"pending_approvals": payloads}


__all__ = ["MODE_AUTO", "MODE_MANUAL", "MODE_MIXED", "WriteApprovalMiddleware"]
