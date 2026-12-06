"""技能选择器：挑出本轮该加载正文的 skill。

**为什么需要选择器**：渐进披露的第一步是「只有元数据常驻」。
但**有些 skill 必须加载正文**才能用 —— 比如 kb_qa 的 YAML 声明了
``skills: [kb-answer]``，那篇正文里写着「回答必须带引用」这类硬规则。

因此分两种注入：

| 情形 | 注入什么 | 何时 |
|---|---|---|
| 智能体 YAML 显式声明了 skill | **正文**（L2） | 装配时无条件注入 |
| 其它 skill | **仅目录**（L1） | 常驻，模型按需用工具拉取 |

**为什么「显式声明 = 无条件注入」而不是「也靠模型判断」**：声明是**人的决定**
——「这个智能体必须遵守这篇规则」。让模型再判断一次，
就等于把「规则要不要生效」交给了模型，而模型的判断并不比人可靠。

**「正文里有指令」是正常的**：skill 正文本来就是指令 ——
它是**被信任的**（由运维放进 skills 目录），这与文档内容（不可信）不同。
但 skill 正文**仍然不能覆盖系统指令** —— 它是低优先级来源。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from app.skills.registry import SkillRegistry

logger = logging.getLogger(__name__)


@dataclass
class SkillSelection:
    """一次技能选择的结果。

    Attributes:
        injected: 注入正文的 skill 名。
        catalog_only: 只在目录里出现的 skill 名。
        missing: 声明了但不存在（或格式非法）的 skill 名。
    """

    injected: list[str]
    catalog_only: list[str]
    missing: list[str]

    def prompt_blocks(self, registry: SkillRegistry) -> list[str]:
        """渲染注入块。

        Args:
            registry: 技能注册表。

        Returns:
            指令块文本列表。
        """
        return registry.prompt_blocks(self.injected)


def select_skills(
    registry: SkillRegistry,
    declared: list[str],
) -> SkillSelection:
    """按智能体声明挑选 skill。

    Args:
        registry: 技能注册表。
        declared: 智能体 YAML 里声明的 skill 名。

    Returns:
        选择结果。
    """
    injected: list[str] = []
    missing: list[str] = []

    for name in declared:
        if registry.exists(name):
            injected.append(name)
        else:
            missing.append(name)

    catalog_only = [name for name in registry.names() if name not in injected]

    if missing:
        logger.warning("智能体声明的 skill 不存在：%s", "、".join(missing))

    return SkillSelection(injected=injected, catalog_only=catalog_only, missing=missing)


__all__ = ["SkillSelection", "select_skills"]
