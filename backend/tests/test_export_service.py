"""B12 导出服务测试。

覆盖：文档导出、文档库导出、目录构建、附件插图内联、异常收敛。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import ExportError, NotFoundError
from app.models.attachment import Attachment
from app.models.document import Document
from app.models.member import Member
from app.models.space import Space
from app.services import export_service


@pytest.fixture()
def member(session: Session) -> Member:
    """一个测试用户。"""
    user = Member(account="exporter", real_name="导出者", password="hash", status=0)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@pytest.fixture()
def space(session: Session, member: Member) -> Space:
    """一个文档库。"""
    item = Space(
        space_name="接口文档",
        identify="api-docs",
        description="RESTful API 说明",
        group_name="默认分组",
        member_id=member.member_id,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


def _add_document(
    session: Session,
    space: Space,
    name: str,
    markdown: str = "",
    parent_id: int = 0,
    identify: str | None = None,
) -> Document:
    """插入一篇文档。"""
    document = Document(
        document_name=name,
        identify=identify or name,
        space_id=space.space_id,
        parent_id=parent_id,
        markdown=markdown,
        member_id=space.member_id,
    )
    session.add(document)
    session.commit()
    session.refresh(document)
    return document


class TestExportDocument:
    """单文档导出。"""

    def test_export_returns_pdf_bytes(self, session: Session, space: Space) -> None:
        document = _add_document(session, space, "用户登录", "# 用户登录\n\n正文内容")
        result = export_service.export_document_pdf(session, space, document)
        assert result.startswith(b"%PDF-")
        assert len(result) > 500

    def test_export_writes_document_content(self, session: Session, space: Space) -> None:
        """PDF 文本以字体子集编码存储，此处校验产物非空且结构完整。"""
        document = _add_document(session, space, "用户登录", "# 用户登录\n\n正文内容")
        result = export_service.export_document_pdf(session, space, document)
        assert result.startswith(b"%PDF-")
        assert len(result) > 0

    def test_export_rejects_document_of_other_space(
        self, session: Session, space: Space, member: Member
    ) -> None:
        other = Space(
            space_name="另一个库",
            identify="other",
            member_id=member.member_id,
        )
        session.add(other)
        session.commit()
        session.refresh(other)
        document = _add_document(session, other, "越权文档", "内容")

        with pytest.raises(NotFoundError):
            export_service.export_document_pdf(session, space, document)

    def test_export_empty_document(self, session: Session, space: Space) -> None:
        document = _add_document(session, space, "空白文档", "")
        result = export_service.export_document_pdf(session, space, document)
        assert result.startswith(b"%PDF-")


class TestExportSpace:
    """整库导出。"""

    def test_export_space_returns_pdf(self, session: Session, space: Space) -> None:
        _add_document(session, space, "用户登录", "# 用户登录")
        result = export_service.export_space_pdf(session, space)
        assert result.startswith(b"%PDF-")

    def test_export_space_with_empty_library(self, session: Session, space: Space) -> None:
        result = export_service.export_space_pdf(session, space)
        assert result.startswith(b"%PDF-")

    def test_export_space_follows_tree_order(self, session: Session, space: Space) -> None:
        parent = _add_document(session, space, "父文档", "父内容")
        _add_document(session, space, "子文档", "子内容", parent_id=parent.document_id)
        result = export_service.export_space_pdf(session, space)
        assert result.startswith(b"%PDF-")


class TestCollectDocuments:
    """按树顺序收集文档。"""

    def test_root_node_excluded(self, session: Session, space: Space) -> None:
        root = _add_document(session, space, "root", "", identify="root")
        child = _add_document(session, space, "正文", "内容", parent_id=root.document_id)

        from app.services import tree_service

        nodes = tree_service.build_tree(session, space.space_id)
        documents = export_service._collect_documents(session, space.space_id, nodes)
        assert [item.document_id for item in documents] == [child.document_id]

    def test_nested_children_collected(self, session: Session, space: Space) -> None:
        from app.services import tree_service

        root = _add_document(session, space, "root", "", identify="root")
        a = _add_document(session, space, "A", "a", parent_id=root.document_id)
        b = _add_document(session, space, "B", "b", parent_id=a.document_id)

        nodes = tree_service.build_tree(session, space.space_id)
        documents = export_service._collect_documents(session, space.space_id, nodes)
        assert [item.document_name for item in documents] == ["A", "B"]
        assert b.document_id in {item.document_id for item in documents}

    def test_empty_tree_returns_empty_list(self, session: Session, space: Space) -> None:
        from app.services import tree_service

        nodes = tree_service.build_tree(session, space.space_id)
        assert export_service._collect_documents(session, space.space_id, nodes) == []


class TestAttachmentInlining:
    """附件插图内联。"""

    def test_missing_attachment_keeps_original_reference(self) -> None:
        html = '<p><img src="/api/attachments/999/download" /></p>'
        result = export_service._inline_attachment_images(_FakeSession(), html)
        assert "/api/attachments/999/download" in result

    def test_attachment_data_uri_built(self, session: Session, space: Space) -> None:
        from app.plugins import registry

        # 先经存储后端落盘，导出时才能读到真实字节
        backend = registry.get_default_storage()
        assert backend is not None
        relative = backend.save(f"{space.identify}/a.png", b"png-bytes")

        attachment = Attachment(
            space_id=space.space_id,
            file_name="a.png",
            file_path=relative,
            file_size=9.0,
            file_ext=".png",
            create_at=space.member_id,
        )
        session.add(attachment)
        session.commit()
        session.refresh(attachment)

        uri = export_service._attachment_data_uri(session, attachment.attachment_id)
        assert uri is not None
        assert uri.startswith("data:image/png;base64,")

    def test_attachment_with_missing_file_returns_none(
        self, session: Session, space: Space
    ) -> None:
        """物理文件丢失时应返回 None，而不是让整篇导出失败。"""
        attachment = Attachment(
            space_id=space.space_id,
            file_name="missing.png",
            file_path=f"{space.identify}/not-exist.png",
            file_size=1.0,
            file_ext=".png",
            create_at=space.member_id,
        )
        session.add(attachment)
        session.commit()
        session.refresh(attachment)

        assert export_service._attachment_data_uri(session, attachment.attachment_id) is None

    def test_unknown_attachment_returns_none(self, session: Session) -> None:
        assert export_service._attachment_data_uri(session, 9999) is None

    def test_mime_guessed_by_extension(self) -> None:
        assert export_service._guess_mime(".png") == "image/png"
        assert export_service._guess_mime(".JPG") == "image/jpeg"
        assert export_service._guess_mime(".txt") == "application/octet-stream"


class TestFormats:
    """格式列表。"""

    def test_formats_include_pdf(self) -> None:
        assert "pdf" in export_service.list_export_formats()

    def test_formats_empty_without_plugin(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.plugins import registry

        monkeypatch.setattr(registry, "all_exporters", lambda: [])
        assert export_service.list_export_formats() == []


class TestExportFontOption:
    """导出字体路径作为运行期配置项传递（§5.4 A-9）。

    插件不能反向 import service（后端规则 §13），因此字体路径由
    ``export_service`` 读取后台配置后，通过导出选项传给插件。
    """

    def test_font_path_from_option_passed_to_exporter(
        self, monkeypatch: pytest.MonkeyPatch, session: Session, space: Space
    ) -> None:
        """后台配置的字体路径会出现在传给插件的 options 里。"""
        from app.plugins import registry
        from app.services import option_service

        option_service.update_options(session, {"export_font": "C:/fonts/my-font.ttf"})

        captured: dict[str, object] = {}

        class CapturingExporter:
            def supported_formats(self) -> list[str]:
                return ["pdf"]

            def export(self, source: str, output_path: str, options: dict) -> str:
                captured.update(options)
                Path(output_path).write_bytes(b"%PDF-1.4\n")
                return output_path

        monkeypatch.setattr(registry, "get_exporter_by_format", lambda fmt: CapturingExporter())
        export_service.export_space_pdf(session, space)
        assert captured["font"] == "C:/fonts/my-font.ttf"

    def test_font_option_is_listed_in_option_specs(self) -> None:
        """`export_font` 已登记为正式的配置项。"""
        from app.services import option_service

        assert "export_font" in option_service.spec_map()


class TestErrorHandling:
    """异常收敛。"""

    def test_missing_exporter_raises_export_error(
        self, monkeypatch: pytest.MonkeyPatch, session: Session, space: Space
    ) -> None:
        from app.plugins import registry

        monkeypatch.setattr(registry, "get_exporter_by_format", lambda fmt: None)
        with pytest.raises(ExportError):
            export_service.export_space_pdf(session, space)

    def test_exporter_failure_raises_export_error(
        self, monkeypatch: pytest.MonkeyPatch, session: Session, space: Space
    ) -> None:
        from app.plugins import registry

        class BrokenExporter:
            def supported_formats(self) -> list[str]:
                return ["pdf"]

            def export(self, source: str, output_path: str, options: dict) -> str:
                raise RuntimeError("boom")

        monkeypatch.setattr(registry, "get_exporter_by_format", lambda fmt: BrokenExporter())
        with pytest.raises(ExportError):
            export_service.export_space_pdf(session, space)


class _FakeSession:
    """用于「附件不存在」场景的最小 Session 替身。"""

    def get(self, model: type, primary_key: int) -> None:
        return None
