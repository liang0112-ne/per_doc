"""存量数据迁移脚本（命令行入口）。

用法：

```bash
# 迁移 SQLite 源库
python -m scripts.migrate_legacy_data --source D:/mindoc/mindoc_db

# 迁移 MySQL 源库（需安装 pymysql）
python -m scripts.migrate_legacy_data \
    --source "mysql+pymysql://user:pwd@127.0.0.1:3306/mindoc" \
    --legacy-root D:/mindoc

# 只看会迁移什么，不写库
python -m scripts.migrate_legacy_data --source D:/mindoc/mindoc_db --dry-run

# 迁移后把报告写成 JSON
python -m scripts.migrate_legacy_data --source D:/mindoc/mindoc_db --report report.json
```

脚本是**幂等**的：已存在的记录会被跳过并计入报告的「跳过」列，
反复执行不会产生重复数据。加 ``--overwrite`` 可覆盖已存在的记录。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from app.core.config import BASE_DIR, settings
from app.db.session import SessionLocal
from app.plugins import register_all
from scripts.migration.runner import LegacyMigrator, MigrationOptions, now_text
from scripts.migration.source import LegacySource, normalize_source_url

logger = logging.getLogger("scripts.migrate_legacy_data")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description="per_doc 存量数据迁移")
    parser.add_argument(
        "--source",
        required=True,
        help="源库地址：SQLite 文件路径，或完整连接串（如 mysql+pymysql://...）",
    )
    parser.add_argument(
        "--legacy-root",
        default=None,
        help="存量系统的工作目录（含 uploads 子目录），用于迁移附件物理文件；"
        "缺省时取源库所在目录的上级目录",
    )
    parser.add_argument(
        "--source-prefix",
        default="md_",
        help="源库表名前缀（默认 md_）",
    )
    parser.add_argument(
        "--report",
        default=None,
        help="把迁移报告写成 JSON 文件",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只读源库并打印将要迁移的内容，不写目标库",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="覆盖目标库中已存在的同名记录（默认跳过）",
    )
    parser.add_argument(
        "--no-copy-files",
        action="store_true",
        help="只迁移附件记录，不复制物理文件",
    )
    parser.add_argument(
        "--no-rebuild-index",
        action="store_true",
        help="迁移后不重建全文索引",
    )
    return parser.parse_args(argv)


def resolve_legacy_root(source_url: str, explicit: str | None) -> Path:
    """确定存量系统的工作目录。

    存量附件路径形如 ``uploads/{identify}/images/xxx.png``（相对工作目录），
    因此工作目录应是包含 ``uploads`` 子目录的那一层。

    解析顺序：
    1. 命令行显式指定
    2. SQLite 源库所在目录的上一级（存量把库文件放在工作目录下）
    3. 当前工作目录
    """
    if explicit:
        return Path(explicit).resolve()

    if "://" not in source_url or source_url.startswith("sqlite"):
        try:
            url = normalize_source_url(source_url)
            db_path = Path(url.replace("sqlite:///", "", 1))
            if db_path.parent.name == "database":
                # 存量把库文件放在工作目录的 database 子目录下
                return db_path.parent.parent.resolve()
            return db_path.parent.resolve()
        except ValueError:
            pass

    return Path.cwd().resolve()


def main(argv: list[str] | None = None) -> int:
    """脚本入口。"""
    logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
    args = parse_args(argv)

    # 渲染器等插件是迁移的一部分（文档内容要重新渲染），先注册
    register_all()

    try:
        source_url = normalize_source_url(args.source)
    except ValueError as exc:
        logger.error("源库地址无效：%s", exc)
        return 2

    legacy_root = resolve_legacy_root(source_url, args.legacy_root)
    options = MigrationOptions(
        legacy_root=legacy_root,
        rebuild_index=not args.no_rebuild_index,
        copy_files=not args.no_copy_files,
        source_prefix=args.source_prefix,
        overwrite=args.overwrite,
    )

    logger.info("源库：%s", source_url)
    logger.info("存量工作目录：%s", legacy_root)
    logger.info("目标库：%s", settings.database_url)

    with LegacySource(source_url, prefix=args.source_prefix) as source:
        if args.dry_run:
            return _dry_run(source)

        with SessionLocal() as db:
            migrator = LegacyMigrator(db, source, options)
            report = migrator.run()

    print(report.format_text())
    logger.info("迁移完成时间：%s", now_text())

    if args.report:
        Path(args.report).write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.info("报告已写入 %s", args.report)

    if report.total_failed:
        logger.warning("有 %s 条记录迁移失败，详见报告明细", report.total_failed)
        return 1
    return 0


def _dry_run(source: LegacySource) -> int:
    """只读源库，打印各表记录数与目标库路径。"""
    print()
    print("=" * 64)
    print("存量数据迁移（试运行，不写库）")
    print("=" * 64)
    print(f"{'源表':<28}{'记录数':>10}")
    print("-" * 64)
    for table in (
        "members",
        "itemsets",
        "books",
        "documents",
        "document_history",
        "attachment",
        "options",
        "logs",
    ):
        try:
            count = source.count(table)
        except ValueError as exc:
            count = f"不可读（{exc}）"
        print(f"{source.table_name(table):<28}{count:>10}")
    print("-" * 64)
    print(f"目标库：{settings.database_url}")
    print(f"工程根目录：{BASE_DIR}")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
