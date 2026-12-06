"""B12 PDF 导出器插件测试。

覆盖：格式声明、导出产物有效性、中文字体处理、异常收敛。
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.core.exceptions import ExportError
from app.plugins.exporter.pdf_exporter import (
    _DEFAULT_CSS,
    PdfExporter,
    _build_document,
    _font_face_css,
    prepare_font,
)

CHINESE_MARKDOWN = """
# 中文标题

正文段落，包含中文与 English 混排。

## 二级标题

- 列表项一
- 列表项二

```python
def hello():
    return "中文"
```

| 名称 | 说明 |
| --- | --- |
| 用户登录 | POST /api/auth/login |
"""


def _read_pdf(path: Path) -> bytes:
    """读取导出的 PDF 内容。"""
    return path.read_bytes()


def _extract_text(path: Path) -> str:
    """从 PDF 中提取文本（pypdf 为 xhtml2pdf 的依赖，已随包安装）。"""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(_read_pdf(path)))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


class TestPluginMeta:
    """插件元信息与格式声明。"""

    def test_meta_fields(self) -> None:
        meta = PdfExporter.meta
        assert meta.name == "pdf"
        assert meta.version
        assert "PDF" in meta.description

    def test_supported_formats(self) -> None:
        assert PdfExporter().supported_formats() == ["pdf"]

    def test_satisfies_protocol(self) -> None:
        from app.plugins.base import DocumentExporter

        assert isinstance(PdfExporter(), DocumentExporter)


class TestExport:
    """导出产物。"""

    def test_export_creates_pdf_file(self, tmp_path: Path) -> None:
        target = tmp_path / "out.pdf"
        result = PdfExporter().export("", str(target), {"html": "<p>hello</p>"})
        assert result == str(target)
        assert target.is_file()

    def test_export_produces_valid_pdf_header(self, tmp_path: Path) -> None:
        target = tmp_path / "out.pdf"
        PdfExporter().export("", str(target), {"html": "<p>hello</p>"})
        assert _read_pdf(target).startswith(b"%PDF-")

    def test_export_creates_parent_directory(self, tmp_path: Path) -> None:
        target = tmp_path / "nested" / "deep" / "out.pdf"
        PdfExporter().export("", str(target), {"html": "<p>hello</p>"})
        assert target.is_file()

    def test_export_empty_html_still_produces_pdf(self, tmp_path: Path) -> None:
        target = tmp_path / "out.pdf"
        PdfExporter().export("", str(target))
        assert target.is_file()
        assert _read_pdf(target).startswith(b"%PDF-")

    def test_export_falls_back_to_source_when_no_html(self, tmp_path: Path) -> None:
        """未传 html 时用源码兜底，特殊字符不应破坏文档结构。"""
        target = tmp_path / "out.pdf"
        PdfExporter().export("<script>alert(1)</script>", str(target))
        assert target.is_file()

    def test_export_writes_chinese_text(self, tmp_path: Path) -> None:
        """中文字形必须真正落到 PDF 里，而不是方块或空白。"""
        target = tmp_path / "out.pdf"
        PdfExporter().export("", str(target), {"html": "<h1>中文标题</h1><p>正文内容</p>"})
        text = _extract_text(target)
        assert "中文标题" in text
        assert "正文内容" in text

    def test_export_writes_markdown_rendered_html(self, tmp_path: Path) -> None:
        """HTML 中的表格与代码块内容应出现在 PDF 文本中。"""
        target = tmp_path / "out.pdf"
        html = (
            "<h1>标题</h1>"
            "<table><tr><th>名称</th></tr><tr><td>用户登录</td></tr></table>"
            "<pre><code>def hello():</code></pre>"
        )
        PdfExporter().export("", str(target), {"html": html})
        text = _extract_text(target)
        assert "用户登录" in text
        assert "def hello():" in text


class TestFont:
    """中文字体处理。"""

    def test_prepare_font_returns_family_and_face(self) -> None:
        family, face_css, font_path = prepare_font()
        assert family
        if font_path is not None:
            assert "@font-face" in face_css
            assert font_path.is_file()

    def test_prepare_font_falls_back_to_cid(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """找不到任何字体文件时回退到内置 CID 字体，不应抛异常。"""
        from app.plugins.exporter import pdf_exporter

        monkeypatch.setattr(pdf_exporter, "_SYSTEM_CJK_FONTS", ())
        monkeypatch.setenv("PER_DOC_EXPORT_FONT", "")
        get_settings.cache_clear()

        family, face_css, font_path = pdf_exporter.prepare_font()
        assert family == "STSong-Light"
        assert face_css == ""
        assert font_path is None

    def test_configured_font_is_preferred(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from app.plugins.exporter import pdf_exporter

        fake_font = tmp_path / "fake.ttf"
        fake_font.write_bytes(b"not-a-real-font")
        monkeypatch.setenv("PER_DOC_EXPORT_FONT", str(fake_font))
        get_settings.cache_clear()

        family, face_css, font_path = pdf_exporter.prepare_font()
        assert font_path == fake_font.resolve()
        assert family == pdf_exporter._EMBEDDED_FAMILY
        assert "fake.ttf" in face_css

    def test_font_face_css_uses_file_uri(self, tmp_path: Path) -> None:
        font = tmp_path / "f.ttf"
        font.write_bytes(b"x")
        css = _font_face_css(font)
        assert css.startswith("@font-face")
        assert "url('file:///" in css


class TestDocumentBuilding:
    """HTML 文档组装。"""

    def test_build_document_contains_body(self) -> None:
        html = _build_document("<p>正文</p>", _DEFAULT_CSS, "Font", "", "标题")
        assert "<p>正文</p>" in html
        assert "utf-8" in html
        assert "<title>标题</title>" in html

    def test_build_document_escapes_title(self) -> None:
        html = _build_document("", "", "Font", "", "<script>x</script>")
        assert "<script>x</script>" not in html
        assert "&lt;script&gt;" in html

    def test_build_document_applies_font_family(self) -> None:
        html = _build_document("", "", "MyFont", "", "t")
        assert "font-family: 'MyFont'" in html

    def test_build_document_includes_face_css(self) -> None:
        html = _build_document("", "", "MyFont", "@font-face{...}", "t")
        assert "@font-face{...}" in html


class TestErrorHandling:
    """异常收敛。"""

    def test_export_failure_raises_export_error(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """插件内部异常必须收敛为 ``ExportError``，不裸抛底层异常。"""
        from app.plugins.exporter import pdf_exporter

        class BrokenPisa:
            @staticmethod
            def CreatePDF(*args: object, **kwargs: object) -> None:  # noqa: N802 - 对齐库接口
                raise RuntimeError("boom")

        class BrokenModule:
            pisa = BrokenPisa

        monkeypatch.setitem(__import__("sys").modules, "xhtml2pdf", BrokenModule)
        with pytest.raises(ExportError):
            pdf_exporter._render_pdf("<p>x</p>", str(tmp_path / "out.pdf"))

    def test_non_zero_status_raises_export_error(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from app.plugins.exporter import pdf_exporter

        class BrokenPisa:
            @staticmethod
            def CreatePDF(*args: object, **kwargs: object) -> object:  # noqa: N802 - 对齐库接口
                class Status:
                    err = 1

                return Status()

        class BrokenModule:
            pisa = BrokenPisa

        monkeypatch.setitem(__import__("sys").modules, "xhtml2pdf", BrokenModule)
        with pytest.raises(ExportError):
            pdf_exporter._render_pdf("<p>x</p>", str(tmp_path / "out.pdf"))
