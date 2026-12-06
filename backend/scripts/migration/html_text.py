"""HTML → 纯文本降级工具。

存量系统的 ``md_documents.release`` 存的是渲染后的 HTML（blackfriday 输出），
而 per_doc 统一以「Markdown 源码 + 渲染 HTML」两列表达内容。

部分存量文档只有 ``release`` 没有 ``markdown``（源码丢失，只剩渲染结果）。
这些文档迁移时若直接丢弃 release，正文会变成空白；若把 HTML 当 Markdown 源码
存进去，per_doc 的渲染器会因 ``html=False`` 而把标签原样转义显示。

因此需要一个「HTML → 纯文本」的降级：至少保住正文文字，
再由 per_doc 的渲染器重新渲染成统一的 HTML。

本模块只依赖标准库 ``html.parser``，不引入第三方 HTML 解析依赖。
"""

from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser

# 存量正文外层的包裹 div，迁移时去掉
_WRAPPER_PATTERN = re.compile(
    r'<div[^>]*class="[^"]*whole-article-wrap[^"]*"[^>]*>|</div>\s*$',
    re.IGNORECASE,
)

# 块级标签：闭合时补一个换行，避免文字被粘成一坨
_BLOCK_TAGS = frozenset(
    {
        "p",
        "div",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "li",
        "ul",
        "ol",
        "br",
        "tr",
        "table",
        "blockquote",
        "pre",
    }
)


class _TextExtractor(HTMLParser):
    """把 HTML 抽取为纯文本，块级元素之间保留换行。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0
        self._skip_tags: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """开始标签。"""
        if tag in {"script", "style"}:
            self._skip_depth += 1
            self._skip_tags.append(tag)
            return
        if tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        """结束标签。"""
        if self._skip_depth and tag == self._skip_tags[-1]:
            self._skip_depth -= 1
            self._skip_tags.pop()
            return
        if tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        """文本节点。"""
        if self._skip_depth:
            return
        self._parts.append(data)

    def text(self) -> str:
        """返回抽取出的文本。"""
        return "".join(self._parts)


def strip_wiki_footer(html: str) -> str:
    """去掉存量正文底部的作者 / 时间信息块。

    存量渲染器会在正文末尾追加 ``<div class="wiki-bottom">``，
    内容是作者与更新时间。per_doc 的阅读页自行展示这些信息，
    保留会造成重复。
    """
    return re.sub(
        r'<div[^>]*class="[^"]*wiki-bottom[^"]*"[^>]*>.*?</div>',
        "",
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )


def html_to_text(html: str) -> str:
    """把 HTML 转为纯文本。

    Args:
        html: HTML 源码。

    Returns:
        纯文本；去除多余空行并去掉首尾空白。
    """
    if not html:
        return ""
    extractor = _TextExtractor()
    try:
        extractor.feed(html)
        extractor.close()
    except Exception:  # noqa: BLE001 - 存量 HTML 不保证合法，解析失败按原文处理
        return unescape(re.sub(r"<[^>]+>", " ", html)).strip()

    text = unescape(extractor.text())
    # 压缩连续空行，保留段落之间的单换行
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n\s*\n\s*", "\n", text)
    return text.strip()


def release_to_markdown(release: str | None) -> str:
    """把存量 ``release`` 字段降级为 Markdown 源码。

    处理步骤：
    1. 去掉外层 ``whole-article-wrap`` 包裹
    2. 去掉底部的作者 / 时间块
    3. 抽取纯文本

    Args:
        release: 存量渲染后的 HTML。

    Returns:
        降级后的 Markdown 源码；无有效内容时返回空串。
    """
    if not release:
        return ""
    body = release.strip()
    body = _WRAPPER_PATTERN.sub("", body)
    body = strip_wiki_footer(body)
    return html_to_text(body)
