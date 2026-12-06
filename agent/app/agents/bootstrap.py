"""智能体装配：启动时扫描定义目录并登记到注册表。

**严格模式的取舍**：与 Skills 一致 —— 定义格式非法时**让服务起不来**。
理由：智能体定义是**代码级的配置**（它决定了这个智能体会用什么工具、
能写什么），一个写错的 YAML 会让智能体「以错误的能力运行」——
比如本该只读却挂了写工具。这比启动失败危险得多。

**但单个文件出错不该阻断全部**：因此是「**任一文件出错即拒绝启动**」
而不是「全部失败才拒绝」——
一个坏文件意味着某个智能体的行为不确定，不能让它带着不确定的行为上线。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from app.agents.base import AgentDefinition
from app.agents.loader import AgentDefinitionLoader, LoadReport
from app.agents.registry import AgentRegistry, registry

logger = logging.getLogger(__name__)


class AgentLoadError(Exception):
    """智能体定义加载失败。"""


@dataclass
class BootstrapResult:
    """装配结果。

    Attributes:
        agent_names: 已登记的智能体名。
        report: 加载报告。
    """

    agent_names: list[str] = field(default_factory=list)
    report: LoadReport = field(default_factory=LoadReport)


def bootstrap_agents(
    agents_dir: Path,
    target: AgentRegistry | None = None,
    *,
    strict: bool = True,
) -> BootstrapResult:
    """扫描目录并登记智能体定义。

    Args:
        agents_dir: 定义目录。
        target: 目标注册表；为空时用进程级注册表。
        strict: 严格模式；有非法定义时抛错。

    Returns:
        装配结果。

    Raises:
        AgentLoadError: 严格模式下存在非法定义。
    """
    registry_target = target or registry
    report = AgentDefinitionLoader(agents_dir).scan()

    if strict and report.issues:
        details = "；".join(f"{item.source}: {item.message}" for item in report.issues)
        raise AgentLoadError(f"智能体定义加载失败：{details}")

    # 同名定义冲突：后加载的会覆盖先加载的 —— 明确报出来
    seen: dict[str, str] = {}
    duplicates: list[str] = []
    for definition in report.definitions:
        if definition.name in seen:
            duplicates.append(f"{definition.name}（{seen[definition.name]} 与 {definition.source_path}）")
        seen[definition.name] = definition.source_path
    if duplicates:
        message = f"智能体定义重名：{'；'.join(duplicates)}"
        if strict:
            raise AgentLoadError(message)
        logger.warning(message)

    registry_target.load(report.definitions)
    return BootstrapResult(
        agent_names=registry_target.names(),
        report=report,
    )


def load_definitions(agents_dir: Path) -> list[AgentDefinition]:
    """只读取定义（不登记）。

    Args:
        agents_dir: 定义目录。

    Returns:
        定义列表；单个文件非法时跳过。
    """
    return AgentDefinitionLoader(agents_dir).scan().definitions


__all__ = ["AgentLoadError", "BootstrapResult", "bootstrap_agents", "load_definitions"]
