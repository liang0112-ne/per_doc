"""PDF 导出器插件（基于 xhtml2pdf）。

实现 ``app.plugins.base.DocumentExporter`` 契约（见 ``backend/rules/backend.mdc`` §13.2）。

设计要点：

- **不重复实现 Markdown 渲染**：核心渲染服务（B8）已把 Markdown 转成 HTML，
  并通过 ``options["html"]`` 传入，本插件只负责「HTML → PDF」的排版与字体处理
- **中文必须显式指定字体**：ReportLab 内置的西文字体不含 CJK 字形，
  缺字体时中文会渲染成方块或空白。字体策略三级降级：
  配置指定的字体文件 → 系统常见中文字体 → ReportLab 内置的 Adobe-GB1
  CID 字体 ``STSong-Light``（不嵌入字体文件，体积小）

- **样式表由本插件拥有**：PDF 排版属于导出格式的职责，与阅读页样式无关，
  因此 CSS 模板不放在核心层，核心层也不感知具体导出格式
- **失败一律抛 ``ExportError``**，不裸抛 Exception（规则 §13.4）

导入 ``xhtml2pdf`` 采用惰性导入：未安装该依赖时应用仍可正常启动，
只有真正调用导出时才会失败，不会让整个服务起不来。
"""

from __future__ import annotations

import html as html_lib
import logging
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.core.exceptions import ExportError
from app.plugins.base import PluginMeta

logger = logging.getLogger(__name__)

# 插件注册名
PLUGIN_NAME = "pdf"

# ReportLab 内置的 Adobe-GB1 中文 CID 字体（不嵌入文件，由阅读器替换渲染）
_CID_FONT_NAME = "STSong-Light"

# 嵌入字体的 CSS 字体族名
_EMBEDDED_FAMILY = "PdfDocFont"

# 系统常见中文字体候选路径，按优先级排列（Windows / Linux / macOS）
_SYSTEM_CJK_FONTS: tuple[str, ...] = (
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simsun.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)

# PDF 排版样式：xhtml2pdf 支持的 CSS 子集有限，故只写它真正支持的属性
_DEFAULT_CSS = """
@page { size: A4 portrait; margin: 2cm 1.8cm; }
body { font-size: 10.5pt; line-height: 1.6; color: #24292f; }
h1 { font-size: 20pt; margin: 0 0 12pt 0; color: #111418; }
h2 { font-size: 15pt; margin: 16pt 0 8pt 0; color: #111418; }
h3 { font-size: 13pt; margin: 14pt 0 6pt 0; color: #1f2328; }
h4 { font-size: 11.5pt; margin: 12pt 0 6pt 0; color: #1f2328; }
p { margin: 0 0 8pt 0; }
ul, ol { margin: 0 0 8pt 0; padding-left: 18pt; }
li { margin: 0 0 3pt 0; }
blockquote { margin: 8pt 0; padding: 4pt 10pt; background-color: #f6f8fa; color: #57606a; }
pre { background-color: #f6f8fa; padding: 8pt; margin: 8pt 0; }
code { font-size: 9.5pt; }
table { margin: 8pt 0; }
td, th { border: 1px solid #d0d7de; padding: 4pt 6pt; }
th { background-color: #f6f8fa; }
img { max-width: 480px; }
hr { margin: 12pt 0; }
a { color: #0969da; }
.doc-cover-title { font-size: 26pt; margin-bottom: 10pt; }
.doc-cover-meta { font-size: 11pt; color: #57606a; margin-bottom: 4pt; }
.doc-toc-title { font-size: 18pt; margin-bottom: 10pt; }
.doc-toc-list { margin: 0 0 8pt 0; padding-left: 16pt; }
"""


class PdfExporter:
    """HTML → PDF 导出器。"""

    meta = PluginMeta(
        name=PLUGIN_NAME,
        version="1.0.0",
        description="基于 xhtml2pdf 的 PDF 导出器，支持中文字体与分页",
        capabilities=("pdf",),
    )

    def supported_formats(self) -> list[str]:
        """返回支持的格式标识。"""
        return ["pdf"]

    def export(
        self,
        source: str,
        output_path: str,
        options: dict[str, Any] | None = None,
    ) -> str:
        """把内容导出为 PDF 文件。

        Args:
            source: 源文档 Markdown 源码。仅在调用方未提供 ``options["html"]``
                时作为兜底内容使用。
            output_path: 输出文件路径。
            options: 导出选项。
                - ``html``: 核心渲染服务产出的 HTML 正文片段，优先使用。
                - ``title``: 文档标题，写入 PDF 元信息。
                - ``css``: 追加的样式表；缺省时使用插件自带的默认样式。
                - ``font``: 中文字体文件路径；缺省时按系统常见路径自动探测。

        Returns:
            实际写入的文件路径。

        Raises:
            ExportError: 依赖缺失或生成失败。
        """
        opts = options or {}
        body = str(opts.get("html") or "") or html_lib.escape(source)
        title = str(opts.get("title") or "导出文档")
        css = str(opts.get("css") or "") + _DEFAULT_CSS

        family, face_css, font_path = prepare_font(opts.get("font"))
        html = _build_document(body, css, family, face_css, title)
        _render_pdf(html, output_path, font_path)
        return output_path


def prepare_font(configured: Any = None) -> tuple[str, str, Path | None]:
    """准备 PDF 使用的中文字体。

    降级顺序：调用方指定的字体文件 → 系统常见中文字体 → 内置 CID 字体。

    Args:
        configured: 字体文件路径。语义区分三种取值：

            - ``None``（默认）：调用方没有指定，沿用 ``settings.export_font``
              作为默认值 —— 这是「尚未配置运行期选项」的旧路径；
            - 非空字符串：显式指定的字体文件，**只**用它，不再自动探测；
            - 空字符串：显式清空（管理员在后台把该项清掉），
              退回到系统常见路径自动探测。

    Returns:
        ``(字体族名, @font-face 样式片段, 字体文件路径)``；
        使用内置 CID 字体时后两项分别为空串与 ``None``。
    """
    if configured is None:
        configured = settings.export_font or ""

    candidates: list[Path] = []
    explicit = str(configured).strip()
    if explicit:
        candidates.append(Path(explicit))
    else:
        candidates.extend(Path(item) for item in _SYSTEM_CJK_FONTS)

    for path in candidates:
        try:
            if path.is_file():
                return _EMBEDDED_FAMILY, _font_face_css(path), path.resolve()
        except OSError:
            logger.warning("导出字体不可读：%s", path)
            continue

    _ensure_cid_font()
    logger.info("未找到可嵌入的中文字体，回退到内置 CID 字体 %s", _CID_FONT_NAME)
    return _CID_FONT_NAME, "", None


def _font_face_css(path: Path) -> str:
    """生成把本地字体文件嵌入 PDF 的 ``@font-face`` 样式。

    Args:
        path: 字体文件路径。

    Returns:
        ``@font-face`` 样式片段。
    """
    try:
        uri = path.resolve().as_uri()
    except ValueError:
        # as_uri() 只接受绝对路径，解析失败时退回相对路径写法
        uri = path.as_posix()
    return f"@font-face {{ font-family: '{_EMBEDDED_FAMILY}'; src: url('{uri}'); }}\n"


def _ensure_cid_font() -> None:
    """注册 ReportLab 内置的中文 CID 字体（幂等）。

    该字体不嵌入字体文件，体积小但依赖阅读器自带中文字体，
    因此只在找不到可嵌入字体时作为兜底。
    """
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    except ImportError:
        logger.warning("reportlab 不可用，PDF 中文排版可能异常")
        return

    try:
        pdfmetrics.getFont(_CID_FONT_NAME)
    except KeyError:
        try:
            pdfmetrics.registerFont(UnicodeCIDFont(_CID_FONT_NAME))
        except Exception:  # noqa: BLE001 - 字体注册失败不应让插件整体不可用
            logger.exception("注册 CID 中文字体失败")
            return

    try:
        pdfmetrics.registerFontFamily(
            _CID_FONT_NAME,
            normal=_CID_FONT_NAME,
            bold=_CID_FONT_NAME,
            italic=_CID_FONT_NAME,
            boldItalic=_CID_FONT_NAME,
        )
    except Exception:  # noqa: BLE001 - 字体族注册失败只影响粗体表现
        logger.debug("注册中文字体族失败", exc_info=True)


def _build_document(body: str, css: str, family: str, face_css: str, title: str) -> str:
    """把正文片段包装成完整的 HTML 文档。

    Args:
        body: 正文 HTML 片段。
        css: 样式表。
        family: 字体族名。
        face_css: ``@font-face`` 片段，可为空。
        title: 文档标题。

    Returns:
        完整 HTML 文档字符串。
    """
    safe_title = html_lib.escape(title)
    return (
        "<!DOCTYPE html>"
        '<html><head><meta charset="utf-8" />'
        f"<title>{safe_title}</title>"
        f"<style>{face_css}{css}\n"
        "body, title, p, div, span, h1, h2, h3, h4, h5, h6, li, td, th, "
        f"pre, code, blockquote, a {{ font-family: '{family}'; }}\n"
        "</style></head>"
        f"<body>{body}</body></html>"
    )


def _render_pdf(html: str, output_path: str, font_path: Path | None = None) -> None:
    """调用 xhtml2pdf 生成 PDF 文件。

    Args:
        html: 完整 HTML 文档。
        output_path: 输出文件路径。
        font_path: 需要嵌入的字体文件路径；``None`` 表示使用内置字体。

    Raises:
        ExportError: 依赖缺失或生成失败。
    """
    try:
        from xhtml2pdf import pisa
    except ImportError as exc:
        raise ExportError("未安装 PDF 导出依赖 xhtml2pdf") from exc

    target = Path(output_path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("wb") as handle:
            status = pisa.CreatePDF(
                html,
                dest=handle,
                encoding="utf-8",
                resource_policy=_build_policy(font_path),
            )
    except ExportError:
        raise
    except Exception as exc:  # noqa: BLE001 - 插件边界必须收敛为业务异常
        logger.exception("PDF 生成失败：%s", output_path)
        raise ExportError("PDF 生成失败") from exc

    if getattr(status, "err", 0):
        logger.error("xhtml2pdf 返回错误码 %s：%s", status.err, output_path)
        raise ExportError("PDF 生成失败")


def _build_policy(font_path: Path | None) -> Any:
    """构造渲染资源访问策略。

    xhtml2pdf 默认只允许读取「当前工作目录」下的本地文件，字体文件在
    系统字体目录中会被拒绝。因此这里显式把字体目录加入允许列表，
    同时**关闭远程访问**（导出内容来自用户数据，绝不允许它去拉取外网资源，
    否则就成了 SSRF 入口）。
    """
    try:
        from xhtml2pdf.config.resources import ResourceAccessPolicy
    except ImportError:
        return None

    extra_roots: tuple[Path, ...] = ()
    if font_path is not None:
        extra_roots = (font_path.parent,)
    return ResourceAccessPolicy(
        base_dir=Path.cwd(),
        extra_roots=extra_roots,
        allow_remote=False,
        allow_private_networks=False,
    )
