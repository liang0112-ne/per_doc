"""检索效果评测脚本。

B10 遗留项：方案 §风险表要求「准备 100 条真实查询做对比评测」。
存量数据迁移完成后（B14），本脚本用真实库内容生成 100 条查询，
对比 FTS5 与 LIKE 两种检索方式的结果，评估召回质量。

评测口径：

- **召回率**：LIKE 命中集合被 FTS 覆盖的比例。两者的差集说明：
  - FTS 独有 —— 分词带来的增益（中文场景下 LIKE 只能整串匹配）
  - LIKE 独有 —— FTS 的漏召回，需要排查（通常是分词口径不一致或生僻词）
- **命中率**：查询在库中有多少能返回结果，反映索引覆盖度。

用法：

```bash
python -m scripts.evaluate_search --count 100
```
"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import fts
from app.db.session import SessionLocal
from app.models.document import Document
from app.plugins import register_all
from app.services import search_service
from app.utils.tokenizer import tokenize

logger = logging.getLogger("scripts.evaluate_search")

# 默认评测查询数量
QUERY_COUNT = 100

# 单条查询的最大取样数（保证召回率统计不被分页截断）
DEFAULT_PAGE_SIZE = 500


@dataclass
class QueryCase:
    """一条评测查询的结果。"""

    keyword: str
    # LIKE 命中的文档 id
    like_ids: set[int] = field(default_factory=set)
    # FTS 命中的文档 id
    fts_ids: set[int] = field(default_factory=set)
    # FTS 是否可用
    fts_available: bool = True

    @property
    def fts_only(self) -> set[int]:
        """FTS 独有（分词增益）。"""
        return self.fts_ids - self.like_ids

    @property
    def like_only(self) -> set[int]:
        """LIKE 独有（FTS 漏召回）。"""
        return self.like_ids - self.fts_ids


@dataclass
class EvaluationResult:
    """评测汇总。"""

    cases: list[QueryCase] = field(default_factory=list)
    fts_available: bool = True

    @property
    def total(self) -> int:
        """评测查询总数。"""
        return len(self.cases)

    @property
    def hit_count(self) -> int:
        """有命中的查询数。"""
        return sum(1 for case in self.cases if case.fts_ids or case.like_ids)

    @property
    def fts_only_total(self) -> int:
        """FTS 独有的文档总数。"""
        return sum(len(case.fts_only) for case in self.cases)

    @property
    def like_only_total(self) -> int:
        """LIKE 独有的文档总数。"""
        return sum(len(case.like_only) for case in self.cases)

    @property
    def recall_rate(self) -> float:
        """FTS 相对 LIKE 的召回率（LIKE 命中集合被 FTS 覆盖的比例）。"""
        like_total = sum(len(case.like_ids) for case in self.cases)
        if like_total == 0:
            return 1.0
        covered = sum(len(case.like_ids & case.fts_ids) for case in self.cases)
        return covered / like_total


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description="per_doc 检索效果评测")
    parser.add_argument("--count", type=int, default=QUERY_COUNT, help="评测查询数量")
    parser.add_argument(
        "--page-size", type=int, default=DEFAULT_PAGE_SIZE, help="单条查询的最大取样数"
    )
    return parser.parse_args(argv)


def build_queries(db: Session, count: int) -> list[str]:
    """从库中真实文档标题生成评测查询。

    用真实标题而非人造词，才能反映「用户在真实内容里搜什么」。
    取标题中的中文片段（2 字以上）作为关键词 —— 1 字词在中文里
    歧义太大，命中数会失真。
    """
    documents = list(db.scalars(select(Document.document_name).limit(count * 5)).all())
    keywords: list[str] = []
    for name in documents:
        for token in tokenize(name):
            # 只取长度 >= 2 的 token，单字词命中面过大
            if len(token) >= 2 and token not in keywords:
                keywords.append(token)
            if len(keywords) >= count:
                return keywords
    return keywords


def evaluate(db: Session, keywords: list[str], page_size: int) -> EvaluationResult:
    """逐条查询评测两种检索方式。"""
    connection = db.connection()
    fts_ready = fts.is_sqlite(connection) and fts.fts5_available(connection)

    result = EvaluationResult(fts_available=fts_ready)
    for keyword in keywords:
        case = QueryCase(keyword=keyword, fts_available=fts_ready)

        if fts_ready:
            hits, _total = search_service._search_by_fts(connection, keyword, None)
            case.fts_ids = {hit.document_id for hit in hits}

        like_hits, _total = search_service._search_by_like(db, keyword, None)
        case.like_ids = {hit.document_id for hit in like_hits}

        result.cases.append(case)
    return result


def format_report(result: EvaluationResult) -> str:
    """渲染评测报告。"""
    hit_rate = result.hit_count / result.total * 100 if result.total else 0.0
    lines = ["", "=" * 64, "检索效果评测", "=" * 64]
    lines.append(f"评测查询数：{result.total}")
    lines.append(f"有命中的查询：{result.hit_count}（{hit_rate:.1f}%）")
    lines.append(f"FTS5 可用：{'是' if result.fts_available else '否（仅 LIKE 口径）'}")
    lines.append(f"FTS 相对 LIKE 的召回率：{result.recall_rate * 100:.2f}%")
    lines.append(f"FTS 独有命中（分词增益）：{result.fts_only_total} 条")
    lines.append(f"LIKE 独有命中（FTS 漏召回）：{result.like_only_total} 条")

    # 列出漏召回最多的查询，供人工排查
    leaks = sorted(result.cases, key=lambda case: len(case.like_only), reverse=True)
    top_leaks = [case for case in leaks if case.like_only][:10]
    if top_leaks:
        lines.append("")
        lines.append("漏召回最多的查询")
        for case in top_leaks:
            lines.append(f"  - 「{case.keyword}」漏 {len(case.like_only)} 条")

    gains = sorted(result.cases, key=lambda case: len(case.fts_only), reverse=True)
    top_gains = [case for case in gains if case.fts_only][:10]
    if top_gains:
        lines.append("")
        lines.append("分词增益最多的查询")
        for case in top_gains:
            lines.append(f"  - 「{case.keyword}」多命中 {len(case.fts_only)} 条")

    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """脚本入口。"""
    logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
    args = parse_args(argv)
    register_all()

    with SessionLocal() as db:
        keywords = build_queries(db, args.count)
        if not keywords:
            logger.error("库中没有可用于生成查询的文档，先执行迁移或新建文档")
            return 2
        result = evaluate(db, keywords, args.page_size)

    print(format_report(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
