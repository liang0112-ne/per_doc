"""存量数据迁移自测。

覆盖三层：

1. **纯函数层**：字段映射规则、HTML 降级、路径规范化
2. **迁移编排层**：用「构造出来的存量库」跑完整迁移，校验落库结果
3. **幂等性**：同一份数据迁移两次，第二次应全部跳过且不产生重复
"""

from __future__ import annotations

import sqlite3
from collections.abc import Generator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.legacy_password import build_legacy_password
from app.db.base import Base
from app.models.attachment import Attachment
from app.models.document import Document
from app.models.history import DocumentHistory
from app.models.log import Log
from app.models.member import Member
from app.models.option import Option
from app.models.space import Space
from app.services import tree_service
from scripts.migration import mapping
from scripts.migration.attachments import normalize_legacy_path
from scripts.migration.html_text import html_to_text, release_to_markdown, strip_wiki_footer
from scripts.migration.report import MigrationReport, TableReport
from scripts.migration.runner import LegacyMigrator, MigrationOptions
from scripts.migration.source import LegacySource, normalize_source_url

# ---------------------------------------------------------------- 夹具


@pytest.fixture()
def legacy_db(tmp_path: Path) -> Generator[Path, None, None]:
    """构造一个与存量结构一致的 SQLite 源库。"""
    path = tmp_path / "mindoc_db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE md_members (
            member_id INTEGER PRIMARY KEY, account TEXT, real_name TEXT,
            password TEXT, auth_method TEXT, description TEXT, email TEXT,
            phone TEXT, avatar TEXT, role INTEGER, status INTEGER,
            create_time DATETIME, create_at INTEGER, last_login_time DATETIME
        );
        CREATE TABLE md_itemsets (
            item_id INTEGER PRIMARY KEY, item_name TEXT, item_key TEXT,
            description TEXT, member_id INTEGER, create_time DATETIME,
            modify_time DATETIME, modify_at INTEGER
        );
        CREATE TABLE md_books (
            book_id INTEGER PRIMARY KEY, book_name TEXT, item_id INTEGER,
            identify TEXT, auto_release INTEGER, is_download INTEGER,
            order_index INTEGER, description TEXT, publisher TEXT, label TEXT,
            privately_owned INTEGER, private_token TEXT, book_password TEXT,
            status INTEGER, editor TEXT, doc_count INTEGER, comment_status TEXT,
            comment_count INTEGER, cover TEXT, theme TEXT, create_time DATETIME,
            history_count INTEGER, is_enable_share INTEGER, member_id INTEGER,
            modify_time DATETIME, version INTEGER, is_use_first_document INTEGER,
            auto_save INTEGER
        );
        CREATE TABLE md_documents (
            document_id INTEGER PRIMARY KEY, document_name TEXT, identify TEXT,
            book_id INTEGER, parent_id INTEGER, order_sort INTEGER,
            markdown TEXT, markdown_theme TEXT, release TEXT, content TEXT,
            create_time DATETIME, member_id INTEGER, modify_time DATETIME,
            modify_at INTEGER, version INTEGER, is_open INTEGER, view_count INTEGER
        );
        CREATE TABLE md_document_history (
            history_id INTEGER PRIMARY KEY, action TEXT, action_name TEXT,
            document_id INTEGER, document_name TEXT, parent_id INTEGER,
            markdown TEXT, content TEXT, member_id INTEGER, modify_time DATETIME,
            modify_at INTEGER, version INTEGER, is_open INTEGER
        );
        CREATE TABLE md_attachment (
            attachment_id INTEGER PRIMARY KEY, book_id INTEGER, document_id INTEGER,
            file_name TEXT, file_path TEXT, file_size REAL, http_path TEXT,
            file_ext TEXT, create_time DATETIME, create_at INTEGER
        );
        CREATE TABLE md_options (
            option_id INTEGER PRIMARY KEY, option_title TEXT, option_name TEXT,
            option_value TEXT, remark TEXT
        );
        CREATE TABLE md_logs (
            log_id INTEGER PRIMARY KEY, member_id INTEGER, category TEXT,
            content TEXT, original_data TEXT, present_data TEXT,
            create_time DATETIME, user_agent TEXT, ip_address TEXT
        );
        """
    )

    conn.execute(
        "INSERT INTO md_members VALUES "
        "(1, 'admin', '管理员', ?, 'local', '', 'a@example.com', '', '', 0, 0,"
        " '2026-01-01 10:00:00', 1, '2026-01-02 10:00:00')",
        (build_legacy_password("secret123"),),
    )
    conn.execute(
        "INSERT INTO md_members VALUES "
        "(2, 'reader', '读者', ?, 'local', '', 'b@example.com', '', '', 2, 0,"
        " '2026-01-03 10:00:00', 1, NULL)",
        (build_legacy_password("secret123"),),
    )
    conn.execute(
        "INSERT INTO md_itemsets VALUES (1, '默认项目空间', 'default', '', 1, NULL, NULL, 0)"
    )
    conn.execute("INSERT INTO md_itemsets VALUES (2, '研报', 'research', '', 1, NULL, NULL, 0)")
    conn.execute(
        "INSERT INTO md_books VALUES (10, '研报库', 2, 'research', 0, 0, 1, '描述', '', '',"
        " 0, '', '', 0, 'markdown', 0, 'open', 0, '', 'default', '2026-01-01 10:00:00',"
        " 0, 0, 1, '2026-01-01 10:00:00', 1, 0, 1)"
    )
    conn.execute(
        "INSERT INTO md_books VALUES (11, '私有库', 1, 'private-book', 0, 0, 2, '', '', '',"
        " 1, '', 'pass123', 0, 'markdown', 0, 'open', 0, '', 'default', '2026-01-01 10:00:00',"
        " 5, 0, 1, '2026-01-01 10:00:00', 1, 0, 0)"
    )
    conn.execute(
        "INSERT INTO md_books VALUES (12, '已删除库', 1, 'deleted-book', 0, 0, 3, '', '', '',"
        " 0, '', '', 1, 'markdown', 0, 'open', 0, '', 'default', '2026-01-01 10:00:00',"
        " 0, 0, 1, '2026-01-01 10:00:00', 1, 0, 1)"
    )
    conn.execute(
        "INSERT INTO md_documents VALUES (100, '说明', 'research-intro', 10, 0, 1,"
        " '## 标题\n正文内容', 'theme__light', '', '<p>正文内容</p>',"
        " '2026-01-01 10:00:00', 1, '2026-01-01 10:00:00', 1, 1768141799, 0, 10)"
    )
    conn.execute(
        "INSERT INTO md_documents VALUES (101, '子文档', 'research-child', 10, 100, 1,"
        " '子文档正文', 'theme__light', '', '<p>子文档正文</p>',"
        " '2026-01-01 10:00:00', 1, '2026-01-01 10:00:00', 1, 1768141800, 0, 0)"
    )
    conn.execute(
        "INSERT INTO md_documents VALUES (102, '只有渲染结果', 'research-htmlonly', 10, 100, 2,"
        " '', 'theme__light', '<div class=\"whole-article-wrap\"><p>仅 HTML 内容</p></div>', '',"
        " '2026-01-01 10:00:00', 1, '2026-01-01 10:00:00', 1, 1768141801, 0, 0)"
    )
    conn.execute(
        "INSERT INTO md_document_history VALUES (1, 'modify', '修改文档', 100, '说明', 0,"
        " '旧内容', '<p>旧内容</p>', 1, '2026-01-01 11:00:00', 1, 1768141799, 0)"
    )
    conn.execute(
        "INSERT INTO md_document_history VALUES (2, 'modify', '修改文档', 100, '说明', 0,"
        " '更旧内容', '<p>更旧内容</p>', 1, '2026-01-01 12:00:00', 1, 1768141800, 0)"
    )
    conn.execute(
        "INSERT INTO md_options VALUES (1, '是否启用注册', 'ENABLED_REGISTER', 'false', '')"
    )
    conn.execute("INSERT INTO md_options VALUES (2, '站点名称', 'SITE_NAME', '我的站点', '')")
    conn.execute("INSERT INTO md_options VALUES (3, '域名备案', 'site_beian', '', '')")
    conn.execute(
        "INSERT INTO md_logs VALUES (1, 1, 'operate', '创建了文档', '', '',"
        " '2026-01-01 10:00:00', 'UA', '127.0.0.1')"
    )
    conn.commit()
    conn.close()

    yield path


@pytest.fixture()
def target_db() -> Generator[Session, None, None]:
    """目标库（内存 SQLite，带外键约束）。"""
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = factory()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


@pytest.fixture()
def legacy_root(tmp_path: Path) -> Path:
    """存量工作目录（含 uploads 子目录）。"""
    root = tmp_path / "legacy"
    (root / "uploads" / "research" / "images").mkdir(parents=True, exist_ok=True)
    (root / "uploads" / "research" / "images" / "m_123_r.png").write_bytes(b"\x89PNG-DATA")
    return root


def _run(
    db: Session,
    legacy_db: Path,
    legacy_root: Path | None = None,
    **kwargs: object,
) -> MigrationReport:
    """跑一次迁移。"""
    options = MigrationOptions(
        legacy_root=legacy_root,
        copy_files=legacy_root is not None,
        rebuild_index=False,
        **kwargs,  # type: ignore[arg-type]
    )
    with LegacySource(f"sqlite:///{legacy_db.as_posix()}") as source:
        migrator = LegacyMigrator(db, source, options)
        return migrator.run()


# ---------------------------------------------------------------- 纯函数层


def test_normalize_legacy_path() -> None:
    assert normalize_legacy_path("/uploads/a/images/b.png") == "uploads/a/images/b.png"
    assert normalize_legacy_path("uploads\\a\\b.png") == "uploads/a/b.png"
    assert normalize_legacy_path("") == ""


def test_html_to_text_extracts_content() -> None:
    text = html_to_text("<p>第一段</p><p>第二段</p>")
    assert "第一段" in text
    assert "第二段" in text
    assert "<p>" not in text


def test_html_to_text_skips_script_and_style() -> None:
    text = html_to_text("<style>p{color:red}</style><script>alert(1)</script><p>正文</p>")
    assert "alert" not in text
    assert "color:red" not in text
    assert "正文" in text


def test_strip_wiki_footer() -> None:
    html = '<div class="wiki-bottom">作者：xxx 创建时间：2026</div><p>正文</p>'
    assert "作者" not in strip_wiki_footer(html)
    assert "正文" in strip_wiki_footer(html)


def test_release_to_markdown_strips_wrapper_and_footer() -> None:
    release = (
        '<div class="whole-article-wrap"><p>正文内容</p>'
        '<div class="wiki-bottom">作者：liang 创建时间：2026</div></div>'
    )
    result = release_to_markdown(release)
    assert "正文内容" in result
    assert "作者" not in result
    assert "whole-article-wrap" not in result


def test_release_to_markdown_empty_input() -> None:
    assert release_to_markdown(None) == ""
    assert release_to_markdown("") == ""


def test_map_member_keeps_legacy_password() -> None:
    legacy_hash = build_legacy_password("secret123")
    data = mapping.map_member(
        {
            "account": "admin",
            "real_name": "管理员",
            "password": legacy_hash,
            "email": "a@example.com",
            "status": 0,
        }
    )
    # 密码必须原样保留 —— per_doc 首登时自动升级为 Argon2id
    assert data["password"] == legacy_hash


def test_map_member_normalizes_empty_values() -> None:
    data = mapping.map_member({"account": "u", "password": "p"})
    assert data["email"] is None
    assert data["real_name"] == ""
    assert data["status"] == 0


def test_is_admin_member_matches_legacy_roles() -> None:
    assert mapping.is_admin_member({"role": 0}) is True
    assert mapping.is_admin_member({"role": 1}) is True
    assert mapping.is_admin_member({"role": 2}) is False
    assert mapping.is_admin_member({"role": 3}) is False


def test_map_option_drops_unmapped_keys() -> None:
    assert mapping.map_option({"option_name": "ENABLED_REGISTER", "option_value": "true"}) == (
        "allow_register",
        "true",
    )
    assert mapping.map_option({"option_name": "SITE_NAME", "option_value": "站点"}) == (
        "site_name",
        "站点",
    )
    # 无对应配置项的键必须丢弃
    assert mapping.map_option({"option_name": "site_beian", "option_value": ""}) is None
    assert mapping.map_option({"option_name": "language", "option_value": "zh-cn"}) is None
    assert mapping.map_option({"option_name": "ENABLE_ANONYMOUS", "option_value": "true"}) is None


def test_map_log_maps_category_to_action() -> None:
    data = mapping.map_log({"member_id": 1, "category": "operate", "content": "创建文档"}, "admin")
    assert data["action"].startswith("操作日志")
    assert "创建文档" in data["action"]
    assert data["detail"] == "创建文档"
    assert data["username"] == "admin"
    assert data["ip"] is None


def test_is_book_alive_skips_deleted() -> None:
    assert mapping.is_book_alive({"status": 0}) is True
    assert mapping.is_book_alive({"status": 1}) is False


def test_normalize_source_url_accepts_paths(tmp_path: Path) -> None:
    db_file = tmp_path / "mindoc_db"
    db_file.write_bytes(b"")
    url = normalize_source_url(str(db_file))
    assert url.startswith("sqlite:///")
    assert normalize_source_url("sqlite:///D:/x.db") == "sqlite:///D:/x.db"
    assert normalize_source_url("mysql+pymysql://u:p@h/db") == "mysql+pymysql://u:p@h/db"


def test_normalize_source_url_rejects_empty_and_missing() -> None:
    with pytest.raises(ValueError):
        normalize_source_url("")
    with pytest.raises(ValueError):
        normalize_source_url("D:/not/exist/mindoc_db")


def test_report_counts_and_truncation() -> None:
    report = MigrationReport()
    table = report.table("md_documents")
    table.mark_imported("a")
    table.mark_skipped("b")
    table.mark_failed("c")
    assert table.imported == 1
    assert table.skipped == 1
    assert table.failed == 1
    assert report.total_imported == 1
    assert report.total_skipped == 1
    assert report.total_failed == 1
    assert "md_documents" in report.format_text()


def test_report_truncates_details() -> None:
    table = TableReport(table="t")
    for index in range(60):
        table.mark_failed(f"失败{index}")
    assert len(table.details) == 50
    assert table.truncated_details == 10


# ---------------------------------------------------------------- 迁移编排层


def test_migrate_members(target_db: Session, legacy_db: Path, legacy_root: Path) -> None:
    report = _run(target_db, legacy_db, legacy_root)

    members = list(target_db.scalars(select(Member)).all())
    assert len(members) == 2
    accounts = {member.account for member in members}
    assert accounts == {"admin", "reader"}
    assert report.table("md_members").imported == 2


def test_migrate_members_keeps_legacy_hash_verifiable(
    target_db: Session, legacy_db: Path, legacy_root: Path
) -> None:
    from app.core.security import verify_password

    _run(target_db, legacy_db, legacy_root)
    member = target_db.scalar(select(Member).where(Member.account == "admin"))
    assert member is not None
    # 存量密码必须仍能校验通过（首登升级 Argon2id 由 auth_service 负责）
    assert verify_password(member.password, "secret123") is True


def test_migrate_members_adds_admins_to_allowlist(
    target_db: Session, legacy_db: Path, legacy_root: Path
) -> None:
    _run(target_db, legacy_db, legacy_root)
    option = target_db.scalar(select(Option).where(Option.option_key == "admin_accounts"))
    assert option is not None
    # 存量角色 0（超管）应进入白名单，角色 2（普通用户）不应
    assert "admin" in option.option_value
    assert "reader" not in option.option_value


def test_migrate_spaces_maps_fields(target_db: Session, legacy_db: Path, legacy_root: Path) -> None:
    _run(target_db, legacy_db, legacy_root)

    space = target_db.scalar(select(Space).where(Space.identify == "research"))
    assert space is not None
    assert space.space_name == "研报库"
    # item_id 降级为分组名
    assert space.group_name == "研报"
    assert space.is_private == 0
    assert space.member_id == 1
    assert space.history_count == 0


def test_migrate_spaces_hashes_access_password(
    target_db: Session, legacy_db: Path, legacy_root: Path
) -> None:
    from app.core.security import verify_password

    _run(target_db, legacy_db, legacy_root)
    space = target_db.scalar(select(Space).where(Space.identify == "private-book"))
    assert space is not None
    assert space.is_private == 1
    # 存量存明文，per_doc 存哈希
    assert space.password is not None
    assert space.password != "pass123"  # noqa: S105 - 断言存量明文未被直接搬运
    assert verify_password(space.password, "pass123") is True  # noqa: S105


def test_migrate_spaces_skips_deleted_books(
    target_db: Session, legacy_db: Path, legacy_root: Path
) -> None:
    report = _run(target_db, legacy_db, legacy_root)
    assert target_db.scalar(select(Space).where(Space.identify == "deleted-book")) is None
    assert report.table("md_spaces").skipped >= 1


def test_migrate_creates_root_document(
    target_db: Session, legacy_db: Path, legacy_root: Path
) -> None:
    _run(target_db, legacy_db, legacy_root)
    space = target_db.scalar(select(Space).where(Space.identify == "research"))
    assert space is not None
    root = target_db.scalar(
        select(Document).where(
            Document.space_id == space.space_id,
            Document.identify == "root",
        )
    )
    assert root is not None
    assert root.parent_id == 0


def test_migrate_documents_relinks_parent(
    target_db: Session, legacy_db: Path, legacy_root: Path
) -> None:
    _run(target_db, legacy_db, legacy_root)
    space = target_db.scalar(select(Space).where(Space.identify == "research"))
    assert space is not None

    intro = target_db.scalar(select(Document).where(Document.identify == "research-intro"))
    child = target_db.scalar(select(Document).where(Document.identify == "research-child"))
    root = target_db.scalar(
        select(Document).where(
            Document.space_id == space.space_id,
            Document.identify == "root",
        )
    )
    assert intro is not None
    assert child is not None
    assert root is not None
    # 存量顶层文档应挂到库根节点之下
    assert intro.parent_id == root.document_id
    # 存量子文档的父 id 要换成迁移后的新 id
    assert child.parent_id == intro.document_id


def test_migrate_documents_renders_content(
    target_db: Session, legacy_db: Path, legacy_root: Path
) -> None:
    _run(target_db, legacy_db, legacy_root)
    document = target_db.scalar(select(Document).where(Document.identify == "research-intro"))
    assert document is not None
    assert document.markdown == "## 标题\n正文内容"
    # content 由 per_doc 自己的渲染器重新生成，而不是沿用存量 blackfriday 的 HTML
    assert "<h2" in (document.content or "")
    assert "正文内容" in (document.content or "")


def test_migrate_documents_falls_back_to_release(
    target_db: Session, legacy_db: Path, legacy_root: Path
) -> None:
    _run(target_db, legacy_db, legacy_root)
    document = target_db.scalar(select(Document).where(Document.identify == "research-htmlonly"))
    assert document is not None
    # 源码缺失时用 release 降级为纯文本，正文不丢
    assert "仅 HTML 内容" in (document.markdown or "")
    assert "仅 HTML 内容" in (document.content or "")


def test_migrate_histories_renumbers_version(
    target_db: Session, legacy_db: Path, legacy_root: Path
) -> None:
    _run(target_db, legacy_db, legacy_root)
    histories = list(
        target_db.scalars(select(DocumentHistory).order_by(DocumentHistory.history_id.asc())).all()
    )
    assert len(histories) == 2
    # 存量版本号是 Unix 时间戳，迁移后应重编号为 1, 2
    assert [item.version for item in histories] == [1, 2]


def test_migrate_histories_links_document(
    target_db: Session, legacy_db: Path, legacy_root: Path
) -> None:
    _run(target_db, legacy_db, legacy_root)
    document = target_db.scalar(select(Document).where(Document.identify == "research-intro"))
    assert document is not None
    histories = list(
        target_db.scalars(
            select(DocumentHistory).where(DocumentHistory.document_id == document.document_id)
        ).all()
    )
    assert len(histories) == 2


def test_document_version_follows_history_count(
    target_db: Session, legacy_db: Path, legacy_root: Path
) -> None:
    _run(target_db, legacy_db, legacy_root)
    document = target_db.scalar(select(Document).where(Document.identify == "research-intro"))
    assert document is not None
    # 文档版本号应大于其历史条数，保证后续编辑继续递增
    assert document.version >= 3


def test_migrate_options_filters_unknown_keys(
    target_db: Session, legacy_db: Path, legacy_root: Path
) -> None:
    report = _run(target_db, legacy_db, legacy_root)
    keys = {option.option_key for option in target_db.scalars(select(Option)).all()}
    assert "allow_register" in keys
    assert "site_name" in keys
    # 无对应配置项的存量键必须丢弃
    assert "site_beian" not in keys
    assert report.table("md_options").skipped >= 1


def test_migrate_logs(target_db: Session, legacy_db: Path, legacy_root: Path) -> None:
    _run(target_db, legacy_db, legacy_root)
    logs = list(target_db.scalars(select(Log)).all())
    assert len(logs) == 1
    assert logs[0].user_id == 1
    assert logs[0].username == "admin"
    assert logs[0].ip == "127.0.0.1"


def test_migrate_attachments(target_db: Session, legacy_db: Path, legacy_root: Path) -> None:
    # 往源库补一条附件记录
    conn = sqlite3.connect(legacy_db)
    conn.execute(
        "INSERT INTO md_attachment VALUES (1, 10, 100, '图片.png',"
        " '/uploads/research/images/m_123_r.png', 8, '/uploads/research/images/m_123_r.png',"
        " '.png', '2026-01-01 10:00:00', 1)"
    )
    conn.commit()
    conn.close()

    _run(target_db, legacy_db, legacy_root)

    attachment = target_db.scalar(select(Attachment))
    assert attachment is not None
    assert attachment.file_name == "图片.png"
    # 物理文件已复制到新目录（随机文件名）
    assert attachment.file_path.startswith("research/")
    assert attachment.file_path != "uploads/research/images/m_123_r.png"
    # 下载入口走带鉴权的接口
    assert attachment.http_path == f"/api/attachments/{attachment.attachment_id}/download"

    backend_path = target_db.get(Attachment, attachment.attachment_id)
    assert backend_path is not None
    from app.plugins import registry

    backend = registry.get_default_storage()
    assert backend is not None
    assert backend.exists(attachment.file_path) is True
    assert backend.read(attachment.file_path) == b"\x89PNG-DATA"


def test_migration_is_idempotent(target_db: Session, legacy_db: Path, legacy_root: Path) -> None:
    first = _run(target_db, legacy_db, legacy_root)
    assert first.total_failed == 0

    counts = {
        "members": target_db.scalar(select(func.count()).select_from(Member)),
        "spaces": target_db.scalar(select(func.count()).select_from(Space)),
        "documents": target_db.scalar(select(func.count()).select_from(Document)),
        "history": target_db.scalar(select(func.count()).select_from(DocumentHistory)),
        "options": target_db.scalar(select(func.count()).select_from(Option)),
        "logs": target_db.scalar(select(func.count()).select_from(Log)),
    }

    second = _run(target_db, legacy_db, legacy_root)
    assert second.total_failed == 0
    # 第二次迁移全部跳过，且数据量不变
    assert second.table("md_members").imported == 0
    assert second.table("md_members").skipped >= 1
    assert second.table("md_spaces").imported == 0
    assert second.table("md_documents").imported == 0
    assert second.table("md_document_history").imported == 0
    assert second.table("md_logs").imported == 0

    assert target_db.scalar(select(func.count()).select_from(Member)) == counts["members"]
    assert target_db.scalar(select(func.count()).select_from(Space)) == counts["spaces"]
    assert target_db.scalar(select(func.count()).select_from(Document)) == counts["documents"]
    assert target_db.scalar(select(func.count()).select_from(DocumentHistory)) == counts["history"]
    assert target_db.scalar(select(func.count()).select_from(Log)) == counts["logs"]


def test_migrated_tree_is_readable(target_db: Session, legacy_db: Path, legacy_root: Path) -> None:
    """迁移后的文档树应能被 per_doc 的树服务正常读取。"""
    _run(target_db, legacy_db, legacy_root)
    space = target_db.scalar(select(Space).where(Space.identify == "research"))
    assert space is not None

    nodes = tree_service.build_tree(target_db, space.space_id)
    assert len(nodes) == 1
    assert nodes[0].identify == "root"
    # 根节点下挂两个文档（说明 + 空白？不对，存量只有 intro 与 htmlonly）
    assert len(nodes[0].children) == 1
    assert nodes[0].children[0].identify == "research-intro"
    assert len(nodes[0].children[0].children) == 2


def test_migration_rebuilds_index(target_db: Session, legacy_db: Path, legacy_root: Path) -> None:
    """索引重建失败不应让迁移失败。"""
    options = MigrationOptions(
        legacy_root=legacy_root,
        copy_files=legacy_root is not None,
        rebuild_index=True,
    )
    with LegacySource(f"sqlite:///{legacy_db.as_posix()}") as source:
        migrator = LegacyMigrator(target_db, source, options)
        report = migrator.run()
    assert report.total_failed == 0
