"""Skill 的数据结构（两层渐进式加载的载体）。

**渐进式加载**是这个模块的核心机制：

| 层 | 数据 | 常驻位置 | 成本 |
|---|---|---|---|
| 第一层 | ``SkillManifest``（name + description + allowed_tools） | **常驻**模型上下文 | 每个 skill 仅一行 |
| 第二层 | ``ParsedSkill``（在清单之上补 Markdown 正文） | 命中后才加载 | 仅相关 skill 付全文成本 |

为什么分两层：skill 数量增长时，全量正文会把上下文撑爆。
只常驻「名称 + 描述」让模型判断相关性，命中后才付出正文成本 ——
skill 从 1 个涨到 100 个时，上下文增长几乎为零。

扩展点：本模块只定义数据结构，不涉及加载、注册与执行。
加载见 ``loader.py``，运行时注册见 ``registry.py``，脚本执行见 ``script_runner.py``。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

# 公共池 scope —— 所有智能体都可引用
SCOPE_COMMON = "common"

# 用户私有 scope —— 仅该账号可用
SCOPE_USER = "user"


@dataclass(frozen=True)
class SkillManifest:
    """Skill 清单 —— 渐进式加载的第一层。

    只含「判断相关性所需的最小信息」，不含正文。

    Attributes:
        name: Skill 名称（规范要求：小写字母/数字/连字符，与目录同名）。
        description: 说明「做什么 + 何时用」—— 这是模型判断相关性的依据。
        allowed_tools: 该 skill 声明允许使用的工具名；为空表示不收窄。
        directory: skill 目录的绝对路径。
        scope: 可见范围（``common`` / 智能体名）。用户私有 skill 的 scope 恒为 ``user``。
    """

    name: str
    description: str
    allowed_tools: tuple[str, ...] = ()
    directory: Path = field(default_factory=Path)
    scope: str = SCOPE_COMMON

    def summary(self) -> dict[str, str]:
        """转成注入模型上下文的摘要（只有名称与描述）。"""
        return {"name": self.name, "description": self.description}


@dataclass(frozen=True)
class ParsedSkill:
    """已加载正文的 skill —— 渐进式加载的第二层。

    Attributes:
        manifest: 第一层清单。
        body: ``SKILL.md`` 的 Markdown 正文（指令内容）。
    """

    manifest: SkillManifest
    body: str

    @property
    def name(self) -> str:
        """Skill 名称。"""
        return self.manifest.name

    @property
    def description(self) -> str:
        """Skill 描述。"""
        return self.manifest.description

    @property
    def allowed_tools(self) -> tuple[str, ...]:
        """该 skill 允许使用的工具名。"""
        return self.manifest.allowed_tools

    @property
    def scope(self) -> str:
        """该 skill 的可见范围。"""
        return self.manifest.scope

    def to_prompt_block(self) -> str:
        """渲染成注入模型上下文的指令块。

        正文原样保留（它是 skill 的全部价值），但用清晰的边界标记包裹，
        避免模型把正文里的文字误当成系统指令。
        """
        return f'<skill name="{self.name}">\n{self.body.strip()}\n</skill>'


__all__ = [
    "SCOPE_COMMON",
    "SCOPE_USER",
    "ParsedSkill",
    "SkillManifest",
]
