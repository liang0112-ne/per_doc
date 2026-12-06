"""Markdown 渲染器插槽。

用途：Markdown → HTML。

当前实现：
- ``markdown_it_renderer.MarkdownItRenderer``：markdown-it-py 版渲染器，
  支持标题锚点、任务列表、表格、代码高亮（Pygments）、数学公式标记与目录提取。

实现约定：
- 必须实现 ``base.MarkdownRenderer``：``meta`` + ``render()``
- 渲染失败抛 ``app.core.exceptions.RenderError``
- 在 ``app/plugins/__init__.py`` 的 ``register_all()`` 中注册
"""
