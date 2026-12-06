"""智能体 YAML 定义加载器。

**失败策略**：单个定义非法时**不阻断整体加载** ——
一个写错的 YAML 不该让整个智能体服务起不来。问题被收集进 ``LoadReport``，
由启动装配（``bootstrap.py``）决定是报警还是拒绝启动。

**为什么加载器容忍「未知字段」**：YAML 是给人手写的，
加一个不认识的字段不该让服务起不来（那是向前兼容问题）。
但**必填字段缺失**是硬错误 —— 缺 ``system_prompt`` 的智能体没有意义。

**校验多严**：只校验「结构性」问题（必填字段、类型、取值范围）。
「这个智能体该配哪些工具」是**业务判断**，交给运行时的注册表去管
（工具不存在时按交集裁剪，而不是拒绝加载整个定义）。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.agents.base import (
    REQUIRED_FIELDS,
    WRITE_MODES,
    AgentDefinition,
    DefinitionIssue,
)

logger = logging.getLogger(__name__)

# 智能体定义目录名
AGENT_FILE_SUFFIX = ".yaml"

# name 允许的字符：小写字母、数字、连字符、下划线
#
# **为什么允许下划线**（而 skill 的 name 不允许）：skill 的 name 要与
# [Agent Skills 规范](https://agentskills.io/specification) 一致；
# 而智能体名是**内部标识**，方案里约定的就是 ``kb_qa`` / ``doc_curation``。
# 两套命名空间互不相干，不必强行统一。
_NAME_PATTERN = re.compile(r"^[a-z0-9]+([_-][a-z0-9]+)*$")


@dataclass
class LoadReport:
    """加载报告。

    Attributes:
        definitions: 成功解析的定义。
        issues: 加载失败或被跳过的问题。
    """

    definitions: list[AgentDefinition] = field(default_factory=list)
    issues: list[DefinitionIssue] = field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        """是否没有任何问题。"""
        return not self.issues


class AgentDefinitionLoader:
    """从目录加载智能体定义。

    Attributes:
        agents_dir: 定义目录。
    """

    def __init__(self, agents_dir: Path) -> None:
        """初始化加载器。

        Args:
            agents_dir: 智能体定义目录。
        """
        self._agents_dir = Path(agents_dir)

    @property
    def agents_dir(self) -> Path:
        """定义目录。"""
        return self._agents_dir

    def scan(self) -> LoadReport:
        """扫描目录，解析全部定义。

        Returns:
            加载报告；单个文件出错不影响其他文件。
        """
        report = LoadReport()
        if not self._agents_dir.is_dir():
            return report

        for path in sorted(self._agents_dir.glob(f"*{AGENT_FILE_SUFFIX}")):
            definition, issue = self._read_one(path)
            if definition is not None:
                report.definitions.append(definition)
            if issue is not None:
                report.issues.append(issue)

        if report.issues:
            logger.warning(
                "智能体定义加载完成，但有 %d 个问题：%s",
                len(report.issues),
                "；".join(f"{item.source}: {item.message}" for item in report.issues),
            )
        return report

    def _read_one(
        self,
        path: Path,
    ) -> tuple[AgentDefinition | None, DefinitionIssue | None]:
        """读取并解析单个定义文件。

        Returns:
            ``(定义, 问题)``：成功时问题为 ``None``；失败时定义为 ``None``。
        """
        source = path.name
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            message = f"读取失败：{exc.__class__.__name__}"
            logger.error("智能体定义 %s：%s", source, message)
            return None, DefinitionIssue(source, message)

        try:
            payload = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            message = f"YAML 语法错误：{exc.__class__.__name__}"
            logger.error("智能体定义 %s：%s", source, message)
            return None, DefinitionIssue(source, message)

        if not isinstance(payload, dict):
            message = "定义文件必须是键值映射（YAML 字典）"
            logger.error("智能体定义 %s：%s", source, message)
            return None, DefinitionIssue(source, message)

        definition, errors = _build_definition(payload, source)
        if errors:
            detail = "；".join(errors)
            logger.error("智能体定义 %s 非法：%s", source, detail)
            return None, DefinitionIssue(source, detail)
        return definition, None


def _build_definition(
    payload: dict[str, object],
    source: str,
) -> tuple[AgentDefinition, list[str]]:
    """把 YAML 字典转成定义对象。

    Args:
        payload: YAML 字典。
        source: 来源文件名。

    Returns:
        ``(定义, 错误列表)``：错误列表非空时定义内容不可靠。
    """
    errors: list[str] = []

    missing = [field for field in REQUIRED_FIELDS if not payload.get(field)]
    if missing:
        errors.append(f"缺少必填字段：{', '.join(missing)}")

    name = str(payload.get("name", "")).strip()
    if name and not _NAME_PATTERN.match(name):
        errors.append(f"name {name!r} 不合法：只能是小写字母、数字、连字符或下划线")

    write_mode = str(payload.get("write_mode", "manual")).strip().lower()
    if write_mode not in WRITE_MODES:
        errors.append(f"write_mode {write_mode!r} 非法：只能是 {'/'.join(WRITE_MODES)} 之一")

    tools = _string_list(payload.get("tools"), "tools", errors)
    skills = _string_list(payload.get("skills"), "skills", errors)

    if errors:
        return AgentDefinition(name=name or "invalid", description="（定义非法）"), errors

    definition = AgentDefinition(
        name=name,
        description=str(payload.get("description", "")).strip(),
        system_prompt=str(payload.get("system_prompt", "")),
        version=str(payload.get("version", "0.1.0")),
        tools=tools,
        skills=skills,
        write_mode=write_mode,
        web_search=bool(payload.get("web_search", False)),
        source_path=source,
    )
    return definition, errors


def _string_list(value: object, field_name: str, errors: list[str]) -> list[str]:
    """把字段归一化成字符串列表。

    **允许单个字符串**：写 ``tools: search_chunks`` 比写列表更顺手，
    而这两种写法表达的是同一件事。

    Args:
        value: 原始值。
        field_name: 字段名（用于报错）。
        errors: 错误收集列表。

    Returns:
        字符串列表。
    """
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    errors.append(f"{field_name} 必须是字符串或字符串列表")
    return []


__all__ = ["AGENT_FILE_SUFFIX", "AgentDefinitionLoader", "LoadReport"]
