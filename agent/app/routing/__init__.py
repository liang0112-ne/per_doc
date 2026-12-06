"""智能体路由层。

**两层结构**：规则层（快、免费、覆盖大多数）→ LLM 分类器（慢、贵、覆盖剩下的）。

**安全默认**：分类不确定时回退到**只读**智能体。
写权限由写模式裁决 + 人工审批决定，路由**不参与**这个决策。
"""

from __future__ import annotations

from app.routing.router import (
    CONFIDENCE_THRESHOLD,
    RouteDecision,
    RouteIntent,
    Router,
    RouteRule,
    build_default_router,
    build_llm_classifier,
)

__all__ = [
    "CONFIDENCE_THRESHOLD",
    "RouteDecision",
    "RouteIntent",
    "RouteRule",
    "Router",
    "build_default_router",
    "build_llm_classifier",
]
