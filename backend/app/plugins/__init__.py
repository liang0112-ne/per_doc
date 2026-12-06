"""后端插件包。

``base.py`` 是所有插件 Protocol 的唯一契约来源，``registry.py`` 是唯一注册入口。
具体插件实现放在 ``parser/ indexer/ agent/ tool/ renderer/ exporter/ storage/`` 子目录。

新增插件的五步（见 ``backend/rules/backend.mdc`` §13.5）：

1. 在 ``base.py`` 定义 Protocol（若已有则跳过）
2. 在对应子目录新建实现文件
3. 在本文件的 ``register_all()`` 中注册
4. 在对应子目录的 ``tests/`` 写单测
5. 跑通测试后，才在 service 中通过 registry 调用
"""

from app.plugins import base, registry
from app.plugins.base import (
    AgentTool,
    DocumentAgent,
    DocumentExporter,
    DocumentParser,
    MarkdownRenderer,
    PluginMeta,
    StorageBackend,
    VectorIndexer,
)
from app.plugins.exporter.pdf_exporter import PdfExporter
from app.plugins.renderer.markdown_it_renderer import MarkdownItRenderer
from app.plugins.storage.local_storage import LocalStorageBackend

__all__ = [
    "AgentTool",
    "DocumentAgent",
    "DocumentExporter",
    "DocumentParser",
    "MarkdownRenderer",
    "PluginMeta",
    "StorageBackend",
    "VectorIndexer",
    "base",
    "register_all",
    "registry",
]


def register_all() -> None:
    """注册全部内置插件。

    启动时调用一次。当前已落位的插件：

    - 渲染器（B8）：markdown-it-py 版 Markdown → HTML
    - 存储后端（B11）：本地文件系统版附件存储
    - 导出器（B12）：xhtml2pdf 版 HTML → PDF

    规则约束：插件实现之间禁止互相 import，只能通过 ``base.py`` 的 Protocol 交互；
    核心服务禁止直接 import 具体实现，必须走 ``registry``。
    """
    if not registry.has_renderer("markdown-it"):
        # 幂等注册：应用启动与测试夹具都可能调用本函数
        registry.register_renderer("markdown-it", MarkdownItRenderer)
    if not registry.has_storage(LocalStorageBackend.meta.name):
        registry.register_storage(LocalStorageBackend.meta.name, LocalStorageBackend)
    if not registry.has_exporter(PdfExporter.meta.name):
        registry.register_exporter(PdfExporter.meta.name, PdfExporter)
