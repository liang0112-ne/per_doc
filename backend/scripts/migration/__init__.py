"""存量数据迁移子包。

模块划分：

- ``source``     源库读取（只读，不含字段映射）
- ``mapping``    字段映射规则（纯函数）
- ``html_text``  HTML → 纯文本降级（存量只有渲染结果时的兜底）
- ``attachments`` 附件物理文件迁移
- ``runner``     迁移编排与幂等控制
- ``report``     迁移报告
"""

from scripts.migration.report import MigrationReport, TableReport

__all__ = ["MigrationReport", "TableReport"]
