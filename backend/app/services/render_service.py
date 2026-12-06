"""渲染服务：把 Markdown 渲染为 HTML。

职责边界：
- 通过 ``app.plugins.registry`` 获取渲染器插件（**不 import 具体插件实现**）
- 提供「渲染 + 写回 ``md_documents.content``」的事务边界
- 提供目录（TOC）提取能力，供阅读页右侧目录使用

渲染器本身是插件，插槽可替换；本模块只负责「取插件、传参、落库」。
若注册表中没有任何渲染器，视为部署配置错误，抛 ``RenderError``。
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, RenderError
from app.models.document import Document
from app.plugins import registry

logger = logging.getLogger(__name__)

# 默认渲染选项：正文渲染不带目录，目录单独走 render_toc
DEFAULT_RENDER_OPTIONS: dict[str, Any] = {"toc": False}


def render_markdown(markdown: str | None, options: dict[str, Any] | None = None) -> str:
    """渲染 Markdown 为 HTML。

    Args:
        markdown: Markdown 源码；为空时返回空字符串。
        options: 渲染选项，透传给插件。

    Returns:
        渲染后的 HTML。

    Raises:
        RenderError: 没有可用渲染器，或渲染失败。
    """
    if not markdown or not markdown.strip():
        return ""

    renderer = registry.get_default_renderer()
    if renderer is None:
        # 插件未注册说明部署不完整，属于服务端配置错误而非用户输入错误
        raise RenderError("渲染器未就绪")

    merged = {**DEFAULT_RENDER_OPTIONS, **(options or {})}
    return renderer.render(markdown, merged)


def render_toc(markdown: str | None) -> list[dict[str, Any]]:
    """提取 Markdown 的标题目录。

    Args:
        markdown: Markdown 源码。

    Returns:
        目录项列表，每项形如 ``{"level": 2, "text": "标题", "id": "标题"}``。
        没有渲染器或渲染器不支持目录提取时返回空列表。

    Raises:
        RenderError: 目录解析失败。
    """
    if not markdown or not markdown.strip():
        return []

    renderer = registry.get_default_renderer()
    if renderer is None:
        return []

    toc_fn = getattr(renderer, "render_toc", None)
    if toc_fn is None:
        # 插件只实现了 render，未实现目录提取，属插件能力缺失而非错误
        logger.warning("渲染器 %s 不支持目录提取", getattr(renderer.meta, "name", "?"))
        return []
    return toc_fn(markdown)


def render_document(
    db: Session,
    document: Document,
    options: dict[str, Any] | None = None,
) -> Document:
    """渲染文档内容并写回 ``content`` 字段。

    注意：此操作**不递增版本号**。``version`` 是 Markdown 内容的乐观锁依据，
    重新渲染不改变内容本身，若递增会让前端持有的版本号失效引发无谓的 409 冲突。

    Args:
        db: 数据库会话。
        document: 目标文档。
        options: 渲染选项。

    Returns:
        渲染后的文档。

    Raises:
        RenderError: 渲染失败。
    """
    document.content = render_markdown(document.markdown, options)
    db.commit()
    db.refresh(document)
    logger.info(
        "文档渲染完成 (document_id=%s, length=%s)",
        document.document_id,
        len(document.content or ""),
    )
    return document


def publish_document(
    db: Session,
    space_id: int,
    document_id: int,
    options: dict[str, Any] | None = None,
) -> Document:
    """重新渲染并发布指定文档。

    用于「Markdown 改了但 HTML 没同步」或「渲染规则变更后重新生成」的场景。

    Args:
        db: 数据库会话。
        space_id: 文档库 id。
        document_id: 文档 id。
        options: 渲染选项。

    Returns:
        渲染后的文档。

    Raises:
        NotFoundError: 文档不存在或不属于该库。
        RenderError: 渲染失败。
    """
    document = db.scalar(
        select(Document).where(
            Document.document_id == document_id,
            Document.space_id == space_id,
        )
    )
    if document is None:
        raise NotFoundError("文档不存在")
    return render_document(db, document, options)
