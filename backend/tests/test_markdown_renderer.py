"""B8 渲染器插件单测。

覆盖：
- Markdown → HTML 的基本渲染（标题、段落、列表、表格、代码块）
- 安全：原始 HTML 被转义（防存储型 XSS）
- 标题锚点与目录提取的一致性
- 任务列表、数学公式标记
- 代码高亮与未知语言降级
- 空输入与异常输入
"""

from __future__ import annotations

import pytest

from app.core.exceptions import RenderError
from app.plugins.base import MarkdownRenderer
from app.plugins.renderer.markdown_it_renderer import MarkdownItRenderer


@pytest.fixture()
def renderer() -> MarkdownItRenderer:
    """渲染器实例。"""
    return MarkdownItRenderer()


class TestMeta:
    """插件元信息。"""

    def test_meta(self, renderer: MarkdownItRenderer) -> None:
        assert renderer.meta.name == "markdown-it"
        assert renderer.meta.version
        assert renderer.meta.description

    def test_satisfies_protocol(self, renderer: MarkdownItRenderer) -> None:
        assert isinstance(renderer, MarkdownRenderer)


class TestBasicRender:
    """基本渲染。"""

    def test_heading(self, renderer: MarkdownItRenderer) -> None:
        assert renderer.render("# 标题") == '<h1 id="标题">标题</h1>\n'

    def test_paragraph(self, renderer: MarkdownItRenderer) -> None:
        assert renderer.render("普通文本") == "<p>普通文本</p>\n"

    def test_bold_and_italic(self, renderer: MarkdownItRenderer) -> None:
        assert renderer.render("**粗** *斜*") == "<p><strong>粗</strong> <em>斜</em></p>\n"

    def test_unordered_list(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("- 一\n- 二")
        assert "<ul>" in html
        assert "<li>一</li>" in html

    def test_ordered_list(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("1. 一\n2. 二")
        assert "<ol>" in html

    def test_table(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("| a | b |\n|---|---|\n| 1 | 2 |")
        assert "<table>" in html
        assert "<th>a</th>" in html
        assert "<td>2</td>" in html

    def test_strikethrough(self, renderer: MarkdownItRenderer) -> None:
        assert "<s>删</s>" in renderer.render("~~删~~")

    def test_link(self, renderer: MarkdownItRenderer) -> None:
        assert '<a href="https://example.com">链接</a>' in renderer.render(
            "[链接](https://example.com)"
        )


class TestEmptyInput:
    """空输入。"""

    def test_empty_string(self, renderer: MarkdownItRenderer) -> None:
        assert renderer.render("") == ""

    def test_whitespace_only(self, renderer: MarkdownItRenderer) -> None:
        assert renderer.render("   \n\t  ") == ""

    def test_none_like_input(self, renderer: MarkdownItRenderer) -> None:
        # 插件契约要求 str，这里只验证空白场景不报错
        assert renderer.render(" ") == ""


class TestSecurity:
    """安全：原始 HTML 必须被转义，避免存储型 XSS。"""

    def test_script_tag_escaped(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("<script>alert(1)</script>")
        assert "<script>" not in html
        assert "&lt;script&gt;" in html

    def test_img_onerror_escaped(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render('<img src=x onerror="alert(1)">')
        assert "<img" not in html
        assert "&lt;img" in html

    def test_javascript_link_not_rendered_as_link(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("[点我](javascript:alert(1))")
        assert 'href="javascript:' not in html


class TestAnchors:
    """标题锚点。"""

    def test_heading_has_id(self, renderer: MarkdownItRenderer) -> None:
        assert 'id="标题"' in renderer.render("# 标题")

    def test_duplicate_heading_gets_unique_id(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("# 标题\n\n# 标题")
        assert 'id="标题"' in html
        assert 'id="标题-1"' in html

    def test_anchor_slash_removed(self, renderer: MarkdownItRenderer) -> None:
        # 与 anchors_plugin 的 slug 规则一致：非单词字符被剔除，不转为短横线
        assert 'id="ab"' in renderer.render("# A/B")


class TestToc:
    """目录提取。"""

    def test_toc_levels(self, renderer: MarkdownItRenderer) -> None:
        items = renderer.render_toc("# 一\n\n## 二\n\n### 三")
        assert [item["level"] for item in items] == [1, 2, 3]
        assert [item["text"] for item in items] == ["一", "二", "三"]

    def test_toc_ids_match_headings(self, renderer: MarkdownItRenderer) -> None:
        markdown = "# 一\n\n## 二"
        html = renderer.render(markdown)
        for item in renderer.render_toc(markdown):
            assert f'id="{item["id"]}"' in html

    def test_toc_skips_inline_markup(self, renderer: MarkdownItRenderer) -> None:
        items = renderer.render_toc("## 带 *强调* 的标题")
        assert items[0]["text"] == "带 强调 的标题"

    def test_toc_empty(self, renderer: MarkdownItRenderer) -> None:
        assert renderer.render_toc("") == []
        assert renderer.render_toc("没有标题") == []

    def test_render_with_toc_option(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("# 一\n\n## 二", {"toc": True})
        assert html.startswith('<nav class="doc-toc">')
        assert '<a href="#%E4%B8%80">一</a>' in html

    def test_render_with_toc_max_level(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("# 一\n\n### 三", {"toc": True, "toc_max_level": 1})
        nav = html.split("</nav>")[0]
        assert "一" in nav
        # 超出收录层级的标题不出现在目录中（正文仍然保留）
        assert "三" not in nav


class TestTaskList:
    """任务列表。"""

    def test_task_list_checkbox(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("- [x] 完成\n- [ ] 未完成")
        assert 'type="checkbox"' in html
        assert "checked" in html


class TestMath:
    """数学公式：后端只输出标记，由前端 KaTeX 排版。"""

    def test_inline_math(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("公式 $x^2$")
        assert 'class="math inline"' in html

    def test_block_math(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("$$\na = b\n$$")
        assert 'class="math block"' in html


class TestCodeBlock:
    """代码块。"""

    def test_fence_has_language_class(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("```python\nx = 1\n```")
        assert '<code class="language-python">' in html
        assert "per-doc-code" in html

    def test_fence_is_highlighted(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("```python\ndef f():\n    return 1\n```")
        assert '<span class="k">def</span>' in html

    def test_unknown_language_falls_back_to_text(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("```nosuchlang\nx = 1\n```")
        assert '<code class="language-nosuchlang">' in html
        # 未知语言不猜测语法，按纯文本输出
        assert '<span class="k">' not in html

    def test_fence_without_language(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("```\nplain\n```")
        assert "<pre" in html
        assert "plain" in html

    def test_inline_code(self, renderer: MarkdownItRenderer) -> None:
        assert "<code>x</code>" in renderer.render("`x`")

    def test_highlight_can_be_disabled(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("```python\ndef f():\n    pass\n```", {"highlight": False})
        assert '<span class="k">' not in html
        assert "def f():" in html

    def test_highlight_disabled_still_escapes_html(self, renderer: MarkdownItRenderer) -> None:
        html = renderer.render("```\n<script>alert(1)</script>\n```", {"highlight": False})
        assert "<script>" not in html
        assert "&lt;script&gt;" in html


class TestErrorHandling:
    """异常收敛。"""

    def test_render_error_is_business_error(self, renderer: MarkdownItRenderer) -> None:
        class Boom:
            def __getattr__(self, name: str) -> None:
                raise RuntimeError("boom")

        # 用不可渲染对象替换内部实例，验证异常被收敛为 RenderError
        renderer._md = Boom()  # type: ignore[assignment]
        with pytest.raises(RenderError):
            renderer.render("# 标题")

    def test_toc_error_is_business_error(self, renderer: MarkdownItRenderer) -> None:
        class Boom:
            def __getattr__(self, name: str) -> None:
                raise RuntimeError("boom")

        renderer._md = Boom()  # type: ignore[assignment]
        with pytest.raises(RenderError):
            renderer.render_toc("# 标题")


class TestNoReverseImport:
    """插件不得反向依赖核心层（规则 §13.4）。"""

    def test_plugin_does_not_import_services(self) -> None:
        from pathlib import Path

        path = Path(__file__).resolve().parent.parent / "app" / "plugins" / "renderer"
        for source in path.glob("*.py"):
            content = source.read_text(encoding="utf-8")
            assert "app.services" not in content, source.name
            assert "app.api" not in content, source.name
