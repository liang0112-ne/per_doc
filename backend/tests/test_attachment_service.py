"""B11 附件业务逻辑测试。

覆盖：上传校验、落库、列表、删除、文档删除时的物理文件清理。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, StorageError, ValidationError
from app.models.attachment import Attachment
from app.models.member import Member
from app.models.space import Space
from app.plugins import registry
from app.services import attachment_service


@pytest.fixture()
def upload_root() -> Path:
    """附件存储根目录（与配置 ``upload_dir`` 一致）。"""
    from app.core.config import settings

    return settings.upload_path


@pytest.fixture()
def operator(session: Session) -> Member:
    """上传人。"""
    user = Member(account="uploader", real_name="上传人", password="x", status=0)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@pytest.fixture()
def space(session: Session, operator: Member) -> Space:
    """测试文档库。"""
    item = Space(
        space_name="附件库",
        identify="attach-space",
        group_name="默认分组",
        member_id=operator.member_id,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


class TestCreateAttachment:
    """上传行为。"""

    def test_create_persists_record(self, session: Session, space: Space, operator: Member) -> None:
        attachment = attachment_service.create_attachment(
            session, space, "说明.md", b"hello", operator
        )
        assert attachment.attachment_id > 0
        assert attachment.file_name == "说明.md"
        assert attachment.file_size == 5.0
        assert attachment.file_ext == ".md"
        assert attachment.create_at == operator.member_id
        assert attachment.document_id is None

    def test_create_writes_file(
        self, session: Session, space: Space, operator: Member, upload_root: Path
    ) -> None:
        attachment = attachment_service.create_attachment(
            session, space, "说明.md", b"hello", operator
        )
        stored = upload_root / attachment.file_path
        assert stored.is_file()
        assert stored.read_bytes() == b"hello"

    def test_create_sets_download_path(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        attachment = attachment_service.create_attachment(
            session, space, "说明.md", b"hello", operator
        )
        assert attachment.http_path == f"/api/attachments/{attachment.attachment_id}/download"

    def test_create_strips_client_path(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        attachment = attachment_service.create_attachment(
            session, space, "../../etc/passwd.md", b"x", operator
        )
        assert attachment.file_name == "passwd.md"

    def test_create_rejects_empty_name(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        with pytest.raises(ValidationError):
            attachment_service.create_attachment(session, space, "", b"x", operator)

    def test_create_rejects_disallowed_extension(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        with pytest.raises(ValidationError):
            attachment_service.create_attachment(session, space, "evil.exe", b"x", operator)

    def test_create_rejects_missing_extension(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        with pytest.raises(ValidationError):
            attachment_service.create_attachment(session, space, "README", b"x", operator)

    def test_create_rejects_oversized_file(
        self, session: Session, space: Space, operator: Member, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PER_DOC_MAX_UPLOAD_SIZE", "10")
        from app.core.config import get_settings

        get_settings.cache_clear()
        try:
            with pytest.raises(ValidationError):
                attachment_service.create_attachment(session, space, "big.md", b"x" * 100, operator)
        finally:
            get_settings.cache_clear()

    def test_create_rejects_unknown_document(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        with pytest.raises(NotFoundError):
            attachment_service.create_attachment(
                session, space, "a.md", b"x", operator, document_id=999999
            )

    def test_create_without_storage_backend(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        registry.clear_all()
        try:
            with pytest.raises(StorageError):
                attachment_service.create_attachment(session, space, "a.md", b"x", operator)
        finally:
            from app.plugins import register_all

            register_all()


class TestQuery:
    """查询行为。"""

    def test_require_attachment_missing(self, session: Session) -> None:
        with pytest.raises(NotFoundError):
            attachment_service.require_attachment(session, 999999)

    def test_list_filters_by_document(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        first = attachment_service.create_attachment(
            session, space, "a.md", b"1", operator, document_id=None
        )
        attachment_service.create_attachment(session, space, "b.md", b"2", operator)
        items = attachment_service.list_attachments(session, space.space_id, None)
        assert len(items) == 2
        # 倒序：后创建的在前
        assert items[0].attachment_id > items[1].attachment_id
        assert first.attachment_id == items[1].attachment_id

    def test_count_attachments(self, session: Session, space: Space, operator: Member) -> None:
        attachment_service.create_attachment(session, space, "a.md", b"1", operator)
        attachment_service.create_attachment(session, space, "b.md", b"2", operator)
        assert attachment_service.count_attachments(session, space.space_id) == 2


class TestDelete:
    """删除行为。"""

    def test_delete_removes_record_and_file(
        self, session: Session, space: Space, operator: Member, upload_root: Path
    ) -> None:
        attachment = attachment_service.create_attachment(session, space, "a.md", b"x", operator)
        stored = upload_root / attachment.file_path
        attachment_service.delete_attachment(session, attachment)
        assert not stored.exists()
        assert session.get(Attachment, attachment.attachment_id) is None

    def test_delete_is_idempotent_for_missing_file(
        self, session: Session, space: Space, operator: Member, upload_root: Path
    ) -> None:
        attachment = attachment_service.create_attachment(session, space, "a.md", b"x", operator)
        stored = upload_root / attachment.file_path
        stored.unlink()
        attachment_service.delete_attachment(session, attachment)
        assert session.get(Attachment, attachment.attachment_id) is None


class TestReadContent:
    """读取物理内容。"""

    def test_read_returns_bytes(self, session: Session, space: Space, operator: Member) -> None:
        attachment = attachment_service.create_attachment(
            session, space, "a.md", b"content", operator
        )
        assert attachment_service.read_attachment_content(session, attachment) == b"content"

    def test_read_without_backend(self, session: Session, space: Space, operator: Member) -> None:
        attachment = attachment_service.create_attachment(
            session, space, "a.md", b"content", operator
        )
        registry.clear_all()
        try:
            with pytest.raises(StorageError):
                attachment_service.read_attachment_content(session, attachment)
        finally:
            from app.plugins import register_all

            register_all()


class TestCleanupHelpers:
    """批量查询辅助函数。"""

    def test_list_by_document_ids_empty(self, session: Session) -> None:
        assert attachment_service.list_attachments_by_document_ids(session, []) == []

    def test_list_by_space_id(self, session: Session, space: Space, operator: Member) -> None:
        attachment_service.create_attachment(session, space, "a.md", b"1", operator)
        paths = attachment_service.list_attachment_paths_by_space_id(session, space.space_id)
        assert len(paths) == 1
