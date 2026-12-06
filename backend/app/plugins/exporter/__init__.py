"""文档导出器插槽。

用途：文档导出为 PDF 等外部格式。

实现约定：
- 必须实现 ``base.DocumentExporter``：``meta`` + ``supported_formats()`` + ``export()``
- 导出失败抛 ``app.core.exceptions.ExportError``
- 在 ``app/plugins/__init__.py`` 的 ``register_all()`` 中注册

当前实现：
- ``pdf_exporter.py``：xhtml2pdf 版 HTML → PDF（B12 落位），
  负责排版样式与中文字体嵌入；Markdown 渲染复用核心渲染服务，不重复实现。
"""
