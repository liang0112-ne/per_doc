"""Skills 子系统：规范解析 + 渐进式加载 + 脚本沙箱执行。

**分层**（依赖方向单向：下层不知道上层存在）：

```text
base.py            数据结构（SkillManifest / ParsedSkill）
  ↑ parser.py      纯函数解析（frontmatter 拆分 + 校验）
  ↑ loader.py      文件系统侧（扫描目录、读正文、定位脚本）
  ↑ registry.py    运行时注册表（渐进加载 + allowed-tools 映射）
  ↑ script_runner.py  脚本执行（交沙箱）
  ↑ bootstrap.py   启动装配（部署策略：严格模式）
```

**与沙箱的关系**：skill 脚本**一律**经 ``app/sandbox/`` 执行（规则 A9），
本子包不直接 ``exec`` 任何用户脚本。
"""

from app.skills.base import SCOPE_COMMON, SCOPE_USER, ParsedSkill, SkillManifest
from app.skills.bootstrap import BootstrapResult, SkillsLoadError, bootstrap_skills
from app.skills.catalog import OverlaySkill, SkillCatalog
from app.skills.installer import (
    InstallIssue,
    InstallOutcome,
    SkillInstaller,
    UrlSkillInstaller,
    ValidationResult,
)
from app.skills.loader import LoadIssue, LoadReport, SkillLoader
from app.skills.parser import ParseError, ParseResult, parse_skill_markdown
from app.skills.registry import SkillRegistry, registry
from app.skills.script_runner import ScriptOutcome, SkillScriptRunner
from app.skills.user_store import UserSkill, UserSkillProvider

__all__ = [
    "SCOPE_COMMON",
    "SCOPE_USER",
    "BootstrapResult",
    "InstallIssue",
    "InstallOutcome",
    "LoadIssue",
    "LoadReport",
    "OverlaySkill",
    "ParseError",
    "ParseResult",
    "ParsedSkill",
    "ScriptOutcome",
    "SkillCatalog",
    "SkillInstaller",
    "SkillLoader",
    "SkillManifest",
    "SkillRegistry",
    "SkillScriptRunner",
    "SkillsLoadError",
    "UrlSkillInstaller",
    "UserSkill",
    "UserSkillProvider",
    "ValidationResult",
    "bootstrap_skills",
    "parse_skill_markdown",
    "registry",
]
