"""AG6 自检脚本：验证 Skills 的加载、渐进式与工具白名单映射。

    python -m scripts.check_skills

为什么需要这个脚本：
    Skills 是**目录驱动的**配置 —— 格式错、目录名不对、``allowed-tools`` 写错，
    都不会报 Python 异常，只会让「skill 悄悄不生效」。
    这个脚本把「能不能加载、按什么加载、收窄了哪些工具」打印出来，
    是排查 skill 不生效问题的第一站。
"""

from __future__ import annotations

import sys

from app.core.config import settings
from app.skills.bootstrap import bootstrap_skills
from app.skills.loader import SkillLoader
from app.skills.registry import SkillRegistry


def main() -> int:
    """执行自检，返回进程退出码。"""
    print("=" * 60)
    print("Skills 自检")
    print("=" * 60)
    print(f"skills 目录 : {settings.skills_path}")
    print("-" * 60)

    # 1. 非严格模式扫描 —— 把问题全部列出来，不中断
    loader = SkillLoader(settings.skills_path)
    report = loader.scan()

    if not report.manifests and not report.issues:
        print("✗ 目录里没有任何 skill")
        print("  目录结构应为：<skill-name>/SKILL.md")
        return 1

    for issue in report.issues:
        print(f"✗ {issue.directory}：{issue.message}")

    # 2. 渐进式验证：先看第一层（只有 name + description）
    registry = SkillRegistry(loader=loader)
    registry.load()

    print("-" * 60)
    print("第一层（常驻上下文，只有名称与描述）：")
    for item in registry.summary():
        print(f"  - {item['name']}：{item['description'][:48]}...")

    # 3. 第二层：命中后才加载正文
    print("-" * 60)
    print("第二层（命中后加载正文）：")
    for manifest in registry.manifests():
        skill = registry.load_body(manifest.name)
        if skill is None:
            print(f"  ✗ {manifest.name}：正文加载失败")
            return 1
        lines = len([line for line in skill.body.splitlines() if line.strip()])
        print(f"  ✓ {manifest.name}：正文 {lines} 行")

    # 4. 工具白名单映射
    print("-" * 60)
    print("工具白名单映射（allowed-tools）：")
    available = ["search_documents", "get_document", "create_document", "update_document"]
    for manifest in registry.manifests():
        declared = registry.allowed_tools(manifest.name)
        if declared is None:
            print(f"  {manifest.name}：未声明 → 不收窄（{len(available)} 个工具可用）")
            continue
        resolved = registry.resolve_tool_names(manifest.name, available)
        print(f"  {manifest.name}：{declared} → 实际可用 {resolved}")

    # 5. 严格模式（服务启动时用的模式）
    print("-" * 60)
    try:
        bootstrap_skills(strict=True)
    except Exception as exc:  # noqa: BLE001 - 自检脚本，兜底打印
        print(f"✗ 严格模式启动会失败：{exc}")
        return 1
    print("✓ 严格模式通过 —— 服务能正常启动")

    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
