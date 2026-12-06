"""Skills 启动装配：把 skill 加载进运行时注册表。

**为什么需要单独一层**：``loader.py`` 只管读盘，``registry.py`` 只管登记，
而「启动时该怎么做、失败了怎么办」是**部署策略**问题 —— 放在这里最合适。

**失败策略：严格模式（启动即失败）**

``SKILL.md`` 格式非法时**服务拒绝启动**，并指出是哪个 skill、哪一条不合格。

理由：
- skills 目录是**运维直接编辑**的（不是用户上传），格式错误几乎总是笔误
- 静默跳过会让「我明明写了 skill 却不生效」变成极难排查的问题
- 一个坏 skill 让整个智能体起不来，代价远大于收益 —— 但**报错**比**静默**
  好得多

**扩展点**：将来支持「运行时热加载」或「外部 skill 导入」时，
可以引入非严格模式（跳过并登记 issue），主流程不用改。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from app.core.exceptions import AgentError
from app.skills.loader import LoadIssue, LoadReport, SkillLoader
from app.skills.registry import SkillRegistry, registry

logger = logging.getLogger(__name__)


class SkillsLoadError(AgentError):
    """Skills 加载失败：目录中存在不合法的 skill。

    Attributes:
        issues: 全部问题列表。
    """

    code = 4001
    message = "Skills 加载失败"

    def __init__(self, issues: list[LoadIssue]) -> None:
        detail = "；".join(f"{item.directory}: {item.message}" for item in issues)
        super().__init__(f"{self.message}：{detail}", detail=detail)
        self.issues = issues


@dataclass
class BootstrapResult:
    """启动装配结果。

    Attributes:
        registry: 已装填的注册表。
        report: 加载报告。
    """

    registry: SkillRegistry
    report: LoadReport

    @property
    def skill_names(self) -> list[str]:
        """已登记的 skill 名。"""
        return self.registry.names()


def bootstrap_skills(
    skills_dir: Path | None = None,
    *,
    strict: bool = True,
) -> BootstrapResult:
    """加载 skills 并登记进运行时注册表。

    Args:
        skills_dir: skills 根目录；为空时用配置里的 ``AGENT_SKILLS_DIR``。
        strict: 严格模式。为 True 时遇到非法 skill 直接抛 :class:`SkillsLoadError`；
            为 False 时跳过并把问题留在报告里。

    Returns:
        装配结果。

    Raises:
        SkillsLoadError: 严格模式下遇到非法 skill。
    """
    from app.core.config import settings

    directory = skills_dir if skills_dir is not None else settings.skills_path
    registry.loader = SkillLoader(directory)

    report = registry.load()
    if report.issues and strict:
        raise SkillsLoadError(report.issues)

    logger.info(
        "Skills 装配完成：%d 个可用%s",
        len(report.manifests),
        f"，{len(report.issues)} 个问题" if report.issues else "",
    )
    return BootstrapResult(registry=registry, report=report)
