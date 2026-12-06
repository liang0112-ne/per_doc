"""Markdown 渲染器插件实现（基于 markdown-it-py）。

对应插槽 ``plugins.base.MarkdownRenderer``，把 Markdown 源码渲染为 HTML。

实现要点：
- 使用 ``gfm-like`` 预设，覆盖 GitHub 风格的表格、删除线、自动链接
- 关闭 ``html`` 选项，Markdown 中的原始 HTML 会被转义，避免存储型 XSS
- 关闭 ``linkify``，避免依赖 ``linkify-it-py`` 这个可选包
- ``anchors_plugin`` 为标题生成锚点 id，供右侧目录（TOC）与锚点跳转使用
- ``tasklists_plugin`` 支持 ``- [ ]`` 任务列表
- ``dollarmath_plugin`` 输出 ``.math.inline`` / ``.math.block`` 标记，
  交由前端 KaTeX 完成公式排版（后端不引入 KaTeX 运行时）
- 代码块走 Pygments 高亮，输出 ``language-xxx`` class，前端可继续套用高亮主题

插件失败必须抛 ``app.core.exceptions.RenderError``，不裸抛 Exception（规则 §13.4）。
"""

from __future__ import annotations

import html
import urllib.parse
from typing import Any

from markdown_it import MarkdownIt
from mdit_py_plugins.anchors import anchors_plugin
from mdit_py_plugins.anchors.index import slugify as anchor_slugify
from mdit_py_plugins.dollarmath import dollarmath_plugin
from mdit_py_plugins.tasklists import tasklists_plugin
from pygments import highlight as pygments_highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import TextLexer, get_lexer_by_name
from pygments.util import ClassNotFound

from app.core.exceptions import RenderError
from app.plugins.base import PluginMeta

# 目录（TOC）最多收录的标题层级，超过该层级的标题不进入目录
DEFAULT_TOC_MAX_LEVEL = 3


class MarkdownItRenderer:
    """markdown-it 渲染器。"""

    meta = PluginMeta(
        name="markdown-it",
        version="1.0.0",
        description="markdown-it-py 渲染 Markdown 为 HTML，支持锚点、任务列表、表格、代码高亮与数学公式",
        capabilities=("markdown", "toc", "highlight", "math"),
    )

    def __init__(self) -> None:
        """构建 markdown-it 实例。"""
        self._md = _build_markdown_it()

    def render(self, markdown: str, options: dict[str, Any] | None = None) -> str:
        """把 Markdown 渲染为 HTML。

        Args:
            markdown: Markdown 源码；为空时返回空字符串。
            options: 渲染选项。
                - ``toc``: 为 ``True`` 时在正文前插入目录（HTML ``nav`` 结构）。
                - ``toc_max_level``: 目录收录的最大标题层级，默认 3。
                - ``highlight``: 为 ``False`` 时关闭代码高亮，仅输出纯代码块。

        Returns:
            渲染后的 HTML 片段。

        Raises:
            RenderError: 渲染过程出错。
        """
        if not markdown or not markdown.strip():
            return ""
        opts = options or {}
        # 单次渲染的开关通过 env 传给渲染规则，避免污染 markdown-it 的全局配置
        env: dict[str, Any] = {"highlight": opts.get("highlight", True)}
        try:
            rendered = self._md.render(markdown, env)
        except Exception as exc:  # noqa: BLE001 - 插件边界必须收敛为业务异常
            raise RenderError("Markdown 渲染失败", detail=str(exc)) from exc

        if opts.get("toc"):
            items = self.render_toc(markdown)
            max_level = int(opts.get("toc_max_level", DEFAULT_TOC_MAX_LEVEL))
            toc_html = _render_toc_html(items, max_level)
            if toc_html:
                rendered = toc_html + rendered
        return rendered

    def render_toc(self, markdown: str) -> list[dict[str, Any]]:
        """提取标题目录。

        与 ``render`` 使用同一套锚点 slug 规则，因此目录项的 ``id``
        与正文标题的 ``id`` 一一对应，可直接用于锚点跳转。

        Args:
            markdown: Markdown 源码。

        Returns:
            目录项列表，每项形如 ``{"level": 2, "text": "标题", "id": "标题"}``。

        Raises:
            RenderError: 解析过程出错。
        """
        if not markdown or not markdown.strip():
            return []
        try:
            tokens = self._md.parse(markdown)
        except Exception as exc:  # noqa: BLE001 - 插件边界必须收敛为业务异常
            raise RenderError("Markdown 目录解析失败", detail=str(exc)) from exc

        items: list[dict[str, Any]] = []
        for index, token in enumerate(tokens):
            if token.type != "heading_open":
                continue
            inline = tokens[index + 1] if index + 1 < len(tokens) else None
            text = _inline_text(inline)
            if not text:
                continue
            identifier = token.attrGet("id") or anchor_slugify(text)
            items.append({"level": int(token.tag[1:]), "text": text, "id": identifier})
        return items


def _build_markdown_it() -> MarkdownIt:
    """构建并配置 markdown-it 实例。"""
    md = MarkdownIt("gfm-like", {"html": False, "linkify": False, "typographer": False})
    # 标题锚点：阅读页需要锚点跳转与右侧目录
    anchors_plugin(md, min_level=1, max_level=6)
    # 任务列表
    tasklists_plugin(md, enabled=True)
    # 数学公式：仅输出标记，由前端 KaTeX 排版
    dollarmath_plugin(md)
    # 代码块高亮：覆盖 fence 渲染规则
    md.add_render_rule("fence", _render_fence)
    return md


def _render_fence(
    self: Any, tokens: list[Any], index: int, options: dict[str, Any], env: dict[str, Any]
) -> str:
    """渲染代码块，交给 Pygments 做语法高亮。

    ``markdown-it`` 通过 ``add_render_rule`` 绑定该函数到 renderer 实例，
    因此首参是渲染器自身，调用方 ``renderer`` 不直接引用本函数。

    Args:
        self: markdown-it 渲染器实例（绑定传入，无需使用）。
        tokens: token 列表。
        index: 当前 fence token 的位置。
        options: 渲染选项（此处不用）。
        env: 渲染环境（此处不用）。

    Returns:
        ``<pre><code>`` 结构的 HTML。
    """
    token = tokens[index]
    info = token.info.strip()
    language = info.split()[0] if info else ""
    css_class = f"language-{language}" if language else ""
    if not env.get("highlight", True):
        # 关闭高亮时仍需转义内容，避免原始 HTML 注入
        escaped = html.escape(token.content)
        return f'<pre class="per-doc-code"><code class="{css_class}">{escaped}</code></pre>\n'
    highlighted = _highlight_code(token.content, language)
    return f'<pre class="per-doc-code"><code class="{css_class}">{highlighted}</code></pre>\n'


def _highlight_code(code: str, language: str) -> str:
    """用 Pygments 高亮代码；未知语言退化为纯文本。

    Args:
        code: 代码原文。
        language: 语言标识，可为空。

    Returns:
        已转义并带高亮 span 的 HTML 片段。
    """
    lexer = TextLexer()
    if language:
        try:
            lexer = get_lexer_by_name(language, stripall=False)
        except ClassNotFound:
            # 未知语言不做猜测，直接按纯文本处理
            lexer = TextLexer()
    formatter = HtmlFormatter(nowrap=True)
    return pygments_highlight(code, lexer, formatter).rstrip("\n")


def _inline_text(token: Any) -> str:
    """从 inline token 中提取纯文本。

    Args:
        token: inline token，可为 ``None``。

    Returns:
        去掉标记的纯文本；无内容时返回空字符串。
    """
    if token is None or not token.children:
        return ""
    parts: list[str] = []
    for child in token.children:
        if child.type in ("text", "code_inline"):
            parts.append(child.content)
        elif child.type == "image":
            parts.append(child.content or "")
    return "".join(parts).strip()


def _slugify(text: str) -> str:
    """生成标题锚点 id。

    与 ``anchors_plugin`` 的默认 slug 规则保持一致（保留中文，小写，空格转短横线），
    仅在 token 上缺少 id 时作为兜底使用。

    Args:
        text: 标题文本。

    Returns:
        锚点 id。
    """
    return anchor_slugify(text)


def _render_toc_html(items: list[dict[str, Any]], max_level: int) -> str:
    """把目录项渲染为嵌套 ``<ul>`` 结构。

    层级关系由标题的 level 推导：level 变深时开新 ``<ul>``，
    变浅时关闭对应的 ``<ul>``，与正文标题层级一一对应。

    Args:
        items: 目录项列表。
        max_level: 收录的最大标题层级。

    Returns:
        ``<nav>`` 结构的 HTML；无有效目录项时返回空字符串。
    """
    filtered = [item for item in items if int(item["level"]) <= max_level]
    if not filtered:
        return ""

    parts: list[str] = ['<nav class="doc-toc">']
    # 记录当前打开的 <ul> 层级，用于判断何时需要开合嵌套列表
    open_levels: list[int] = []
    for item in filtered:
        level = int(item["level"])
        while open_levels and open_levels[-1] > level:
            open_levels.pop()
            parts.append("</li></ul>")
        if not open_levels or open_levels[-1] < level:
            parts.append("<ul>")
            open_levels.append(level)
        else:
            parts.append("</li>")
        text = html.escape(str(item["text"]))
        # 锚点 href 用与 markdown-it 内部链接一致的百分号编码，
        # 否则中文标题在浏览器端会与正文 id 匹配不上
        href = urllib.parse.quote(f"#{item['id']}", safe="#")
        parts.append(f'<li><a href="{href}">{text}</a>')
    while open_levels:
        open_levels.pop()
        parts.append("</li></ul>")
    parts.append("</nav>\n")
    return "".join(parts)
