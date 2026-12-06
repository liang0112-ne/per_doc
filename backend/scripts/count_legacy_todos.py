"""遗留待办统计脚本。

统计 `docs/modules/*.md` 各模块「遗留待办 / 遗留观察」区块的条目数与闭环情况。

用法：

```bash
python -m scripts.count_legacy_todos
python -m scripts.count_legacy_todos --list
python -m scripts.count_legacy_todos --file BACKEND
```

用途：
    `docs/ARCHITECTURE.md` §5.4「遗留待办总清单」的口径由本脚本产出 ——
    文档里写的区块数 / 条目数 / 已闭环数 / 未闭环数都应与本脚本的输出一致，
    避免手工维护时出现偏差。

解析口径：
    模块档案位于 `docs/modules/*.md`，每个模块以 `### <模块号> ...` 开头，
    其下的 `#### 遗留待办` / `#### 遗留观察` 为待办区块，区块内的列表项为条目。
    占位区块（内容仅「（无）」）是模块档案为统一结构补的，不计入区块数。

闭环判定规则（与 §5.4 约定一致）：
    条目文本含 `→ **已在**` / `→ **已解决**` / `→ **保留**` 视为已闭环。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# 模块档案目录：per_doc/docs/modules/，本脚本位于 per_doc/backend/scripts/
MODULES_DIR = Path(__file__).resolve().parents[2] / "docs" / "modules"

# 模块级标题：### B1 基础设施（2026-11-24）
MODULE_RE = re.compile(r"^###\s+([A-Z]+[0-9]+)\s")
# 「遗留待办 / 遗留观察」区块标题
BLOCK_RE = re.compile(r"^####\s+遗留(待办|观察)\s*$")
# 区块内的条目（列表项）
ITEM_RE = re.compile(r"^\s*- (.*)$")
# 闭环标记
CLOSED_RE = re.compile(r"→\s*\*\*(已在|已解决|保留)")
# 空区块占位符
EMPTY_PLACEHOLDER = "（无）"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description="per_doc 遗留待办统计")
    parser.add_argument(
        "--list",
        action="store_true",
        help="列出未闭环条目",
    )
    parser.add_argument(
        "--file",
        default="",
        help="只统计指定档案文件（如 BACKEND / FRONTEND / REFACTORING / AGENT）",
    )
    return parser.parse_args(argv)


def collect_by_file(path: Path) -> tuple[int, list[tuple[str, bool]]]:
    """扫描单个档案文件，返回（区块数, [(条目文本, 是否已闭环), ...]）。

    区块数口径与重构前的统计脚本保持一致：按「遗留待办 / 遗留观察」区块标题计数。
    模块档案为统一结构补的纯占位区块（内容仅「（无）」）不计入 —— 它们不对应
    原文档中的任何区块。
    """
    lines = path.read_text(encoding="utf-8").splitlines()

    blocks = 0
    items: list[tuple[str, bool]] = []
    in_block = False
    block_has_item = False

    for line in lines:
        if BLOCK_RE.match(line):
            if in_block:
                blocks += 1
            in_block = True
            block_has_item = False
            continue
        if not in_block:
            continue
        # 遇到下一个小节标题即结束当前区块
        if line.startswith("#### ") or line.startswith("### "):
            if block_has_item:
                blocks += 1
            in_block = False
            continue
        match = ITEM_RE.match(line)
        if match:
            text = match.group(1).strip()
            if text == EMPTY_PLACEHOLDER:
                # 占位区块：不计条目，也不计区块数
                block_has_item = False
                in_block = False
                continue
            items.append((text, bool(CLOSED_RE.search(line))))
            block_has_item = True

    if in_block and block_has_item:
        blocks += 1
    return blocks, items


def collect(target: str = "") -> dict[str, tuple[int, list[tuple[str, bool]]]]:
    """扫描档案目录，返回 {文件名: (区块数, 条目列表)}。"""
    if not MODULES_DIR.is_dir():
        raise SystemExit(f"未找到模块档案目录：{MODULES_DIR}")

    files = sorted(MODULES_DIR.glob("*.md"))
    if target:
        files = [f for f in files if f.stem.upper() == target.upper()]
        if not files:
            raise SystemExit(f"未找到档案文件：{target}")

    return {f.stem: collect_by_file(f) for f in files}


def main(argv: list[str] | None = None) -> int:
    """脚本入口。"""
    args = parse_args(argv)

    result = collect(args.file)

    total_blocks = 0
    total_items: list[tuple[str, bool]] = []
    for stem, (blocks, items) in result.items():
        closed = sum(1 for _, is_closed in items if is_closed)
        print(f"[{stem}] 区块数: {blocks} 条目数: {len(items)} "
              f"已闭环: {closed} 未闭环: {len(items) - closed}")
        total_blocks += blocks
        total_items.extend(items)

    closed = sum(1 for _, is_closed in total_items if is_closed)
    print("----")
    print(f"区块数: {total_blocks}")
    print(f"条目数: {len(total_items)}")
    print(f"已闭环: {closed}")
    print(f"未闭环: {len(total_items) - closed}")

    if args.list:
        print("---- 未闭环条目 ----")
        for text, is_closed in total_items:
            if not is_closed:
                print(" -", text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
