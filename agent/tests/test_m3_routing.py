"""路由层的测试。

覆盖的关键点：

- 规则层能区分「查询」与「写入」意图
- **写入意图需要搭配文档名词**（避免「这个功能怎么用」被误判成写入）
- LLM 分类器置信度不足时**回退到只读智能体**（安全默认）
- 分类器抛异常时回退，不阻断对话
"""

from __future__ import annotations

from typing import Any

from app.routing.router import (
    CONFIDENCE_THRESHOLD,
    RouteDecision,
    Router,
    build_default_router,
)


class TestRuleLayer:
    """规则层。"""

    def test_query_intent(self) -> None:
        """查询意图路由到 kb_qa。"""
        router = build_default_router()
        decision = router.route("超时配置怎么配")
        assert decision.agent == "kb_qa"
        assert decision.source == "rule"

    def test_write_intent(self) -> None:
        """写入意图路由到 doc_curation。"""
        router = build_default_router()
        decision = router.route("把这些内容整理成一篇文档")
        assert decision.agent == "doc_curation"

    def test_write_verb_without_noun_falls_back(self) -> None:
        """写入动词但没有文档名词时不判成写入。"""
        router = build_default_router()
        decision = router.route("帮我整理一下")
        assert decision.agent != "doc_curation"

    def test_empty_input_falls_back(self) -> None:
        """空输入回退。"""
        router = build_default_router()
        decision = router.route("   ")
        assert decision.agent == "kb_qa"
        assert decision.source == "fallback"

    def test_unmatched_falls_back(self) -> None:
        """没命中任何规则时回退到只读。"""
        router = build_default_router()
        decision = router.route("嗯嗯")
        assert decision.agent == "kb_qa"
        assert decision.source == "fallback"


class TestLLMClassifier:
    """LLM 分类器。"""

    def test_high_confidence_is_used(self) -> None:
        """高置信度的分类被采纳。"""
        router = build_default_router()
        router.set_classifier(
            lambda text: RouteDecision(
                agent="doc_curation", confidence=0.9, reason="含写入意图", source="llm"
            )
        )
        decision = router.route("嗯嗯")
        assert decision.agent == "doc_curation"
        assert decision.source == "llm"

    def test_low_confidence_falls_back(self) -> None:
        """置信度不足时回退到只读智能体。"""
        router = build_default_router()
        router.set_classifier(
            lambda text: RouteDecision(
                agent="doc_curation", confidence=CONFIDENCE_THRESHOLD - 0.1, source="llm"
            )
        )
        decision = router.route("嗯嗯")
        assert decision.agent == "kb_qa"
        assert decision.source == "fallback"

    def test_classifier_error_falls_back(self) -> None:
        """分类器抛异常时回退，不阻断对话。"""

        def _boom(text: str) -> Any:
            raise RuntimeError("模型挂了")

        router = build_default_router()
        router.set_classifier(_boom)
        decision = router.route("嗯嗯")
        assert decision.agent == "kb_qa"

    def test_classifier_returns_none_falls_back(self) -> None:
        """分类器返回 None 时回退。"""
        router = build_default_router()
        router.set_classifier(lambda text: None)
        decision = router.route("嗯嗯")
        assert decision.agent == "kb_qa"

    def test_rule_wins_over_classifier(self) -> None:
        """规则唯一命中时不调用分类器 —— 省一次模型调用。"""
        calls: list[str] = []

        def _classifier(text: str) -> RouteDecision:
            calls.append(text)
            return RouteDecision(agent="doc_curation", confidence=0.99, source="llm")

        router = build_default_router()
        router.set_classifier(_classifier)
        decision = router.route("超时配置怎么配")
        assert decision.agent == "kb_qa"
        assert calls == []


class TestRouterConfig:
    """路由器配置。"""

    def test_fallback_agent_is_configurable(self) -> None:
        """回退智能体可配置。"""
        router = Router(fallback_agent="custom")
        decision = router.route("嗯嗯")
        assert decision.agent == "custom"

    def test_decision_to_dict(self) -> None:
        """判定能转成字典。"""
        decision = RouteDecision(agent="kb_qa", confidence=0.85, reason="x", source="rule")
        payload = decision.to_dict()
        assert payload["agent"] == "kb_qa"
        assert payload["confidence"] == 0.85
