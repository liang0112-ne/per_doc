"""全文索引重建脚本。

用法：

```bash
python -m scripts.rebuild_search_index
```

适用场景：
- 存量数据迁移后需要为已有文档建立索引
- 索引表被误删或与正文不一致
- 分词规则升级（如切换 jieba 版本）后需要重建

索引是派生数据，重建不会影响正文数据。
"""

from __future__ import annotations

import argparse
import logging
import sys

from app.db.session import SessionLocal
from app.services import search_service

logger = logging.getLogger("scripts.rebuild_search_index")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description="per_doc 全文索引重建")
    parser.add_argument(
        "--check",
        action="store_true",
        help="只检查索引状态，不执行重建",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """脚本入口。"""
    logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
    args = parse_args(argv)

    with SessionLocal() as db:
        search_service.ensure_index(db)
        if args.check:
            logger.info("索引状态检查完成")
            return 0
        count = search_service.rebuild_index(db)
        logger.info("索引重建完成，共写入 %s 篇文档", count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
