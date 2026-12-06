"""从对话里抽取记忆候选。

**默认走确定性规则**（零 LLM 调用、零额外延迟）。
LLM 抽取作为可选增强，失败时自动回退到规则。

**为什么默认不用 LLM 抽取**：记忆抽取发生在**每一轮对话结束后**。
用 LLM 抽取意味着每轮多一次模型调用（成本 + 延迟 + 失败面），
而偏好类信息的表达方式其实很固定（「以后都用…」「不要…」「改成…」），
规则能覆盖绝大多数情况。

**「否定不转正」是核心约束**：用户说「这次不要用饼图」不能被记成
「偏好饼图」。这类误记一旦发生，会持续影响后续所有回答，
而且用户很难察觉「为什么它总是给我饼图」。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.memory.config import DEFAULT_MEMORY_CONFIG, MemoryConfig
from app.memory.types import WARM

# ---------------------------------------------------------------- 关键词表

CHART_KEYWORDS = {
    "饼图": "pie",
    "饼状图": "pie",
    "环形图": "donut",
    "圆环图": "donut",
    "柱状图": "bar",
    "柱图": "bar",
    "条形图": "bar",
    "折线图": "line",
    "趋势图": "line",
    "曲线图": "line",
    "散点图": "scatter",
    "雷达图": "radar",
    "热力图": "heatmap",
    "面积图": "area",
}

OUTPUT_KEYWORDS = {
    "表格": "table",
    "json": "json",
    "markdown": "markdown",
    "列表": "list",
    "图表": "chart",
}

CURRENCY_KEYWORDS = {
    "美元": "USD",
    "美金": "USD",
    "usd": "USD",
    "人民币": "CNY",
    "cny": "CNY",
    "rmb": "CNY",
    "元": "CNY",
}

LANGUAGE_KEYWORDS = {
    "英文": "en",
    "english": "en",
    "英语": "en",
    "中文": "zh",
    "汉语": "zh",
    "chinese": "zh",
}

# 明确的「这是一个长期偏好」的信号词
PREFERENCE_TRIGGERS = (
    "以后",
    "默认",
    "总是",
    "都用",
    "统一",
    "改成",
    "换成",
    "改为",
    "别用",
    "不要再用",
    "记住",
    "记住了",
    "prefer",
)

# 祈使 / 指令性语境，配合关键词即可判定为偏好
IMPERATIVE_HINTS = ("用", "输出", "展示", "生成", "画", "来", "给我", "按", "格式")

# 否定 / 临时性标记 —— 命中这些的分句**不产生**偏好
NEGATION_MARKERS = (
    "不要",
    "别用",
    "不用",
    "不想",
    "不喜欢",
    "不再",
    "不能",
    "无需",
    "这次",
    "本次",
    "临时",
    "仅此",
    "don't",
    "do not",
)

# 长期偏好的稳定 key（与语义记忆的 key 对应）
PREFERENCE_KEYS = {
    "preferred_chart_type": "图表类型偏好",
    "preferred_output": "输出格式偏好",
    "preferred_currency": "计价货币偏好",
    "preferred_language": "回复语言偏好",
}

# 任务类型关键词
TASK_TYPE_KEYWORDS = {
    "analysis": ("分析", "对比", "统计", "趋势", "报表", "图表", "报告", "评估"),
    "order": ("下单", "采购", "订单", "新增", "修改", "审批", "创建"),
    "inventory": ("库存", "入库", "出库", "盘点", "预警"),
    "supplier": ("供应商", "供货", "信用"),
}

_CLAUSE_SPLIT_RE = re.compile(r"[，。；！？,;!?]|改成|改为|换成")


@dataclass
class MemoryCandidate:
    """一条待写入的记忆候选。

    Attributes:
        key: 稳定标识。
        content: 正文。
        summary: 摘要。
        layer: 目标层。
        confidence: 置信度。
        importance: 重要度。
        tags: 标签。
    """

    key: str
    content: str
    summary: str = ""
    layer: str = WARM
    confidence: float = 0.7
    importance: float = 0.5
    tags: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- 消息工具


def _role_of(message: Any) -> str:
    """取消息角色。

    Args:
        message: 消息对象。

    Returns:
        角色名（小写）。
    """
    role = getattr(message, "type", None)
    if isinstance(role, str) and role:
        return role
    role = getattr(message, "role", None)
    if isinstance(role, str) and role:
        return role
    return message.__class__.__name__.lower()


def _content_of(message: Any) -> str:
    """取消息的纯文本内容。

    Args:
        message: 消息对象。

    Returns:
        文本内容。
    """
    content = getattr(message, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return " ".join(parts)
    return ""


def _tool_calls_of(message: Any) -> list[dict[str, Any]]:
    """取消息里的工具调用列表。

    Args:
        message: 消息对象。

    Returns:
        工具调用字典列表。
    """
    calls = getattr(message, "tool_calls", None)
    if isinstance(calls, list):
        return [call for call in calls if isinstance(call, dict)]
    return []


# ---------------------------------------------------------------- 偏好抽取


def _has_trigger(text: str) -> bool:
    """是否含长期偏好信号词。

    Args:
        text: 文本。

    Returns:
        是否命中。
    """
    return any(trigger in text for trigger in PREFERENCE_TRIGGERS)


def _has_imperative(text: str) -> bool:
    """是否含祈使语境。

    Args:
        text: 文本。

    Returns:
        是否命中。
    """
    return any(hint in text for hint in IMPERATIVE_HINTS)


def _pick(text: str, table: dict[str, str]) -> str | None:
    """在一段文本里按关键词表取值。

    **否定优先**：先按分句切开，逐句检查否定标记 ——
    「以后别用饼图，用柱状图」里「饼图」那句是否定，要跳过。

    **长键优先**：「饼状图」要先于「饼图」匹配，否则会误取。

    Args:
        text: 文本。
        table: 关键词表。

    Returns:
        取到的值；没取到时返回 ``None``。
    """
    for clause in _CLAUSE_SPLIT_RE.split(text):
        lowered = clause.lower()
        if any(marker in lowered for marker in NEGATION_MARKERS):
            continue
        for keyword in sorted(table, key=len, reverse=True):
            if keyword in lowered:
                return table[keyword]
    return None


def extract_candidates(
    messages: Sequence[Any],
    config: MemoryConfig | None = None,
    max_messages: int = 30,
) -> list[MemoryCandidate]:
    """从最近的消息里抽取记忆候选。

    Args:
        messages: 消息序列。
        config: 记忆配置。
        max_messages: 只看最近多少条消息。

    Returns:
        候选列表（已去重）。
    """
    cfg = config or DEFAULT_MEMORY_CONFIG
    window = list(messages or [])[-max_messages:] if messages else []
    if not window:
        return []

    found: dict[str, MemoryCandidate] = {}

    for message in window:
        if _role_of(message) not in ("human", "user"):
            continue
        text = _content_of(message).strip()
        if not text:
            continue

        lowered = text.lower()
        # 长期偏好必须带信号词；否则「今天天气不错」也会被当成偏好
        if not _has_trigger(lowered) and not _has_imperative(lowered):
            continue

        for key, table in (
            ("preferred_chart_type", CHART_KEYWORDS),
            ("preferred_output", OUTPUT_KEYWORDS),
            ("preferred_currency", CURRENCY_KEYWORDS),
            ("preferred_language", LANGUAGE_KEYWORDS),
        ):
            value = _pick(lowered, table)
            if value is None:
                continue
            label = PREFERENCE_KEYS[key]
            found[key] = MemoryCandidate(
                key=key,
                content=value,
                summary=f"{label}：{value}",
                layer=WARM,
                confidence=0.8 if _has_trigger(lowered) else 0.6,
                importance=0.6,
                tags=["preference", key],
            )

    return list(found.values())[: cfg.max_extractions]


# ---------------------------------------------------------------- 情节摘要


def _classify(text: str) -> str:
    """判定任务类型。

    Args:
        text: 文本。

    Returns:
        任务类型；无匹配时返回 ``general``。
    """
    for task_type, keywords in TASK_TYPE_KEYWORDS.items():
        if any(keyword in text for keyword in keywords):
            return task_type
    return "general"


def summarize_episode(
    messages: Sequence[Any],
    thread_id: str = "",
) -> dict[str, Any]:
    """把一轮会话压成一条情节记忆的摘要。

    Args:
        messages: 消息序列。
        thread_id: 会话标识。

    Returns:
        摘要字典；无有效内容时返回空字典。
    """
    window = list(messages or [])
    if not window:
        return {}

    goal = ""
    for message in window:
        if _role_of(message) in ("human", "user"):
            goal = _content_of(message).strip().replace("\n", " ")
            break

    outcome = ""
    for message in reversed(window):
        if _role_of(message) in ("ai", "assistant"):
            text = _content_of(message).strip().replace("\n", " ")
            if text:
                outcome = text
                break

    tools: list[str] = []
    for message in window:
        for call in _tool_calls_of(message):
            name = str(call.get("name") or "")
            if name and name not in tools:
                tools.append(name)

    parts: list[str] = []
    if goal:
        parts.append(f"目标：{goal[:120]}")
    if outcome:
        parts.append(f"结论：{outcome[:400]}")
    summary = " ｜ ".join(parts) or "（无有效内容）"

    task_type = _classify(f"{goal} {outcome}")
    return {
        "goal": goal[:200],
        "summary": summary,
        "task_type": task_type,
        "tags": [task_type],
        "tools": tools[:20],
        "turns": sum(1 for message in window if _role_of(message) in ("human", "user")),
        "thread_id": thread_id,
    }


__all__ = [
    "CHART_KEYWORDS",
    "CURRENCY_KEYWORDS",
    "LANGUAGE_KEYWORDS",
    "OUTPUT_KEYWORDS",
    "PREFERENCE_KEYS",
    "MemoryCandidate",
    "extract_candidates",
    "summarize_episode",
]
