"""存量数据迁移编排。

按「用户 → 文档库 → 文档 → 历史版本 → 附件 → 配置 → 日志」的顺序迁移，
顺序不可调换：文档依赖文档库，历史依赖文档，附件依赖两者。

关键设计：

1. **幂等**：以「唯一键」判断是否已存在，存在则跳过并计入报告。
   反复执行迁移脚本不会产生重复数据，也不会覆盖已有内容。
2. **版本号重编号**：存量的 ``version`` 是 Unix 时间戳，per_doc 的 ``version``
   是不递增版本号（乐观锁依据）。历史版本按 ``history_id`` 升序重编号为
   1, 2, 3…，文档的版本号取其历史条数 + 1。
3. **补根节点**：per_doc 的每个文档库都有一个 ``identify = root`` 的挂载点，
   存量没有。迁移时为每个库补一个根节点，原 ``parent_id = 0`` 的文档改挂其下，
   保持「根 → 顶层文档」的两层结构，与 per_doc 新建的库一致。
4. **渲染重建**：存量 ``content`` 是 blackfriday 的 HTML，per_doc 用 markdown-it。
   迁移时用 per_doc 自己的渲染器重新渲染，保证样式与新建文档一致。
5. **失败隔离**：单行失败只记录到报告，不中断整批迁移。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.identity import is_valid_account, is_valid_email
from app.models.attachment import Attachment
from app.models.document import Document
from app.models.history import DocumentHistory
from app.models.log import Log
from app.models.member import Member
from app.models.option import Option
from app.models.space import Space
from app.plugins import registry
from app.services import render_service
from app.utils.identifier import is_valid_document_identify, is_valid_space_identify
from scripts.migration import mapping
from scripts.migration.attachments import copy_attachment_file, normalize_legacy_path
from scripts.migration.html_text import release_to_markdown
from scripts.migration.report import MigrationReport
from scripts.migration.source import LegacySource

logger = logging.getLogger(__name__)

# 源表名
TABLE_MEMBERS = "members"
TABLE_ITEMSETS = "itemsets"
TABLE_BOOKS = "books"
TABLE_DOCUMENTS = "documents"
TABLE_HISTORY = "document_history"
TABLE_ATTACHMENT = "attachment"
TABLE_OPTIONS = "options"
TABLE_LOGS = "logs"

# 报告中的表名（用目标表名，便于与 per_doc 的表对照）
REPORT_MEMBERS = "md_members"
REPORT_SPACES = "md_spaces"
REPORT_DOCUMENTS = "md_documents"
REPORT_HISTORY = "md_document_history"
REPORT_ATTACHMENTS = "md_attachments"
REPORT_OPTIONS = "md_options"
REPORT_LOGS = "md_logs"


@dataclass
class MigrationOptions:
    """迁移行为开关。"""

    # 存量系统的工作目录（附件物理文件所在处）
    legacy_root: Path | None = None
    # 是否重建全文索引
    rebuild_index: bool = True
    # 是否复制附件物理文件（False 时只迁移记录，物理文件留待人工处理）
    copy_files: bool = True
    # 源库表前缀
    source_prefix: str = "md_"
    # 覆盖已存在的记录（默认关闭，避免误覆盖用户在 per_doc 新建的内容）
    overwrite: bool = False


@dataclass
class MigrationContext:
    """迁移过程中的映射表（源 id → 目标 id）。"""

    space_ids: dict[int, int] = field(default_factory=dict)
    document_ids: dict[int, int] = field(default_factory=dict)
    member_accounts: dict[int, str] = field(default_factory=dict)
    group_names: dict[int, str] = field(default_factory=dict)


class LegacyMigrator:
    """存量数据迁移器。"""

    def __init__(
        self,
        db: Session,
        source: LegacySource,
        options: MigrationOptions | None = None,
    ) -> None:
        """初始化迁移器。

        Args:
            db: 目标库会话。
            source: 源库读取器。
            options: 迁移行为开关。
        """
        self._db = db
        self._source = source
        self._options = options or MigrationOptions()
        self._report = MigrationReport()
        self._context = MigrationContext()

    # ---------- 对外入口 ----------

    @property
    def report(self) -> MigrationReport:
        """本次迁移的报告。"""
        return self._report

    def run(self) -> MigrationReport:
        """执行完整迁移。

        Returns:
            迁移报告。
        """
        self._migrate_members()
        self._migrate_spaces()
        self._migrate_documents()
        self._migrate_histories()
        self._migrate_attachments()
        self._migrate_options()
        self._migrate_logs()
        if self._options.rebuild_index:
            self._rebuild_index()
        self._db.commit()
        return self._report

    # ---------- 各表迁移 ----------

    def _migrate_members(self) -> None:
        """迁移用户。"""
        table_report = self._report.table(REPORT_MEMBERS)
        rows = self._fetch(TABLE_MEMBERS)
        if rows is None:
            return

        admin_accounts: list[str] = []
        for row in rows:
            account = (row.get("account") or "").strip()
            if not account:
                table_report.mark_failed(f"用户 {row.get('member_id')} 账号为空")
                continue
            if not is_valid_account(account):
                table_report.mark_failed(f"账号不符合格式规则：{account}")
                continue

            email = (row.get("email") or "").strip() or None
            if email and not is_valid_email(email):
                table_report.mark_failed(f"邮箱格式非法（{email}），账号：{account}")
                continue

            existing = self._db.scalar(select(Member).where(Member.account == account))
            if existing is not None:
                if not self._options.overwrite:
                    table_report.mark_skipped(f"账号已存在：{account}")
                    self._context.member_accounts[int(row.get("member_id") or 0)] = account
                    continue
                existing.real_name = row.get("real_name") or ""
                existing.password = row.get("password") or ""
                existing.email = email
                existing.phone = row.get("phone") or None
                existing.avatar = row.get("avatar") or None
                existing.status = int(row.get("status") or 0)
                table_report.mark_imported(f"覆盖账号：{account}")
            else:
                data = mapping.map_member(row)
                member = Member(**data)
                self._db.add(member)
                self._db.flush()
                table_report.mark_imported(f"账号：{account}")

            member_id = int(row.get("member_id") or 0)
            self._context.member_accounts[member_id] = account
            if mapping.is_admin_member(row):
                admin_accounts.append(account)

        if admin_accounts:
            self._merge_admin_accounts(admin_accounts)
        self._db.commit()

    def _migrate_spaces(self) -> None:
        """迁移文档库（含分组名解析与根节点补建）。"""
        table_report = self._report.table(REPORT_SPACES)
        self._load_group_names()

        rows = self._fetch(TABLE_BOOKS)
        if rows is None:
            return

        for row in rows:
            book_id = int(row.get("book_id") or 0)
            if not mapping.is_book_alive(row):
                table_report.mark_skipped(f"文档库已删除：{row.get('book_name')}")
                continue

            identify = (row.get("identify") or "").strip()
            if not is_valid_space_identify(identify):
                table_report.mark_failed(
                    f"文档库标识不合法：{identify!r}（库名：{row.get('book_name')}）"
                )
                continue

            existing = self._db.scalar(select(Space).where(Space.identify == identify))
            if existing is not None:
                if not self._options.overwrite:
                    table_report.mark_skipped(f"文档库已存在：{identify}")
                    self._context.space_ids[book_id] = existing.space_id
                    continue
                existing.space_name = row.get("book_name") or ""
                existing.description = row.get("description") or ""
                existing.group_name = self._group_name(row)
                existing.member_id = int(row.get("member_id") or 0)
                space = existing
                table_report.mark_imported(f"覆盖文档库：{identify}")
            else:
                data = mapping.map_space(
                    row,
                    group_name=self._group_name(row),
                    cover=self._rewrite_cover(row.get("cover")),
                )
                space = Space(**data)
                self._db.add(space)
                self._db.flush()
                table_report.mark_imported(f"文档库：{identify}")

            self._context.space_ids[book_id] = space.space_id
            self._ensure_root_document(space, int(row.get("member_id") or 0))

        self._db.commit()

    def _migrate_documents(self) -> None:
        """迁移文档。"""
        table_report = self._report.table(REPORT_DOCUMENTS)
        rows = self._fetch(TABLE_DOCUMENTS, order_by="document_id")
        if rows is None:
            return

        for row in rows:
            document_id = int(row.get("document_id") or 0)
            book_id = int(row.get("book_id") or 0)
            space_id = self._context.space_ids.get(book_id)
            if space_id is None:
                table_report.mark_skipped(f"所属文档库未迁移：{book_id}")
                continue

            identify = (row.get("identify") or "").strip()
            if not is_valid_document_identify(identify):
                table_report.mark_failed(f"文档标识不合法：{identify!r}")
                continue

            existing = self._db.scalar(
                select(Document).where(
                    Document.space_id == space_id,
                    Document.identify == identify,
                )
            )
            if existing is not None:
                if not self._options.overwrite:
                    table_report.mark_skipped(f"文档已存在：{identify}")
                    self._context.document_ids[document_id] = existing.document_id
                    continue
                document = existing
                table_report.mark_imported(f"覆盖文档：{identify}")
            else:
                document = Document(
                    document_name=row.get("document_name") or "",
                    identify=identify,
                    space_id=space_id,
                    parent_id=0,
                    order_sort=int(row.get("order_sort") or 0),
                    markdown="",
                    content="",
                    markdown_theme=row.get("markdown_theme") or "theme__light",
                    view_count=int(row.get("view_count") or 0),
                    member_id=int(row.get("member_id") or 0),
                    modify_at=int(row.get("modify_at") or 0),
                    is_open=int(row.get("is_open") or 0),
                    version=1,
                )
                self._db.add(document)
                self._db.flush()
                table_report.mark_imported(f"文档：{identify}")

            markdown, content = self._resolve_document_content(row)
            document.markdown = markdown
            document.content = content
            self._context.document_ids[document_id] = document.document_id

        self._db.commit()
        self._relink_documents()

    def _migrate_histories(self) -> None:
        """迁移历史版本，并按时间顺序重编号版本号。"""
        table_report = self._report.table(REPORT_HISTORY)
        rows = self._fetch(TABLE_HISTORY, order_by="history_id")
        if rows is None:
            return

        # 按文档分组，组内按 history_id 升序 —— 即存量的时间顺序
        grouped: dict[int, list[dict[str, Any]]] = {}
        for row in rows:
            source_document_id = int(row.get("document_id") or 0)
            grouped.setdefault(source_document_id, []).append(row)

        for source_document_id, items in grouped.items():
            document_id = self._context.document_ids.get(source_document_id)
            if document_id is None:
                table_report.mark_skipped(f"所属文档未迁移：{source_document_id}")
                continue

            # 幂等：目标库中该文档已有的历史条数即为「已迁移条数」，
            # 本次只补齐存量中多出来的部分，避免重复导入
            existing_count = int(
                self._db.scalar(
                    select(func.count())
                    .select_from(DocumentHistory)
                    .where(DocumentHistory.document_id == document_id)
                )
                or 0
            )
            if existing_count >= len(items) and not self._options.overwrite:
                table_report.mark_skipped(
                    f"文档 {source_document_id} 的历史版本已存在（{existing_count} 条）"
                )
                continue

            for index, row in enumerate(items, start=1):
                if index <= existing_count and not self._options.overwrite:
                    table_report.mark_skipped(
                        f"文档 {source_document_id} 的历史版本 #{index} 已存在"
                    )
                    continue
                data = mapping.map_history(row, document_id, index)
                history = DocumentHistory(**data)
                self._db.add(history)
                table_report.mark_imported(f"文档 {source_document_id} 的历史版本 #{index}")

            # 文档自身的版本号对齐到「历史条数 + 1」，
            # 保证下次编辑时版本号继续递增而不会与历史冲突
            document = self._db.get(Document, document_id)
            if document is not None:
                document.version = len(items) + 1

        self._db.commit()

    def _migrate_attachments(self) -> None:
        """迁移附件记录与物理文件。"""
        table_report = self._report.table(REPORT_ATTACHMENTS)
        rows = self._fetch(TABLE_ATTACHMENT)
        if rows is None:
            return

        for row in rows:
            book_id = int(row.get("book_id") or 0)
            space_id = self._context.space_ids.get(book_id)
            if space_id is None:
                table_report.mark_skipped(f"所属文档库未迁移：{book_id}")
                continue

            source_document_id = int(row.get("document_id") or 0)
            document_id = self._context.document_ids.get(source_document_id)
            if source_document_id and document_id is None:
                table_report.mark_skipped(f"所属文档未迁移：{source_document_id}")
                continue

            file_path = normalize_legacy_path(row.get("file_path") or "")
            namespace = self._space_identify(space_id)
            file_size = float(row.get("file_size") or 0)

            existing = self._db.scalar(
                select(Attachment).where(
                    Attachment.space_id == space_id,
                    Attachment.file_name == (row.get("file_name") or ""),
                )
            )
            if existing is not None and not self._options.overwrite:
                # 先判存在再复制物理文件：否则每次重跑都会白白复制一遍文件
                table_report.mark_skipped(f"附件已存在：{row.get('file_name')}")
                continue

            if self._options.copy_files and self._options.legacy_root is not None:
                result = copy_attachment_file(
                    self._options.legacy_root,
                    row.get("file_path") or "",
                    namespace,
                )
                if not result.succeeded:
                    table_report.mark_failed(
                        f"附件物理文件迁移失败：{row.get('file_name')}（{result.error}）"
                    )
                    continue
                file_path = result.relative_path or file_path
                file_size = float(result.size)

            data = mapping.map_attachment(row, space_id, document_id)
            data["file_path"] = file_path
            data["file_size"] = file_size
            if existing is not None:
                existing.file_path = data["file_path"]
                existing.file_size = data["file_size"]
                existing.document_id = document_id
                existing.http_path = f"/api/attachments/{existing.attachment_id}/download"
                table_report.mark_imported(f"覆盖附件：{row.get('file_name')}")
                continue

            attachment = Attachment(**data)
            self._db.add(attachment)
            self._db.flush()
            # 下载入口走带权限校验的接口，静态路径会绕过可见性判定
            attachment.http_path = f"/api/attachments/{attachment.attachment_id}/download"
            table_report.mark_imported(f"附件：{row.get('file_name')}")

        self._db.commit()

    def _migrate_options(self) -> None:
        """迁移系统配置（过滤无对应项的键）。"""
        table_report = self._report.table(REPORT_OPTIONS)
        rows = self._fetch(TABLE_OPTIONS)
        if rows is None:
            return

        for row in rows:
            mapped = mapping.map_option(row)
            if mapped is None:
                table_report.mark_skipped(f"无对应配置项，已丢弃：{row.get('option_name')}")
                continue
            key, value = mapped
            existing = self._db.scalar(select(Option).where(Option.option_key == key))
            if existing is not None:
                if not self._options.overwrite:
                    table_report.mark_skipped(f"配置项已存在：{key}")
                    continue
                existing.option_value = value
                table_report.mark_imported(f"覆盖配置项：{key}")
                continue
            self._db.add(Option(option_key=key, option_value=value))
            table_report.mark_imported(f"配置项：{key}")

        self._db.commit()

    def _migrate_logs(self) -> None:
        """迁移操作日志。

        幂等口径：以「存量日志条数」为界，只导入目标库中还没有的那部分。
        日志是审计流水，不做逐条内容比对 —— 目标库的日志 id 与存量 id 无对应关系，
        只能按条数对齐。
        """
        table_report = self._report.table(REPORT_LOGS)
        rows = self._fetch(TABLE_LOGS, order_by="log_id")
        if rows is None:
            return

        existing_count = int(self._db.scalar(select(func.count()).select_from(Log)) or 0)
        if existing_count >= len(rows) and not self._options.overwrite:
            table_report.mark_skipped(f"日志已存在（{existing_count} 条）")
            return

        for index, row in enumerate(rows):
            if index < existing_count and not self._options.overwrite:
                table_report.mark_skipped(f"日志 #{row.get('log_id')} 已存在")
                continue
            source_member_id = int(row.get("member_id") or 0)
            username = self._context.member_accounts.get(source_member_id)
            data = mapping.map_log(row, username)
            log = Log(**data)
            self._db.add(log)
            table_report.mark_imported(f"日志 #{row.get('log_id')}")

        self._db.commit()

    # ---------- 辅助 ----------

    def _fetch(
        self,
        table: str,
        order_by: str | None = None,
    ) -> list[dict[str, Any]] | None:
        """读取源表；表不存在时记入报告并返回 ``None``。"""
        try:
            return self._source.fetch_all(table, order_by=order_by)
        except ValueError as exc:
            self._report.table(f"md_{table}").mark_skipped(str(exc))
            self._report.warn(f"源表 {table} 不可读：{exc}")
            return None

    def _load_group_names(self) -> None:
        """读取 ``md_itemsets``，把 ``item_id`` 映射为分组名。"""
        rows = self._fetch(TABLE_ITEMSETS)
        if rows is None:
            return
        for row in rows:
            item_id = int(row.get("item_id") or 0)
            name = (row.get("item_name") or "").strip()
            self._context.group_names[item_id] = name or f"分组{item_id}"

    def _group_name(self, row: dict[str, Any]) -> str:
        """取文档库所属的分组名。"""
        item_id = int(row.get("item_id") or 0)
        return self._context.group_names.get(item_id, "默认分组")

    def _rewrite_cover(self, cover: str | None) -> str | None:
        """重写封面路径。

        存量封面指向 ``/uploads/{年月}/xxx.png``，属于静态资源；
        per_doc 不静态托管 ``uploads`` 目录（附件下载走带鉴权的接口），
        因此保留原值由前端自行决定是否展示，不做文件搬运。
        """
        if not cover:
            return None
        return cover

    def _ensure_root_document(self, space: Space, member_id: int) -> None:
        """为文档库补建根节点（挂载点）。

        per_doc 的文档树是「根节点 → 顶层文档」两层结构，
        存量只有一层（``parent_id = 0`` 即顶层）。缺少根节点会让
        新建文档无处安放，因此迁移时补一个。
        """
        root = self._db.scalar(
            select(Document).where(
                Document.space_id == space.space_id,
                Document.identify == mapping.ROOT_DOCUMENT_IDENTIFY,
            )
        )
        if root is not None:
            return
        root = Document(
            document_name=mapping.ROOT_DOCUMENT_IDENTIFY,
            identify=mapping.ROOT_DOCUMENT_IDENTIFY,
            space_id=space.space_id,
            parent_id=0,
            order_sort=0,
            markdown="",
            content="",
            member_id=member_id,
            modify_at=member_id,
            is_open=1,
            version=1,
        )
        self._db.add(root)
        self._db.flush()

    def _relink_documents(self) -> None:
        """把文档的 ``parent_id`` 指向迁移后的目标 id。

        两处改写：
        1. 存量 ``parent_id = 0`` 的顶层文档 → 挂到库根节点下
        2. 存量 ``parent_id`` 指向的父文档 → 换成迁移后的新 id
        """
        for row in self._source.fetch_all(TABLE_DOCUMENTS, order_by="document_id"):
            source_document_id = int(row.get("document_id") or 0)
            document_id = self._context.document_ids.get(source_document_id)
            if document_id is None:
                continue
            document = self._db.get(Document, document_id)
            if document is None:
                continue

            source_parent_id = int(row.get("parent_id") or 0)
            if source_parent_id == 0:
                document.parent_id = self._root_document_id(document.space_id)
                continue

            mapped_parent = self._context.document_ids.get(source_parent_id)
            if mapped_parent is None:
                # 父节点不存在或未迁移：降级为顶层节点，避免整棵子树丢失
                document.parent_id = self._root_document_id(document.space_id)
                self._report.table(REPORT_DOCUMENTS).mark_skipped(
                    f"父节点缺失，文档 {source_document_id} 降级为顶层"
                )
                continue
            document.parent_id = mapped_parent

        self._db.commit()

    def _root_document_id(self, space_id: int) -> int:
        """取文档库的根节点 id；不存在时返回 0。"""
        root_id = self._db.scalar(
            select(Document.document_id).where(
                Document.space_id == space_id,
                Document.identify == mapping.ROOT_DOCUMENT_IDENTIFY,
            )
        )
        return int(root_id) if root_id is not None else 0

    def _space_identify(self, space_id: int) -> str:
        """取文档库标识（附件存储的命名空间）。"""
        identify = self._db.scalar(select(Space.identify).where(Space.space_id == space_id))
        return identify or f"space-{space_id}"

    def _resolve_document_content(self, row: dict[str, Any]) -> tuple[str, str]:
        """确定文档迁移后的 Markdown 源码与渲染 HTML。

        优先用存量 ``markdown``（源码）；源码缺失时用 ``release``（渲染后的 HTML）
        降级为纯文本，保证正文不丢。
        """
        markdown = row.get("markdown") or ""
        if markdown.strip():
            content = render_service.render_markdown(markdown)
            return markdown, content

        release = row.get("release") or ""
        fallback = release_to_markdown(release)
        content = render_service.render_markdown(fallback)
        return fallback, content

    def _merge_admin_accounts(self, accounts: list[str]) -> None:
        """把存量管理员账号并入 ``admin_accounts`` 白名单。"""
        option = self._db.scalar(select(Option).where(Option.option_key == "admin_accounts"))
        current = [
            item.strip()
            for item in ((option.option_value or "") if option is not None else "").split(",")
            if item.strip()
        ]
        merged = list(current)
        for account in accounts:
            if account.lower() not in {item.lower() for item in merged}:
                merged.append(account)
        value = ",".join(merged)
        if option is None:
            self._db.add(Option(option_key="admin_accounts", option_value=value))
        else:
            option.option_value = value
        self._report.table(REPORT_OPTIONS).note(
            f"管理员白名单已并入 {len(accounts)} 个存量管理员账号"
        )

    def _rebuild_index(self) -> None:
        """重建全文索引。

        索引是派生数据，迁移完成后重建一次即可；
        失败不影响数据本身（检索会自动降级为 LIKE）。
        """
        try:
            from app.services import search_service

            count = search_service.rebuild_index(self._db)
            self._report.note(f"全文索引重建完成，共 {count} 篇文档")
        except Exception:  # noqa: BLE001 - 索引失败不阻断迁移
            logger.exception("重建全文索引失败")
            self._report.warn(
                "全文索引重建失败，可在迁移后手动执行 python -m scripts.rebuild_search_index"
            )


def now_text() -> str:
    """返回当前时间文本，用于报告落盘。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def storage_backend_ready() -> bool:
    """存储后端是否就绪（附件迁移依赖它）。"""
    return registry.get_default_storage() is not None
