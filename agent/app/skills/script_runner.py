"""Skill 脚本执行：把 skill 的 ``scripts/*.py`` 交给沙箱跑。

**规则 A9**：「Skills 附带脚本一律经沙箱执行，禁止在 agent 进程内直接 ``exec``」。
本模块是这条规则的**唯一执行入口** —— 任何要跑 skill 脚本的代码都走这里。

**职责边界**：
- 本模块：定位脚本 → 读源码 → 交沙箱 → 整理结果
- 沙箱（``app/sandbox/``）：AST 校验 + 子进程隔离 + 资源上限

**路径安全**：脚本定位由 ``SkillLoader.find_script`` 负责（纯文件名 + 目录内校验），
本模块不再重复做路径拼接 —— 避免两处各写一半、互相漏判。

**扩展点**：将来支持 Shell 脚本时，只需在这里按扩展名分派到不同执行器，
沙箱侧不动（沙箱后端本身已按 ``SandboxBackend`` Protocol 抽象）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from app.sandbox.base import SandboxBackend, SandboxStatus
from app.sandbox.subprocess_backend import SubprocessSandboxBackend
from app.skills.base import SkillManifest
from app.skills.loader import SkillLoader

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ScriptOutcome:
    """脚本执行结果（skill 视角）。

    Attributes:
        skill_name: 所属 skill。
        script_name: 脚本文件名。
        status: 执行状态。
        result: 脚本返回的 ``RESULT`` 值（仅成功时有意义）。
        message: 面向人的说明。
    """

    skill_name: str
    script_name: str
    status: SandboxStatus
    result: Any = None
    message: str = ""

    @property
    def is_ok(self) -> bool:
        """是否执行成功。"""
        return self.status == SandboxStatus.OK


class SkillScriptRunner:
    """skill 脚本执行器。

    Attributes:
        loader: skill 加载器（负责定位脚本）。
        sandbox: 沙箱后端；为空时用默认的子进程后端。
    """

    def __init__(
        self,
        loader: SkillLoader,
        sandbox: SandboxBackend | None = None,
    ) -> None:
        """初始化执行器。

        Args:
            loader: skill 加载器。
            sandbox: 沙箱后端；为空时使用默认子进程后端。
        """
        self._loader = loader
        self._sandbox = sandbox or SubprocessSandboxBackend()

    @property
    def sandbox(self) -> SandboxBackend:
        """当前沙箱后端。"""
        return self._sandbox

    def run(
        self,
        manifest: SkillManifest,
        script_name: str,
        args: dict[str, Any] | None = None,
        *,
        timeout: int | None = None,
    ) -> ScriptOutcome:
        """执行 skill 内的脚本。

        Args:
            manifest: skill 清单。
            script_name: 脚本文件名（纯文件名，如 ``"analyze.py"``）。
            args: 传给脚本的 JSON 入参（脚本中以 ``INPUT`` 变量访问）。
            timeout: 覆盖默认墙钟超时（秒）。

        Returns:
            执行结果。脚本不存在时返回 ``NOT_FOUND`` 语义 ——
            注意沙箱状态枚举里没有「未找到」，因此这里用 ``ERROR``
            并在 message 里说明原因。
        """
        try:
            script_path = self._loader.find_script(manifest, script_name)
        except FileNotFoundError as exc:
            logger.warning("skill %s 的脚本不可用：%s", manifest.name, exc)
            return ScriptOutcome(
                skill_name=manifest.name,
                script_name=script_name,
                status=SandboxStatus.ERROR,
                message=str(exc),
            )

        try:
            source = script_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            message = f"读取脚本失败：{exc.__class__.__name__}"
            logger.error("skill %s：%s", manifest.name, message)
            return ScriptOutcome(
                skill_name=manifest.name,
                script_name=script_name,
                status=SandboxStatus.ERROR,
                message=message,
            )

        result = self._sandbox.execute(source, args=args or {}, timeout=timeout)
        return ScriptOutcome(
            skill_name=manifest.name,
            script_name=script_name,
            status=result.status,
            result=result.result if result.status == SandboxStatus.OK else None,
            message=result.message,
        )
