"""渲染服务单元测试（B8 service 层）。

覆盖：
- 通过注册表获取渲染器（不 import 具体实现）
- 空输入处理
- 无渲染器时的降级行为
- 渲染写回 content 与版本号策略
- 目录提取
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, RenderError
from app.core.security import hash_password
from app.models.document import Document
from app.models.member import Member
from app.models.space import Space
from app.plugins import registry
from app.plugins.base import PluginMeta
from app.services import render_service


@pytest.fixture()
def operator(session: Session) -> Member:
    """操作者。"""
    member = Member(
        account="renderer",
        real_name="渲染者",
        password=hash_password("renderer123"),
        status=0,
    )
    session.add(member)
    session.commit()
    session.refresh(member)
    return member


@pytest.fixture()
def space(session: Session, operator: Member) -> Space:
    """一个已建好根节点的文档库。"""
    item = Space(
        space_name="接口文档",
        identify="api-docs",
        member_id=operator.member_id,
    )
    session.add(item)
    session.flush()
    root = Document(
        document_name="root",
        identify="root",
        space_id=item.space_id,
        parent_id=0,
        order_sort=0,
        markdown="",
        content="",
        member_id=operator.member_id,
        is_open=1,
    )
    session.add(root)
    session.commit()
    session.refresh(item)
    return item


@pytest.fixture()
def document(session: Session, space: Space, operator: Member) -> Document:
    """一篇带 Markdown 的文档。"""
    doc = Document(
        document_name="用户登录",
        identify="user-login",
        space_id=space.space_id,
        parent_id=0,
        order_sort=1,
        markdown="# 用户登录\n\n正文",
        content="",
        member_id=operator.member_id,
    )
    session.add(doc)
    session.commit()
    session.refresh(doc)
    return doc


class TestRenderMarkdown:
    """渲染 Markdown。"""

    def test_render(self) -> None:
        html = render_service.render_markdown("# 标题")
        assert html == '<h1 id="标题">标题</h1>\n'

    def test_render_empty(self) -> None:
        assert render_service.render_markdown("") == ""
        assert render_service.render_markdown(None) == ""
        assert render_service.render_markdown("   ") == ""

    def test_render_without_renderer(self) -> None:
        """注册表没有渲染器时抛业务异常，不返回空串掩盖问题。"""
        registry.clear_all()
        try:
            with pytest.raises(RenderError):
                render_service.render_markdown("# 标题")
        finally:
            from app.plugins import register_all

            register_all()

    def test_render_options_passed_through(self) -> None:
        html = render_service.render_markdown("# 一\n\n## 二", {"toc": True})
        assert html.startswith('<nav class="doc-toc">')


class TestRenderToc:
    """目录提取。"""

    def test_toc(self) -> None:
        items = render_service.render_toc("# 一\n\n## 二")
        assert [item["level"] for item in items] == [1, 2]
        assert items[0]["id"] == "一"

    def test_toc_empty(self) -> None:
        assert render_service.render_toc("") == []
        assert render_service.render_toc(None) == []

    def test_toc_without_renderer(self) -> None:
        registry.clear_all()
        try:
            assert render_service.render_toc("# 标题") == []
        finally:
            from app.plugins import register_all

            register_all()

    def test_toc_renderer_without_toc_support(self) -> None:
        """插件只实现 render 时目录降级为空列表，不抛异常。"""

        class RenderOnly:
            meta = PluginMeta(name="render-only")

            def render(self, markdown: str, options: dict[str, Any] | None = None) -> str:
                return "<p>x</p>"

        registry.clear_all()
        registry.register_renderer("render-only", RenderOnly)
        try:
            assert render_service.render_toc("# 标题") == []
        finally:
            registry.clear_all()
            from app.plugins import register_all

            register_all()


class TestRenderDocument:
    """渲染写回。"""

    def test_render_document_writes_content(self, session: Session, document: Document) -> None:
        rendered = render_service.render_document(session, document)
        assert '<h1 id="用户登录">用户登录</h1>' in rendered.content

    def test_render_document_keeps_version(self, session: Session, document: Document) -> None:
        """重新渲染不改变内容，版本号不应递增，避免前端无谓的 409 冲突。"""
        before = document.version
        rendered = render_service.render_document(session, document)
        assert rendered.version == before


class TestPublishDocument:
    """重新渲染并发布。"""

    def test_publish(self, session: Session, space: Space, document: Document) -> None:
        document.content = "过期内容"
        session.commit()

        published = render_service.publish_document(session, space.space_id, document.document_id)
        assert "过期内容" not in (published.content or "")
        assert '<h1 id="用户登录">用户登录</h1>' in (published.content or "")

    def test_publish_not_found(self, session: Session, space: Space) -> None:
        with pytest.raises(NotFoundError):
            render_service.publish_document(session, space.space_id, 99999)

    def test_publish_other_space_rejected(
        self, session: Session, space: Space, operator: Member, document: Document
    ) -> None:
        other = Space(space_name="别的库", identify="other", member_id=operator.member_id)
        session.add(other)
        session.commit()
        with pytest.raises(NotFoundError):
            render_service.publish_document(session, other.space_id, document.document_id)


class TestNoConcreteImport:
    """规则 §13.4：service 不得直接 import 具体插件实现。"""

    def test_render_service_uses_registry_only(self) -> None:
        from pathlib import Path

        path = Path(__file__).resolve().parent.parent / "app" / "services" / "render_service.py"
        content = path.read_text(encoding="utf-8")
        assert "app.plugins.renderer" not in content
        assert "MarkdownItRenderer" not in content
