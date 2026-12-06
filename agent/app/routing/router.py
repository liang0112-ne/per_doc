"""智能体路由：规则层 + LLM 分类器。

**两层结构**（方案 §3.2）：

```text
用户输入
  │
  ├─ ① 规则层（毫秒级、零成本，覆盖约 70%）
  │    ├─ 命中写入动词 + 文档名词 → doc_curation
  │    ├─ 命中检索/问答动词        → kb_qa
  │    └─ 同时命中或都不命中      → 进入 ②
  │
  ├─ ② LLM 分类器（一次性结构化输出，约 200 token）
  │    输出 {"intent": "kb_qa"|"doc_curation", "confidence": 0.0-1.0}
  │    confidence < 0.6 → 回退到 kb_qa（只读是安全默认）
  │
  └─ ③ 选定智能体
```

**为什么规则优先**：个人场景的请求模式高度固定（「整理一下这个库」、
「这个功能怎么配」），规则层能挡掉大部分分类调用 —— 省一次模型调用的钱和延迟。

**为什么「只读是安全默认」**：分类器不确定时选 ``kb_qa``。
**写权限永远不靠分类器决定** —— 写操作的放行只由写模式裁决 + 人工审批决定。
分类器只决定「用哪个智能体」，不决定「能不能写」。

**规则层为什么不区分「同时命中」**：同时命中说明请求既像写入又像查询
（「把这份总结整理成文档」—— 其实是写入）。
这种情况交给 LLM 分类器判断，而不是硬猜。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# 写入动词
WRITE_VERBS: tuple[str, ...] = (
    "整理",
    "新建",
    "创建",
    "归档",
    "重命名",
    "删除",
    "补充",
    "追加",
    "改写",
    "润色",
    "撰写",
    "生成文档",
    "更新",
    "写入",
    "汇总成",
    "总结成",
    "导出",
)

# 检索 / 问答动词
#
# **只放动词与固定短语，不放名词**：「文档」「资料」这类名词放进查询侧
# 会让「把这些内容整理成一篇文档」同时命中读写两条规则 ——
# 而「同时命中」按设计要交给 LLM 分类器，白白多一次模型调用。
QUERY_VERBS: tuple[str, ...] = (
    "查",
    "找",
    "是什么",
    "怎么",
    "为什么",
    "如何",
    "介绍",
    "说明",
    "有哪些",
    "在哪",
    "有没有",
    "什么时候",
    "配置",
    "写了什么",
    "说了什么",
    "有什么",
    "是什么内容",
    "讲了什么",
)

# 文档名词（写入动词需要搭配文档名词才算写入意图）
DOCUMENT_NOUNS: tuple[str, ...] = (
    "文档",
    "笔记",
    "文章",
    "资料",
    "说明",
    "手册",
    "指南",
    "教程",
    "记录",
    "归档",
)

# 分类器的置信度阈值 —— 低于它就回退到只读智能体
CONFIDENCE_THRESHOLD = 0.6


@dataclass
class RouteDecision:
    """一次路由判定。

    Attributes:
        agent: 选定的智能体名。
        confidence: 置信度（0~1）。
        reason: 判定理由（给人看）。
        source: 判定来源（``rule`` / ``llm`` / ``fallback`` / ``explicit``）。
    """

    agent: str = ""
    confidence: float = 0.0
    reason: str = ""
    source: str = "fallback"

    def to_dict(self) -> dict[str, Any]:
        """转成字典。

        Returns:
            字典。
        """
        return {
            "agent": self.agent,
            "confidence": round(self.confidence, 3),
            "reason": self.reason,
            "source": self.source,
        }


@dataclass
class RouteRule:
    """路由规则。

    Attributes:
        agent: 命中的智能体名。
        verbs: 动词列表。
        nouns: 名词列表；为空表示不要求名词。
        confidence: 命中时的置信度。
    """

    agent: str
    verbs: tuple[str, ...]
    nouns: tuple[str, ...] = ()
    confidence: float = 0.9


@dataclass
class Router:
    """智能体路由器。

    Attributes:
        rules: 规则列表。
        fallback_agent: 回退智能体（必须是只读的）。
        _classifier: LLM 分类器（可为 ``None``）。
    """

    rules: list[RouteRule] = field(default_factory=list)
    fallback_agent: str = "kb_qa"
    _classifier: Any = None

    def set_classifier(self, classifier: Any) -> None:
        """设置 LLM 分类器。

        Args:
            classifier: 可调用对象，接受用户输入、返回 ``RouteDecision`` 或 ``None``。
        """
        self._classifier = classifier

    def route(self, message: str) -> RouteDecision:
        """判定该用哪个智能体。

        Args:
            message: 用户输入。

        Returns:
            路由判定。
        """
        text = (message or "").strip()
        if not text:
            return RouteDecision(
                agent=self.fallback_agent,
                confidence=0.0,
                reason="输入为空，回退到只读智能体",
                source="fallback",
            )

        rule_hits = self._match_rules(text)
        if len(rule_hits) == 1:
            hit = rule_hits[0]
            return RouteDecision(
                agent=hit.agent,
                confidence=hit.confidence,
                reason=f"命中规则：{'、'.join(hit.verbs[:2])}",
                source="rule",
            )

        if self._classifier is not None:
            decision = self._classify(text)
            if decision is not None:
                return decision

        return RouteDecision(
            agent=self.fallback_agent,
            confidence=0.3 if rule_hits else 0.0,
            reason="规则未唯一命中，回退到只读智能体",
            source="fallback",
        )

    def _match_rules(self, text: str) -> list[RouteRule]:
        """用规则匹配文本。

        Args:
            text: 用户输入。

        Returns:
            命中的规则列表。
        """
        hits: list[RouteRule] = []
        for rule in self.rules:
            verb_hit = any(verb in text for verb in rule.verbs)
            if not verb_hit:
                continue
            if rule.nouns and not any(noun in text for noun in rule.nouns):
                continue
            hits.append(rule)
        return hits

    def _classify(self, text: str) -> RouteDecision | None:
        """调用 LLM 分类器。

        Args:
            text: 用户输入。

        Returns:
            判定；分类器不可用或置信度不足时返回 ``None``。
        """
        if self._classifier is None:
            return None
        try:
            result = self._classifier(text)
        except Exception:  # noqa: BLE001 - 分类失败回退，不阻断对话
            logger.warning("LLM 分类器调用失败，回退到只读智能体", exc_info=True)
            return None
        if not isinstance(result, RouteDecision):
            return None
        if result.confidence < CONFIDENCE_THRESHOLD:
            return None
        return result


def build_default_router(fallback_agent: str = "kb_qa") -> Router:
    """构造默认路由器。

    Args:
        fallback_agent: 回退智能体名。

    Returns:
        路由器实例。
    """
    return Router(
        rules=[
            RouteRule(
                agent="doc_curation",
                verbs=WRITE_VERBS,
                nouns=DOCUMENT_NOUNS,
                confidence=0.9,
            ),
            RouteRule(
                agent="kb_qa",
                verbs=QUERY_VERBS,
                confidence=0.85,
            ),
        ],
        fallback_agent=fallback_agent,
    )


def build_llm_classifier(
    model: Any,
    agent_names: list[str],
) -> Any:
    """构造 LLM 分类器。

    **用结构化输出而不是让模型自由发挥**：自由文本需要二次解析，
    而解析失败就退化成「无法分类」。
    LangChain 的 ``with_structured_output`` 让模型**必须**输出指定结构。

    **提示词强调「只分类、不回答」**：分类器最常见的失败是
    「模型看到问题就顺手回答了」—— 那会让一次问答变成两次模型调用，
    而且第二次的输出是答案不是分类。

    Args:
        model: ChatModel 实例。
        agent_names: 可选的智能体名。

    Returns:
        可调用对象；模型不支持结构化输出时返回 ``None``。
    """
    if model is None or not agent_names:
        return None

    try:
        structured = model.with_structured_output(RouteIntent)
    except Exception:  # noqa: BLE001 - 不支持结构化输出时退回规则层
        logger.warning("模型不支持结构化输出，路由只用规则层")
        return None

    names = "、".join(agent_names)

    def classify(text: str) -> RouteDecision | None:
        """分类用户输入。

        Args:
            text: 用户输入。

        Returns:
            路由判定；解析失败时返回 ``None``。
        """
        intent = structured.invoke(
            [
                {
                    "role": "system",
                    "content": (
                        f"你是请求分类器。可选类别：{names}。"
                        "只输出分类结果，**不要回答用户的问题**。"
                        "若请求同时包含查询与写入意图，按「写入」分类。"
                    ),
                },
                {"role": "user", "content": text},
            ]
        )
        if not isinstance(intent, RouteIntent):
            return None
        if intent.intent not in agent_names:
            return None
        return RouteDecision(
            agent=intent.intent,
            confidence=float(intent.confidence),
            reason=intent.reason or "由分类器判定",
            source="llm",
        )

    return classify


class RouteIntent(BaseModel):
    """分类器的结构化输出。

    Attributes:
        intent: 智能体名。
        confidence: 置信度（0~1）。
        reason: 判定理由。
    """

    intent: str = Field(description="智能体名")
    confidence: float = Field(default=0.0, description="置信度，0 到 1")
    reason: str = Field(default="", description="判定理由")


__all__ = [
    "CONFIDENCE_THRESHOLD",
    "DOCUMENT_NOUNS",
    "QUERY_VERBS",
    "WRITE_VERBS",
    "RouteDecision",
    "RouteIntent",
    "RouteRule",
    "Router",
    "build_default_router",
    "build_llm_classifier",
]
