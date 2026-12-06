"""Skill 加载器：扫描 skills 目录，读出清单与正文。

**分层加载**是这个模块的核心价值：
启动时只读每个 skill 的 frontmatter（第一层），正文（第二层）在命中后才读。
因此 100 个 skill 的常驻上下文与 1 个 skill 几乎一样。

**三层目录结构**（方案 §3.6.5）：

```text
agent/skills/
├── common/           ← 公共池：所有智能体可引用
│   └── web-fetch/
└── kb_qa/            ← 智能体私有：仅该智能体
    └── kb-answer/
```

**为什么目录层级能表达可见性**：目录名即 scope ——
``common`` 是公共池，其余目录名是智能体名。这与 YAML 声明式分配
（``agents/kb_qa.yaml`` 的 ``skills:`` 列表）**分工**：

| 机制 | 作用 | 强度 |
|---|---|---|
| 目录层级 | **能不能看到**（物理隔离） | 强 |
| YAML ``skills:`` | **要不要注入正文**（软引用） | 弱 |

目录层级是硬边界 —— 智能体私有目录里的 skill **不会**出现在别的智能体的
L1 目录里；YAML 声明只是「我要用它的正文」。

**兼容旧布局**：``agent/skills/<name>/``（无 scope 目录）仍被识别，
scope 记为 ``common``。这样 M3.5 之前放进来的 skill 不用搬家。

**失败策略**：单个 skill 格式非法时**不阻断整体加载** ——
一个坏 skill 不该让整个智能体起不来。错误被收集进 ``LoadReport``，
由调用方决定是报警还是忽略。

但「静默忽略」也有代价：用户会以为 skill 生效了。因此
``LoadReport.issues`` 保留了完整原因，启动日志会把它打出来。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from app.skills.base import SCOPE_COMMON, ParsedSkill, SkillManifest
from app.skills.parser import ParseResult, normalize_allowed_tools, parse_skill_markdown

logger = logging.getLogger(__name__)

# skill 目录下的标准文件名与子目录
SKILL_FILE_NAME = "SKILL.md"
SCRIPTS_DIR_NAME = "scripts"

# 只加载以 `.py` 结尾的脚本；其它扩展名（M2 的 Shell 脚本）推迟
SUPPORTED_SCRIPT_SUFFIX = ".py"


@dataclass(frozen=True)
class LoadIssue:
    """一个加载问题。

    Attributes:
        directory: 出问题的 skill 目录名。
        message: 面向人的中文说明。
    """

    directory: str
    message: str


@dataclass
class LoadReport:
    """加载报告。

    Attributes:
        manifests: 成功解析的 skill 清单。
        issues: 加载失败或被跳过的问题。
    """

    manifests: list[SkillManifest] = field(default_factory=list)
    issues: list[LoadIssue] = field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        """是否没有任何问题。"""
        return not self.issues


class SkillLoader:
    """从磁盘加载 skill。

    职责边界：只管「读文件 + 解析」，不注册、不执行 ——
    注册见 ``registry.py``，执行见 ``script_runner.py``。
    """

    def __init__(self, skills_dir: Path) -> None:
        """初始化加载器。

        Args:
            skills_dir: skills 根目录。
        """
        self._skills_dir = Path(skills_dir)

    @property
    def skills_dir(self) -> Path:
        """skills 根目录。"""
        return self._skills_dir

    def scan(self) -> LoadReport:
        """扫描目录，读出全部 skill 清单（第一层）。

        **两级扫描**：先看根目录下的每个子目录是不是一个 scope 目录
        （含 ``SKILL.md`` 就是 skill，否则当成 scope 目录往里再扫一层）。
        这样既支持 ``skills/<name>/``（旧布局），也支持
        ``skills/<scope>/<name>/``（新布局）。

        Returns:
            加载报告。单个 skill 出错不影响其他 skill。
        """
        report = LoadReport()
        if not self._skills_dir.is_dir():
            return report

        for entry in sorted(self._skills_dir.iterdir()):
            if not entry.is_dir() or entry.name.startswith((".", "_")):
                continue

            if (entry / SKILL_FILE_NAME).is_file():
                # 旧布局：直接就是 skill（scope = common）
                self._collect(entry, SCOPE_COMMON, report)
                continue

            # 新布局：entry 是一个 scope 目录
            children = [
                item
                for item in sorted(entry.iterdir())
                if item.is_dir() and not item.name.startswith((".", "_"))
            ]
            if not children:
                # 空目录 —— 旧布局下它是个「缺 SKILL.md 的坏 skill」，
                # 新布局下它是个「空的 scope 目录」。两种都该报出来，
                # 否则运维写错了目录名也看不到任何提示。
                report.issues.append(
                    LoadIssue(entry.name, f"缺少 {SKILL_FILE_NAME}，已跳过该目录")
                )
                continue
            for skill_dir in children:
                self._collect(skill_dir, entry.name, report)

        if report.issues:
            logger.warning(
                "Skills 加载完成，但有 %d 个问题：%s",
                len(report.issues),
                "；".join(f"{item.directory}: {item.message}" for item in report.issues),
            )
        return report

    def _collect(self, directory: Path, scope: str, report: LoadReport) -> None:
        """扫描单个 skill 目录并把结果写进报告。

        Args:
            directory: skill 目录。
            scope: 所属 scope。
            report: 加载报告（原地修改）。
        """
        skill_file = directory / SKILL_FILE_NAME
        if not skill_file.is_file():
            report.issues.append(
                LoadIssue(directory.name, f"缺少 {SKILL_FILE_NAME}，已跳过该目录")
            )
            return

        manifest, issue = self._read_manifest(directory, skill_file, scope)
        if manifest is not None:
            report.manifests.append(manifest)
        if issue is not None:
            report.issues.append(issue)

    def _read_manifest(
        self,
        directory: Path,
        skill_file: Path,
        scope: str,
    ) -> tuple[SkillManifest | None, LoadIssue | None]:
        """读取单个 skill 的清单。

        Returns:
            ``(清单, 问题)``：成功时问题为 ``None``；失败时清单为 ``None``。
        """
        try:
            text = skill_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            message = f"读取 {SKILL_FILE_NAME} 失败：{exc.__class__.__name__}"
            logger.error("Skill %s：%s", directory.name, message)
            return None, LoadIssue(directory.name, message)

        result = parse_skill_markdown(text, directory_name=directory.name)
        if not result.is_ok:
            message = "；".join(error.message for error in result.errors)
            logger.error("Skill %s 格式非法：%s", directory.name, message)
            return None, LoadIssue(directory.name, message)

        return self._build_manifest(result, directory, scope), None

    def _build_manifest(
        self,
        result: ParseResult,
        directory: Path,
        scope: str,
    ) -> SkillManifest:
        """从解析结果构造清单。"""
        frontmatter = result.frontmatter
        return SkillManifest(
            name=str(frontmatter.get("name", directory.name)),
            description=str(frontmatter.get("description", "")),
            allowed_tools=normalize_allowed_tools(frontmatter.get("allowed-tools")),
            directory=directory,
            scope=scope,
        )

    def load_body(self, manifest: SkillManifest) -> ParsedSkill:
        """加载 skill 正文（第二层）。

        Args:
            manifest: 第一层清单。

        Returns:
            含正文的 skill。

        Raises:
            FileNotFoundError: ``SKILL.md`` 在扫描后被删除。
            OSError: 读取失败。
            ValueError: 重新解析时格式已非法（文件被改动）。
        """
        skill_file = manifest.directory / SKILL_FILE_NAME
        text = skill_file.read_text(encoding="utf-8")
        result = parse_skill_markdown(text, directory_name=manifest.directory.name)
        if not result.is_ok:
            messages = "；".join(error.message for error in result.errors)
            raise ValueError(f"Skill {manifest.name} 格式非法：{messages}")
        return ParsedSkill(manifest=manifest, body=result.body)

    def find_script(self, manifest: SkillManifest, script_name: str) -> Path:
        """定位 skill 内的脚本文件。

        Args:
            manifest: skill 清单。
            script_name: 脚本文件名（如 ``"analyze.py"``）。

        Returns:
            脚本绝对路径。

        Raises:
            FileNotFoundError: 脚本不存在、路径越权或扩展名不支持。

        Note:
            **路径越权防护**：脚本名必须是纯文件名（不含目录分隔符），
            且解析后的绝对路径必须仍位于 skill 的 ``scripts/`` 目录内 ——
            否则 ``../../etc/passwd`` 这类输入就能读到 skill 目录之外。
        """
        if not script_name or Path(script_name).name != script_name:
            raise FileNotFoundError(f"脚本名 {script_name!r} 不合法：只接受纯文件名")

        scripts_dir = (manifest.directory / SCRIPTS_DIR_NAME).resolve()
        target = (scripts_dir / script_name).resolve()

        # 越权检查：目标必须仍在 scripts 目录内
        if target.parent != scripts_dir:
            raise FileNotFoundError(f"脚本 {script_name!r} 不在 skill 的 scripts 目录内")
        if target.suffix != SUPPORTED_SCRIPT_SUFFIX:
            raise FileNotFoundError(
                f"暂只支持 {SUPPORTED_SCRIPT_SUFFIX} 脚本，收到 {target.suffix or '无扩展名'}"
            )
        if not target.is_file():
            raise FileNotFoundError(f"脚本 {script_name!r} 不存在")
        return target


__all__ = [
    "LoadIssue",
    "LoadReport",
    "SkillLoader",
    "SKILL_FILE_NAME",
    "SCRIPTS_DIR_NAME",
    "SUPPORTED_SCRIPT_SUFFIX",
]
