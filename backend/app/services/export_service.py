"""导出业务逻辑。

职责边界：
- 把文档 / 文档库组织成导出用的 HTML（封面、目录、正文）
- 通过 ``app.plugins.registry`` 获取导出器插件（**不 import 具体插件实现**）
- 调用插件生成文件并回读内容，供接口层直接响应
- 只读模块：导出不写数据库，无事务边界

本模块**不感知 HTTP**（不抛 ``HTTPException``、不 import ``Depends``），
也不产出响应 schema —— 响应组装由 ``app.api.export`` 完成。

复用关系：

- Markdown → HTML 复用 B8 的渲染服务（``render_service``），不重复实现渲染
- 图片内联复用 B11 的附件存储（``attachment_service``），使导出 PDF 中的
  插图不会出现「裂图」
"""

from __future__ import annotations

import base64
import html as html_lib
import logging
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ExportError, NotFoundError, ValidationError
from app.models.attachment import Attachment
from app.models.document import Document
from app.models.space import Space
from app.plugins import registry
from app.services import attachment_service, option_service, render_service, tree_service

logger = logging.getLogger(__name__)

# 导出格式标识
FORMAT_PDF = "pdf"

# 附件下载接口路径，用于识别正文中的插图引用
_ATTACHMENT_SRC_PATTERN = re.compile(r'src="(/api/attachments/(\d+)/download)"')

# 单张插图内联的最大字节数，超出则跳过（避免 PDF 体积失控）
_MAX_INLINE_IMAGE_BYTES = 5 * 1024 * 1024

# 文档树根节点的标识（建库时自动创建），导出时跳过
_ROOT_IDENTIFY = tree_service.ROOT_DOCUMENT_IDENTIFY

# 扩展名到 MIME 的映射，用于内联插图
_MIME_BY_EXTENSION: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
}


def export_document_pdf(db: Session, space: Space, document: Document) -> bytes:
    """导出单个文档为 PDF。

    Args:
        db: 数据库会话。
        space: 所属文档库。
        document: 目标文档。

    Returns:
        PDF 文件内容字节。

    Raises:
        NotFoundError: 文档不属于该库。
        ExportError: 导出失败。
    """
    if document.space_id != space.space_id:
        raise NotFoundError("文档不存在")

    _require_enabled()
    html = _render_document_body(db, document)
    return _run_exporter(
        db=db,
        html=html,
        title=document.document_name,
        output_name=f"{document.identify or document.document_id}.pdf",
    )


def export_space_pdf(db: Session, space: Space) -> bytes:
    """导出整个文档库为 PDF。

    导出内容包含三部分：封面页、文档树目录、各文档正文（按树的顺序排列）。

    Args:
        db: 数据库会话。
        space: 目标文档库。

    Returns:
        PDF 文件内容字节。

    Raises:
        ExportError: 导出失败。
    """
    _require_enabled()
    nodes = tree_service.build_tree(db, space.space_id)
    documents = _collect_documents(db, space.space_id, nodes)

    sections = [_render_document_body(db, document) for document in documents]
    html = _build_space_html(space, nodes, documents, sections)
    return _run_exporter(
        db=db,
        html=html,
        title=space.space_name,
        output_name=f"{space.identify}.pdf",
    )


def list_export_formats() -> list[str]:
    """返回当前已注册导出器支持的格式列表。"""
    formats: list[str] = []
    for exporter in registry.all_exporters():
        for fmt in exporter.supported_formats():
            if fmt not in formats:
                formats.append(fmt)
    return formats


def is_enabled() -> bool:
    """导出功能是否可用。

    开关 ``enable_export`` 默认为关闭：PDF 生成会占用可观的 CPU 与内存，
    属于可选的增值能力，部署方按需开启。
    """
    return bool(settings.enable_export) and bool(list_export_formats())


def _require_enabled() -> None:
    """校验导出开关。

    Raises:
        ValidationError: 导出功能未启用。
    """
    if not settings.enable_export:
        # 功能未启用是配置状态而非服务端故障，用 400 而非 500 更贴近语义，
        # 前端据此提示「导出功能未开启」而不是「服务器错误」
        raise ValidationError("导出功能未启用，请联系管理员开启")


def _run_exporter(db: Session, html: str, title: str, output_name: str) -> bytes:
    """调用导出器插件生成文件并回读内容。

    导出物只存在于内存，不落盘：落盘会产生无人清理的临时文件，
    而接口层是直接把内容作为响应体返回的。

    Args:
        db: 数据库会话，用于读取导出相关的运行期配置。
        html: 完整的导出 HTML。
        title: 文档标题。
        output_name: 建议的文件名（仅用于日志与临时文件名）。

    Returns:
        导出文件的字节内容。

    Raises:
        ExportError: 没有可用导出器，或生成失败。
    """
    exporter = registry.get_exporter_by_format(FORMAT_PDF)
    if exporter is None:
        # 插件未注册说明部署不完整，属于服务端配置错误而非用户输入错误
        raise ExportError("导出功能未就绪")

    # 字体路径是运行期配置（后台「PDF 导出字体路径」选项），在 service 层读取后
    # 通过导出选项传给插件 —— 插件不能反向 import service（见 backend/rules §13）
    font_path = option_service.get_value(db, "export_font")

    # mkstemp 返回的文件句柄必须显式关闭，否则 Windows 上文件仍被占用，
    # 后面的删除会因「另一个程序正在使用此文件」而失败
    handle, temp_name = tempfile.mkstemp(suffix=".pdf", prefix="per-doc-export-")
    os.close(handle)
    temp_path = Path(temp_name)
    try:
        exporter.export(
            source="",
            output_path=str(temp_path),
            options={"html": html, "title": title, "font": font_path},
        )
        return temp_path.read_bytes()
    except ExportError:
        raise
    except Exception as exc:  # noqa: BLE001 - 插件边界收敛为业务异常
        logger.exception("导出失败：%s", output_name)
        raise ExportError("导出失败") from exc
    finally:
        temp_path.unlink(missing_ok=True)


def _collect_documents(
    db: Session,
    space_id: int,
    nodes: list[tree_service.TreeNode],
) -> list[Document]:
    """按文档树顺序收集参与导出的文档。

    根节点（``identify = "root"``）只是挂载点，不作为正文导出。

    Args:
        db: 数据库会话。
        space_id: 文档库 id。
        nodes: 树的顶层节点。

    Returns:
        按树顺序排列的文档列表。
    """
    ordered_ids: list[int] = []

    def walk(items: list[tree_service.TreeNode]) -> None:
        for node in items:
            if node.identify != _ROOT_IDENTIFY:
                ordered_ids.append(node.document_id)
            walk(node.children)

    walk(nodes)
    if not ordered_ids:
        return []

    stmt = select(Document).where(Document.document_id.in_(ordered_ids))
    rows = list(db.scalars(stmt).all())
    by_id = {row.document_id: row for row in rows}
    return [by_id[item] for item in ordered_ids if item in by_id]


def _render_document_body(db: Session, document: Document) -> str:
    """渲染单个文档的正文 HTML。

    复用 B8 的渲染服务产出 HTML，再把附件插图内联为 base64，
    使导出 PDF 中的插图不会出现「裂图」。

    Args:
        db: 数据库会话。
        document: 目标文档。

    Returns:
        文档正文 HTML 片段。
    """
    html = render_service.render_markdown(document.markdown)
    return _inline_attachment_images(db, html)


def _inline_attachment_images(db: Session, html: str) -> str:
    """把正文中的附件插图引用替换为内联的 base64 数据。

    导出是离线过程，PDF 生成器无法访问应用自身的附件下载接口，
    因此必须把图片内容直接带进文档。

    Args:
        db: 数据库会话。
        html: 正文 HTML。

    Returns:
        替换后的 HTML。
    """

    def replace(match: re.Match[str]) -> str:
        attachment_id = int(match.group(2))
        data_uri = _attachment_data_uri(db, attachment_id)
        if data_uri is None:
            # 取不到就保留原引用，交给渲染器输出为占位，不让整篇导出失败
            return match.group(0)
        return f'src="{data_uri}"'

    return _ATTACHMENT_SRC_PATTERN.sub(replace, html)


def _attachment_data_uri(db: Session, attachment_id: int) -> str | None:
    """读取附件内容并构造 base64 数据 URI。

    Args:
        db: 数据库会话。
        attachment_id: 附件 id。

    Returns:
        ``data:`` URI；附件不存在或读取失败时返回 ``None``。
    """
    attachment = db.get(Attachment, attachment_id)
    if attachment is None:
        return None

    try:
        content = attachment_service.read_attachment_content(db, attachment)
    except Exception:  # noqa: BLE001 - 单张图片缺失不应中断整篇导出
        logger.warning("导出时读取附件失败 (attachment_id=%s)", attachment_id)
        return None

    if len(content) > _MAX_INLINE_IMAGE_BYTES:
        logger.info("附件过大未内联 (attachment_id=%s, size=%s)", attachment_id, len(content))
        return None

    encoded = base64.b64encode(content).decode("ascii")
    return f"data:{_guess_mime(attachment.file_ext or '')};base64,{encoded}"


def _guess_mime(extension: str) -> str:
    """按扩展名推断 MIME 类型。"""
    return _MIME_BY_EXTENSION.get(extension.lower(), "application/octet-stream")


def _build_space_html(
    space: Space,
    nodes: list[tree_service.TreeNode],
    documents: list[Document],
    sections: list[str],
) -> str:
    """组装整库导出的 HTML。

    Args:
        space: 目标文档库。
        nodes: 树的顶层节点。
        documents: 参与导出的文档列表。
        sections: 与 ``documents`` 一一对应的正文 HTML。

    Returns:
        完整 HTML 片段。
    """
    parts: list[str] = [_build_cover(space, len(documents)), _build_toc(nodes)]
    for document, body in zip(documents, sections, strict=True):
        heading = f'<h1 class="doc-title">{_escape(document.document_name)}</h1>'
        parts.append(f'<div class="doc-section">{heading}{body}</div>')
    return "".join(parts)


def _build_cover(space: Space, document_count: int) -> str:
    """生成封面页 HTML。"""
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    meta_lines: list[str] = []
    if space.group_name:
        meta_lines.append(f'<p class="doc-cover-meta">分组：{_escape(space.group_name)}</p>')
    meta_lines.append(f'<p class="doc-cover-meta">文档数量：{document_count}</p>')
    meta_lines.append(f'<p class="doc-cover-meta">导出时间：{generated_at}</p>')
    description = (
        f'<p class="doc-cover-meta">{_escape(space.description)}</p>' if space.description else ""
    )
    return (
        '<div class="doc-cover">'
        f'<h1 class="doc-cover-title">{_escape(space.space_name)}</h1>'
        f"{description}"
        f"{''.join(meta_lines)}"
        "</div>"
    )


def _build_toc(nodes: list[tree_service.TreeNode]) -> str:
    """生成文档树目录 HTML。"""
    items = _render_toc_items(nodes)
    if not items:
        return ""
    return (
        '<div class="doc-toc"><h1 class="doc-toc-title">目录</h1>'
        f'<ul class="doc-toc-list">{items}</ul></div>'
    )


def _render_toc_items(nodes: list[tree_service.TreeNode]) -> str:
    """递归渲染目录项。

    根节点只是挂载点，不出现在目录中。

    Args:
        nodes: 当前层级的节点。

    Returns:
        ``<li>`` 片段串。
    """
    parts: list[str] = []
    for node in nodes:
        if node.identify == _ROOT_IDENTIFY:
            # 根节点的子节点直接上提一层，避免目录多出无意义的层级
            children = _render_toc_items(node.children)
            if children:
                parts.append(children)
            continue
        parts.append(f"<li>{_escape(node.document_name)}")
        children = _render_toc_items(node.children)
        if children:
            parts.append(f"<ul>{children}</ul>")
        parts.append("</li>")
    return "".join(parts)


def _escape(text: str) -> str:
    """HTML 转义。"""
    return html_lib.escape(text)
