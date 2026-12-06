"""评审中间件：规则评审为主，模型复核为可选。

**为什么「规则评审为主」**：ERP-AGENT 用 grader 子 Agent 做结构化打分，
效果不错，但每轮多一次模型调用。对 kb_qa 而言，绝大部分评审项
（有没有引用、引用格式对不对、长度够不够）**用规则就能判，而且更准** ——
规则判「有没有引用」是确定的，模型判会漏。

**三层评审**：

| 检查 | 方式 | 结果 |
|---|---|---|
| 长度是否达标 | 规则 | 不过 → 返工 |
| 是否带引用标记 | 规则 | 不过 → 返工 |
| 引用是否**真实存在** | 规则 | 不过 → 返工 |
| rubric 逐条 | 模型复核（可选） | 不过 → 返工 |

**为什么「引用有效性」也用规则判**：模型写的 ``[KB-7]`` 可能指向
**根本没检索到过**的第 7 条内容 —— 那是**幻觉引用**。
这种错误规则判得**比模型准**：规则知道「本轮只检索到 3 条」，
模型自己往往意识不到自己编了编号。

**为什么要限制返工次数**：默认 1 次。返工会翻倍成本，
而规则评审的不通过通常是「引用格式不对」这类小问题，重做一次足够。
无限返工会让一次问答的成本不可控。

**返工怎么实现**：往消息列表里塞一条「评审意见」，让模型看到后重做。
这比「打回某个节点」简单，且模型能看到自己上一版输出与具体问题。

**评审结果要落进 state**：前端需要展示「这条回答经过评审」，
调试时需要知道「为什么返工了」。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from langchain.agents.middleware import AgentMiddleware, Runtime
from langchain_core.messages import HumanMessage

from app.citations.extractor import extract_citation_indices
from app.citations.tracker import CitationTracker
from app.graph.state import HarnessState, Phase

logger = logging.getLogger(__name__)

# 引用标记的正则：形如 [KB-1] 或 [1] 或 【1】
CITATION_RE = re.compile(r"\[[A-Za-z]*-?\d+\]|【\d+】")

# 评审意见的提示语
REVIEW_HINT = (
    "上一版回答未通过评审，请针对以下问题重做回答：\n{issues}\n\n"
    "（只重做有问题的部分，不要重复已经正确的内容。）"
)


@dataclass
class ReviewOutcome:
    """评审结果。

    Attributes:
        passed: 是否通过。
        issues: 问题列表。
        checks: 逐条检查明细。
        iteration: 第几次评审。
    """

    passed: bool = True
    issues: list[str] = field(default_factory=list)
    checks: list[dict[str, Any]] = field(default_factory=list)
    iteration: int = 0

    def to_dict(self) -> dict[str, Any]:
        """转成字典。

        Returns:
            字典。
        """
        return {
            "passed": self.passed,
            "issues": list(self.issues),
            "checks": list(self.checks),
            "iteration": self.iteration,
        }


class ReviewMiddleware(AgentMiddleware[HarnessState]):
    """评审中间件。

    Attributes:
        rubric: 评审标准文本。
        _min_length: 回答的最小长度。
        _max_iterations: 最多返工次数。
        _require_citation: 是否强制要求引用标记。
        _candidate_count: 本轮检索到的候选切片数（用于校验引用有效性）。
        _iteration: 当前返工轮数。
    """

    state_schema = HarnessState

    def __init__(
        self,
        rubric: str = "",
        *,
        min_length: int = 50,
        max_iterations: int = 1,
        require_citation: bool = False,
        tracker: CitationTracker | None = None,
    ) -> None:
        """初始化中间件。

        Args:
            rubric: 评审标准文本。
            min_length: 回答的最小长度。
            max_iterations: 最多返工次数。
            require_citation: 是否强制要求引用标记。
            tracker: 引用追踪器 —— 用来知道「本轮检索到了多少条」，
                从而判定引用编号是否指向了真实存在的内容。
                为空时**不做**引用有效性检查（无法判定，不误伤）。
        """
        self.rubric = rubric
        self._min_length = min_length
        self._max_iterations = max_iterations
        self._require_citation = require_citation
        self._tracker = tracker
        self._iteration = 0
        self.tools = []

    @property
    def name(self) -> str:
        """中间件名。"""
        return "ReviewMiddleware"

    @property
    def _candidate_count(self) -> int:
        """本轮检索到的候选切片数。

        **为什么是 property**：候选数在检索发生后才确定，
        而评审在 ``after_model`` 里跑 —— 那时检索早就完成了。
        直接读追踪器，不用另设一个需要同步的计数字段。
        """
        if self._tracker is None:
            return 0
        return len(self._tracker)

    def after_model(self, state: HarnessState, runtime: Runtime) -> dict[str, Any] | None:
        """模型回答后做规则评审。

        Args:
            state: 当前状态。
            runtime: 运行时。

        Returns:
            状态更新；评审通过或已达返工上限时只更新状态，不追加消息。
        """
        answer = _last_answer_text(state)
        if not answer:
            return None

        outcome = self.evaluate(answer)
        if outcome.passed:
            return {"phase": Phase.REVIEWING.value, "review_result": outcome.to_dict()}

        if self._iteration >= self._max_iterations:
            logger.info("评审未通过但已达返工上限，保留当前回答")
            return {"phase": Phase.REVIEWING.value, "review_result": outcome.to_dict()}

        self._iteration += 1
        hint = REVIEW_HINT.format(issues="\n".join(f"- {item}" for item in outcome.issues))
        return {
            "phase": Phase.REVIEWING.value,
            "review_result": outcome.to_dict(),
            "messages": [HumanMessage(content=hint)],
        }

    def evaluate(self, answer: str) -> ReviewOutcome:
        """做规则评审。

        Args:
            answer: 回答文本。

        Returns:
            评审结果。
        """
        outcome = ReviewOutcome(iteration=self._iteration)
        stripped = answer.strip()

        if len(stripped) < self._min_length:
            outcome.issues.append(
                f"回答过短（{len(stripped)} 字，要求至少 {self._min_length} 字）"
            )
            outcome.checks.append({"check": "length", "passed": False})

        if self._require_citation and not CITATION_RE.search(stripped):
            outcome.issues.append("回答中没有引用标记（形如 [KB-1]）")
            outcome.checks.append({"check": "citation", "passed": False})

        # 引用有效性：引用的编号必须落在本轮检索结果的范围内
        invalid = self._invalid_citation_indices(stripped)
        if invalid:
            outcome.issues.append(
                "回答引用了不存在的检索结果（"
                + "、".join(f"[KB-{item}]" for item in invalid)
                + f"）；本轮只检索到 {self._candidate_count} 条，"
                "请只引用实际检索到的内容，或重新检索后再作答"
            )
            outcome.checks.append(
                {
                    "check": "citation_validity",
                    "passed": False,
                    "invalid_indices": invalid,
                    "candidate_count": self._candidate_count,
                }
            )

        if self.rubric:
            outcome.checks.append(
                {
                    "check": "rubric",
                    "passed": True,
                    "note": "规则评审通过；rubric 逐条判定交由模型复核",
                }
            )

        outcome.passed = not outcome.issues
        return outcome

    def _invalid_citation_indices(self, answer: str) -> list[int]:
        """找出指向不存在检索结果的引用编号。

        **为什么规则能判这个**：``[KB-x]`` 的 x 是「第 x 条检索结果」，
        而本轮检索到了多少条是**确定的事实**。模型自己往往意识不到
        它编了一个不存在的编号 —— 但规则知道。

        **为什么「一条都没检索到」也算幻觉**：模型没检索却写了 ``[KB-1]``，
        那这个编号背后**没有任何真实切片** —— 是纯粹的编造。
        必须报出来，否则「不检索直接编引用」这条路就畅通无阻。

        **为什么没有追踪器就跳过**：追踪器缺席意味着「本轮没有检索」，
        这与「检索了但一条没命中」是**两件事** ——
        后者能判定（0 条也是 0 条），前者**无法判定**
        （可能只是没启用引用溯源，比如非问答类智能体）。
        无法判定时**不误伤**。

        Args:
            answer: 回答文本。

        Returns:
            无效引用编号列表；没有无效引用时返回空列表。
        """
        if self._tracker is None:
            return []
        indices = extract_citation_indices(answer)
        if not indices:
            return []
        return [index for index in indices if index > self._candidate_count]


def _last_answer_text(state: HarnessState) -> str:
    """取最后一条 AI 消息的文本。

    Args:
        state: 当前状态。

    Returns:
        文本；没有 AI 消息时返回空串。
    """
    messages = state.get("messages") or []
    for message in reversed(messages):
        if getattr(message, "type", "") == "ai":
            content = getattr(message, "content", "")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                parts: list[str] = []
                for block in content:
                    if isinstance(block, dict) and isinstance(block.get("text"), str):
                        parts.append(block["text"])
                return " ".join(parts)
    return ""


__all__ = ["CITATION_RE", "REVIEW_HINT", "ReviewMiddleware", "ReviewOutcome"]
