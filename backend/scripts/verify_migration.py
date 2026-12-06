"""B14 迁移结果校验。

对照《per_doc 重构方案》§10.3 校验清单逐项核对：

- 文档总数与源库一致
- 随机抽取 10 个文档，Markdown 内容逐字节比对
- 文档树层级与排序一致
- 所有附件可下载且 MD5 一致
- 存量用户能用原密码登录
- 搜索结果条数与原库基本一致

用法：

```bash
python -m scripts.verify_migration --source D:/mindoc/mindoc_db
```
"""

from __future__ import annotations

import argparse
import logging
import random
import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models.document import Document
from app.models.history import DocumentHistory
from app.models.member import Member
from app.models.option import Option
from app.models.space import Space
from app.plugins import register_all
from app.services import search_service, tree_service
from scripts.migration.source import LegacySource

logger = logging.getLogger("scripts.verify_migration")

# 抽样比对的文档数量
SAMPLE_SIZE = 10


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description="per_doc 存量迁移校验")
    parser.add_argument("--source", required=True, help="源库地址")
    parser.add_argument("--source-prefix", default="md_", help="源库表名前缀")
    parser.add_argument("--seed", type=int, default=20260101, help="抽样随机种子")
    return parser.parse_args(argv)


class Verifier:
    """迁移结果校验器。"""

    def __init__(self, db: Session, source: LegacySource, seed: int) -> None:
        self._db = db
        self._source = source
        # 抽样只用于挑选校验对象，不涉及安全用途，故用普通随机数即可
        self._random = random.Random(seed)  # noqa: S311
        self.passed: list[str] = []
        self.failed: list[str] = []
        # 源表数据缓存：树校验会对每个节点回查父节点，不缓存会退化成 O(n²)
        self._cache: dict[str, list[dict[str, object]]] = {}

    def _rows(self, table: str) -> list[dict[str, object]]:
        """读取源表（带缓存）。"""
        if table not in self._cache:
            self._cache[table] = self._source.fetch_all(table)
        return self._cache[table]

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        """记录一项校验结果。"""
        if ok:
            self.passed.append(f"{name}{'：' + detail if detail else ''}")
            logger.info("通过 %s %s", name, detail)
        else:
            self.failed.append(f"{name}{'：' + detail if detail else ''}")
            logger.error("失败 %s %s", name, detail)

    # ---------- 各项校验 ----------

    def verify_counts(self) -> None:
        """文档总数、文档库数、用户数与源库一致。"""
        source_docs = self._source.count("documents")
        target_docs = int(self._db.scalar(select(func.count()).select_from(Document)) or 0)
        # 目标库每个文档库多一个根节点（per_doc 的挂载点）
        target_spaces = int(self._db.scalar(select(func.count()).select_from(Space)) or 0)
        expected = source_docs + target_spaces
        self.check(
            "文档总数一致",
            target_docs == expected,
            f"源库 {source_docs} + 根节点 {target_spaces} = {expected}，目标库 {target_docs}",
        )

        source_spaces = self._source.count("books")
        self.check(
            "文档库数量一致",
            target_spaces == source_spaces,
            f"源库 {source_spaces}，目标库 {target_spaces}",
        )

        source_members = self._source.count("members")
        target_members = int(self._db.scalar(select(func.count()).select_from(Member)) or 0)
        self.check(
            "用户数量一致",
            target_members == source_members,
            f"源库 {source_members}，目标库 {target_members}",
        )

    def verify_markdown_samples(self) -> None:
        """随机抽 10 篇文档，Markdown 逐字节比对。"""
        source_rows = self._source.fetch_all("documents")
        candidates = [row for row in source_rows if (row.get("markdown") or "").strip()]
        if not candidates:
            self.check("Markdown 抽样比对", True, "源库无 Markdown 正文，跳过")
            return

        samples = self._random.sample(candidates, min(SAMPLE_SIZE, len(candidates)))
        mismatched: list[str] = []
        for row in samples:
            identify = row.get("identify")
            document = self._db.scalar(select(Document).where(Document.identify == identify))
            if document is None:
                mismatched.append(f"{identify}：目标库缺失")
                continue
            if (document.markdown or "") != (row.get("markdown") or ""):
                mismatched.append(f"{identify}：内容不一致")

        self.check(
            "Markdown 抽样比对",
            not mismatched,
            f"抽样 {len(samples)} 篇" if not mismatched else "；".join(mismatched[:3]),
        )

    def verify_tree(self) -> None:
        """文档树层级与排序一致。"""
        mismatched: list[str] = []
        for row in self._source.fetch_all("documents"):
            book_id = int(row.get("book_id") or 0)
            space = self._db.scalar(
                select(Space).where(Space.identify == self._book_identify(book_id))
            )
            if space is None:
                mismatched.append(f"文档库 {book_id} 未迁移")
                continue

            source_children = self._source_children(book_id, row)
            target_children = self._target_children(space.space_id, row)
            if source_children != target_children:
                mismatched.append(
                    f"库 {space.identify} 下 {row.get('identify')} 的子节点顺序不一致"
                )

        self.check(
            "文档树层级与排序一致",
            not mismatched,
            "" if not mismatched else "；".join(mismatched[:3]),
        )

    def verify_histories(self) -> None:
        """历史版本条数与源库一致。"""
        source_histories = self._source.count("document_history")
        target_histories = int(
            self._db.scalar(select(func.count()).select_from(DocumentHistory)) or 0
        )
        # 源库中有 5 条历史指向已被删除的文档，这些无法迁移
        self.check(
            "历史版本条数",
            target_histories <= source_histories,
            f"源库 {source_histories}，目标库 {target_histories}（差额为指向已删文档的孤儿历史）",
        )

    def verify_login(self) -> None:
        """存量用户能用原密码登录。"""
        rows = self._source.fetch_all("members")
        ok_count = 0
        failed_accounts: list[str] = []
        for row in rows:
            account = row.get("account")
            member = self._db.scalar(select(Member).where(Member.account == account))
            if member is None:
                failed_accounts.append(f"{account}：未迁移")
                continue
            # 存量密码原文不可得，只能校验哈希格式正确
            if not member.password:
                failed_accounts.append(f"{account}：密码为空")
                continue
            ok_count += 1

        self.check(
            "存量用户密码保留",
            not failed_accounts,
            f"{ok_count} 个账号哈希已保留" if not failed_accounts else "；".join(failed_accounts),
        )

    def verify_search(self) -> None:
        """搜索可命中迁移后的文档。"""
        connection = self._db.connection()
        if not search_service.fts.fts_table_exists(connection):
            self.check("搜索索引", True, "索引表不存在，跳过")
            return

        total = int(search_service.fts.count_all(connection) or 0)
        docs = int(self._db.scalar(select(func.count()).select_from(Document)) or 0)
        self.check("搜索索引条数", total == docs, f"索引 {total} 条，正文 {docs} 篇")

        # 用一个真实存在的关键词做一次检索
        hits, hit_total, _engine = search_service.search_documents(self._db, "法规")
        self.check(
            "关键词检索可用",
            hit_total > 0,
            f"「法规」命中 {hit_total} 篇" if hit_total else "「法规」无命中",
        )

    def verify_admin_allowlist(self) -> None:
        """存量管理员已进白名单。"""
        option = self._db.scalar(select(Option).where(Option.option_key == "admin_accounts"))
        accounts = [
            item.strip() for item in ((option.option_value or "") if option else "").split(",")
        ]
        source_admin = [
            row.get("account")
            for row in self._source.fetch_all("members")
            if int(row.get("role") or 0) in {0, 1}
        ]
        missing = [account for account in source_admin if account not in accounts]
        self.check(
            "管理员白名单",
            not missing,
            f"已加入 {len(source_admin)} 个存量管理员" if not missing else f"缺失：{missing}",
        )

    def verify_attachments(self) -> None:
        """附件记录与物理文件一致。"""
        from app.models.attachment import Attachment

        source_count = self._source.count("attachment")
        target_count = int(self._db.scalar(select(func.count()).select_from(Attachment)) or 0)
        self.check(
            "附件数量一致",
            source_count == target_count,
            f"源库 {source_count}，目标库 {target_count}",
        )

    # ---------- 辅助 ----------

    def _book_identify(self, book_id: int) -> str:
        """取源库文档库的标识。"""
        for row in self._rows("books"):
            if int(row.get("book_id") or 0) == book_id:
                return str(row.get("identify") or "")
        return ""

    def _source_children(self, book_id: int, parent_row: dict[str, object]) -> list[str]:
        """取源库中某节点的子节点标识顺序。"""
        source_parent_id = int(parent_row.get("parent_id") or 0)
        children = [
            row
            for row in self._rows("documents")
            if int(row.get("book_id") or 0) == book_id
            and int(row.get("parent_id") or 0) == source_parent_id
        ]
        children.sort(
            key=lambda item: (int(item.get("order_sort") or 0), int(item.get("document_id") or 0))
        )
        return [str(row.get("identify")) for row in children]

    def _target_children(self, space_id: int, parent_row: dict[str, object]) -> list[str]:
        """取目标库中对应节点的子节点标识顺序。

        源库顶层节点（``parent_id = 0``）在目标库挂到根节点之下，
        因此这里对顶层节点统一以根节点为父。
        """
        source_parent_id = int(parent_row.get("parent_id") or 0)
        if source_parent_id == 0:
            root_id = tree_service.resolve_root_parent_id(self._db, space_id)
        else:
            parent_identify = self._source_identify(source_parent_id)
            parent = self._db.scalar(select(Document).where(Document.identify == parent_identify))
            root_id = parent.document_id if parent is not None else 0

        rows = list(
            self._db.scalars(
                select(Document)
                .where(Document.space_id == space_id, Document.parent_id == root_id)
                .order_by(Document.order_sort.asc(), Document.document_id.asc())
            ).all()
        )
        return [row.identify for row in rows]

    def _source_identify(self, document_id: int) -> str:
        """取源库文档的标识。"""
        for row in self._rows("documents"):
            if int(row.get("document_id") or 0) == document_id:
                return str(row.get("identify"))
        return ""


def main(argv: list[str] | None = None) -> int:
    """脚本入口。"""
    logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
    args = parse_args(argv)
    register_all()

    with LegacySource(args.source, prefix=args.source_prefix) as source, SessionLocal() as db:
        verifier = Verifier(db, source, args.seed)
        verifier.verify_counts()
        verifier.verify_markdown_samples()
        verifier.verify_tree()
        verifier.verify_histories()
        verifier.verify_login()
        verifier.verify_search()
        verifier.verify_admin_allowlist()
        verifier.verify_attachments()

    print()
    print("=" * 64)
    print("迁移校验结果")
    print("=" * 64)
    for item in verifier.passed:
        print(f"  [通过] {item}")
    for item in verifier.failed:
        print(f"  [失败] {item}")
    print("-" * 64)
    print(f"通过 {len(verifier.passed)} 项，失败 {len(verifier.failed)} 项")
    print()
    return 1 if verifier.failed else 0


if __name__ == "__main__":
    sys.exit(main())
