"""智能体定义的数据结构与 YAML 契约。

**为什么智能体用 YAML 声明**（规则 B5）：新增一个智能体**只加一个 YAML 文件**，
不改任何 Python 代码。这让「扩展到 3~4 个智能体」从「改代码 + 发版」变成
「加文件 + 重启」，是 R2（智能体可扩展）的直接落地。

**声明式定义的边界**：YAML 只声明**配置**（工具、提示词、技能、权限），
**不含逻辑**。需要逻辑的东西（工具实现、中间件、路由）走代码。
这不是能力不足，而是刻意的取舍 —— 配置可被校验、可被 diff、可被非工程师改；
而逻辑放进 YAML 会立刻失控。

**YAML 字段**：

```yaml
name: kb_qa                # 必填，唯一标识
description: 知识库问答    # 必填，给人看
version: 0.1.0            # 可选
system_prompt: |          # 必填，系统提示词
  ...
tools:                    # 可选，工具名或模式
  - search_chunks
  - get_document
skills:                   # 可选，技能名（会命中并注入正文）
  - kb-answer
write_mode: manual        # 可选，写模式默认
web_search: false         # 可选，是否允许联网
```

**为什么 ``tools`` 允许模式而不是只允许精确名**：精确名太啰嗦
（写 6 个文档工具的全名），模式匹配（``document`` → ``document_*``）
让 YAML 可读。匹配规则由 ``ToolRegistry.resolve_by_pattern`` 实现，
且**收紧到下划线边界**（避免 ``order`` 命中 ``reorder_item``）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# 写模式取值
WRITE_MODES: tuple[str, ...] = ("auto", "manual", "mixed")

# 智能体定义的必填字段
REQUIRED_FIELDS: tuple[str, ...] = ("name", "description", "system_prompt")


@dataclass
class AgentDefinition:
    """一个智能体的声明式定义。

    Attributes:
        name: 智能体名（唯一标识）。
        description: 描述（给人看，也会进路由提示词）。
        version: 版本号。
        system_prompt: 系统提示词。
        tools: 工具名 / 模式列表。
        skills: 技能名列表（命中后注入正文）。
        write_mode: 写模式默认（``auto`` / ``manual`` / ``mixed``）。
        web_search: 是否允许联网。
        source_path: 定义文件路径（用于报错定位）。
    """

    name: str
    description: str
    system_prompt: str = ""
    version: str = "0.1.0"
    tools: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    write_mode: str = "manual"
    web_search: bool = False
    source_path: str = ""

    def is_read_only(self) -> bool:
        """是否只读。

        **判据是「有没有写工具」而不是「write_mode 字段」** ——
        字段是人写的，可能漏；工具列表是实际的，写工具存在就是能写。
        两者冲突时以工具列表为准（见 ``loader.py`` 的校验）。
        """
        return self.write_mode == "auto" and not self.tools

    def capabilities(self) -> list[str]:
        """列出这个智能体**能做什么**（给前端的切换入口用）。

        **为什么要显式声明能力**：用户在对话页切换智能体时，
        必须能一眼看出「这个会不会改我的文档」。只给一个名字
        （``kb_qa`` / ``doc_curation``）没人知道差别 ——
        而选错了的代价是「它要改我的东西」。

        **能力从定义推导而不是另配一个字段**：另配字段就多一处
        可能与实际工具不一致的地方（人改了 tools 忘了改 capability）。
        从 ``tools`` / ``web_search`` 推导，**不可能不一致**。

        **取值**：

        - ``read`` —— 能读文档（几乎所有智能体都有）；
        - ``write`` —— 能改文档（会挂起审批）；
        - ``web`` —— 能访问外网。
        """
        from app.tools.write_tools import WRITE_TOOL_NAMES

        result = ["read"]
        if self._has_write_tool(WRITE_TOOL_NAMES):
            result.append("write")
        if self.web_search:
            result.append("web")
        return result

    def _has_write_tool(self, write_tool_names: tuple[str, ...]) -> bool:
        """是否声明了写工具。

        **匹配规则与 ``runtime_service._defines_write`` 一致**
        （精确 → 下划线前缀 → 子串）：两处口径不同会出现
        「声明了却判定为只读」的错配 —— 前端会给用户错误的预期。

        Args:
            write_tool_names: 写工具名清单。

        Returns:
            是否声明了写工具。
        """
        for pattern in self.tools:
            name = str(pattern or "").strip()
            if not name:
                continue
            if name in write_tool_names:
                return True
            if any(tool.startswith(name + "_") for tool in write_tool_names):
                return True
            if any(name in tool for tool in write_tool_names):
                return True
        return False

    def to_summary(self) -> dict[str, Any]:
        """转成清单条目（给前端 / 路由用）。

        **为什么带 ``capabilities``**：前端的智能体切换入口要靠它
        提示「这个智能体会改文档」。只给名字的话，用户在两个名字之间
        只能盲选。

        Returns:
            摘要字典。
        """
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "capabilities": self.capabilities(),
            "write_mode": self.write_mode,
        }


@dataclass
class DefinitionIssue:
    """一个定义问题。

    Attributes:
        source: 出问题的文件。
        message: 面向人的中文说明。
    """

    source: str
    message: str


__all__ = [
    "REQUIRED_FIELDS",
    "WRITE_MODES",
    "AgentDefinition",
    "DefinitionIssue",
]
