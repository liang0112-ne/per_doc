"""Skill 运行时注册表（唯一注册入口）。

与工具注册表（``app/tools/registry.py``）同构的工程习惯：
登记与查询集中在一处，不散落在各处。

**注册表管三件事**：

1. **常驻清单**：全部 skill 的 ``name`` + ``description``，供模型判断相关性
2. **渐进加载**：命中后才读正文，正文缓存在注册表里（同一进程内只读一次）
3. **工具白名单映射**：`allowed-tools`` 决定某个 skill 能用哪些工具

**为什么工具白名单映射在这里做**：``allowed-tools`` 是 skill 声明的「能力边界」，
把它翻译成「本次运行给模型看哪些工具」需要知道工具注册表的内容 ——
而工具注册表是全局的，注册表持有它最自然。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from app.skills.base import ParsedSkill, SkillManifest
from app.skills.loader import LoadReport, SkillLoader

logger = logging.getLogger(__name__)


@dataclass
class SkillRegistry:
    """Skill 运行时注册表。

    Attributes:
        loader: 加载器（负责读盘）；为空表示尚未绑定目录，
            此时 ``load`` 会用配置里的 skills 目录重新绑定。
        _manifests: 名称 → 清单。
        _bodies: 名称 → 已加载正文（渐进式的第二层缓存）。
    """

    loader: SkillLoader | None = None
    _manifests: dict[str, SkillManifest] = field(default_factory=dict)
    _bodies: dict[str, ParsedSkill] = field(default_factory=dict)

    def _ensure_loader(self) -> SkillLoader:
        """确保加载器已就绪，必要时按配置重新绑定。"""
        if self.loader is None:
            from app.core.config import settings

            self.loader = SkillLoader(settings.skills_path)
        return self.loader

    # ---------- 登记 ----------

    def load(self) -> LoadReport:
        """扫描磁盘并登记全部 skill。

        Returns:
            加载报告（含被跳过的目录与原因）。
        """
        report = self._ensure_loader().scan()
        self._manifests.clear()
        self._bodies.clear()
        for manifest in report.manifests:
            self._manifests[manifest.name] = manifest
        logger.info("已登记 %d 个 skill", len(self._manifests))
        return report

    def register(self, manifest: SkillManifest) -> None:
        """登记单个 skill（不经磁盘扫描）。

        主要供测试与将来「运行时热加载」使用。

        Args:
            manifest: skill 清单。
        """
        self._manifests[manifest.name] = manifest

    def unregister(self, name: str) -> bool:
        """注销一个 skill。

        Args:
            name: skill 名。

        Returns:
            是否确实移除了该 skill。
        """
        self._bodies.pop(name, None)
        return self._manifests.pop(name, None) is not None

    def clear(self) -> None:
        """清空全部登记内容。"""
        self._manifests.clear()
        self._bodies.clear()

    # ---------- 查询 ----------

    def names(self) -> list[str]:
        """全部 skill 名（已排序）。"""
        return sorted(self._manifests)

    def manifests(self) -> list[SkillManifest]:
        """全部 skill 清单（已排序）。"""
        return [self._manifests[name] for name in sorted(self._manifests)]

    def get_manifest(self, name: str) -> SkillManifest | None:
        """按名取清单（不加载正文）。"""
        return self._manifests.get(name)

    def exists(self, name: str) -> bool:
        """skill 是否存在。"""
        return name in self._manifests

    def summary(self) -> list[dict[str, str]]:
        """全部 skill 的摘要 —— **这是常驻注入模型上下文的内容**。

        只含 name 与 description，skill 数量增长时上下文几乎不变。
        """
        return [manifest.summary() for manifest in self.manifests()]

    # ---------- 渐进式加载 ----------

    def load_body(self, name: str) -> ParsedSkill | None:
        """加载 skill 正文（第二层），并缓存。

        Args:
            name: skill 名。

        Returns:
            含正文的 skill；skill 不存在或格式非法时返回 ``None``。
        """
        cached = self._bodies.get(name)
        if cached is not None:
            return cached

        manifest = self._manifests.get(name)
        if manifest is None:
            return None

        try:
            skill = self._ensure_loader().load_body(manifest)
        except (OSError, ValueError) as exc:
            logger.error("加载 skill %s 正文失败：%s", name, exc)
            return None

        self._bodies[name] = skill
        return skill

    def prompt_blocks(self, names: list[str]) -> list[str]:
        """把指定 skill 渲染成注入上下文的指令块。

        Args:
            names: skill 名列表（通常由模型根据摘要挑出）。

        Returns:
            指令块文本列表；不存在的 skill 被静默跳过。
        """
        blocks: list[str] = []
        for name in names:
            skill = self.load_body(name)
            if skill is None:
                continue
            blocks.append(skill.to_prompt_block())
        return blocks

    # ---------- 工具白名单映射 ----------

    def allowed_tools(self, name: str) -> list[str] | None:
        """取某个 skill 允许使用的工具名。

        Args:
            name: skill 名。

        Returns:
            工具名列表；skill 未声明 ``allowed-tools`` 时返回 ``None``，
            表示**不收窄**（用全部工具）。
        """
        manifest = self._manifests.get(name)
        if manifest is None:
            return None
        if not manifest.allowed_tools:
            return None
        return list(manifest.allowed_tools)

    def resolve_tool_names(
        self,
        skill_name: str | None,
        available: list[str],
    ) -> list[str]:
        """按 skill 的声明收窄可用工具。

        Args:
            skill_name: 当前启用的 skill；为空表示不收窄。
            available: 工具注册表中全部可用工具名。

        Returns:
            本次运行应暴露给模型的工具名列表。

        Note:
            声明了但**不存在**的工具名被丢弃（只取交集）——
            skill 声明了尚未实现的工具时，不该让模型看到不存在的工具名。
        """
        if skill_name is None:
            return list(available)
        declared = self.allowed_tools(skill_name)
        if declared is None:
            return list(available)
        allowed = set(declared)
        return [name for name in available if name in allowed]


# 进程级唯一注册表
registry = SkillRegistry()
