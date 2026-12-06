"""存量数据迁移报告。

记录每张表的「导入 / 跳过 / 失败」条数与明细，作为迁移的可核对凭据。

设计要点：

1. **报告与迁移过程解耦**：迁移函数只往报告里追加结果，不直接打印，
   便于测试断言，也便于脚本以 JSON 形式落盘。
2. **跳过与失败必须分开**：跳过是「预期内的不处理」（如已存在、非本地认证），
   失败是「处理了但出错」（如唯一约束冲突）。混在一起会掩盖真实问题。
3. **明细有上限**：大量重复的失败原因会淹没报告本身，只保留前若干条，
   其余按计数汇总。
"""

from __future__ import annotations

from dataclasses import dataclass, field

# 单表最多保留的明细条数
MAX_DETAILS = 50


@dataclass
class TableReport:
    """单张表的迁移结果。"""

    table: str
    imported: int = 0
    skipped: int = 0
    failed: int = 0
    details: list[str] = field(default_factory=list)
    truncated_details: int = 0

    def mark_imported(self, detail: str | None = None) -> None:
        """记录一条成功导入。"""
        self.imported += 1
        if detail:
            self._append_detail(f"导入：{detail}")

    def mark_skipped(self, detail: str) -> None:
        """记录一条预期内的跳过。"""
        self.skipped += 1
        self._append_detail(f"跳过：{detail}")

    def mark_failed(self, detail: str) -> None:
        """记录一条失败。"""
        self.failed += 1
        self._append_detail(f"失败：{detail}")

    def note(self, detail: str) -> None:
        """记录一条说明（不计入任何计数）。"""
        self._append_detail(detail)

    def to_dict(self) -> dict[str, object]:
        """转换为可 JSON 序列化的结构。"""
        return {
            "table": self.table,
            "imported": self.imported,
            "skipped": self.skipped,
            "failed": self.failed,
            "details": list(self.details),
            "truncated_details": self.truncated_details,
        }

    def _append_detail(self, detail: str) -> None:
        """追加明细，超过上限时只计数不保存。"""
        if len(self.details) < MAX_DETAILS:
            self.details.append(detail)
        else:
            self.truncated_details += 1


@dataclass
class MigrationReport:
    """一次迁移的完整报告。"""

    tables: dict[str, TableReport] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def table(self, name: str) -> TableReport:
        """取（必要时创建）某张表的报告。"""
        report = self.tables.get(name)
        if report is None:
            report = TableReport(table=name)
            self.tables[name] = report
        return report

    def warn(self, message: str) -> None:
        """记录一条全局警告。"""
        self.warnings.append(message)

    def note(self, message: str) -> None:
        """记录一条全局说明（不计入任何计数）。"""
        self.notes.append(message)

    @property
    def total_imported(self) -> int:
        """全部表的导入总条数。"""
        return sum(item.imported for item in self.tables.values())

    @property
    def total_skipped(self) -> int:
        """全部表的跳过总条数。"""
        return sum(item.skipped for item in self.tables.values())

    @property
    def total_failed(self) -> int:
        """全部表的失败总条数。"""
        return sum(item.failed for item in self.tables.values())

    def to_dict(self) -> dict[str, object]:
        """转换为可 JSON 序列化的结构。"""
        return {
            "summary": {
                "imported": self.total_imported,
                "skipped": self.total_skipped,
                "failed": self.total_failed,
            },
            "tables": {name: item.to_dict() for name, item in self.tables.items()},
            "warnings": list(self.warnings),
            "notes": list(self.notes),
        }

    def format_text(self) -> str:
        """渲染为可读文本，供命令行输出。"""
        lines = ["", "=" * 64, "存量数据迁移报告", "=" * 64]
        header = f"{'数据表':<24}{'导入':>8}{'跳过':>8}{'失败':>8}"
        lines.append(header)
        lines.append("-" * 64)
        for name, item in self.tables.items():
            lines.append(f"{name:<24}{item.imported:>8}{item.skipped:>8}{item.failed:>8}")
        lines.append("-" * 64)
        lines.append(
            f"{'合计':<24}{self.total_imported:>8}{self.total_skipped:>8}{self.total_failed:>8}"
        )

        for name, item in self.tables.items():
            if not item.details and not item.truncated_details:
                continue
            lines.append("")
            lines.append(f"[{name}] 明细")
            for detail in item.details:
                lines.append(f"  - {detail}")
            if item.truncated_details:
                lines.append(f"  - （另有 {item.truncated_details} 条明细未展示）")

        if self.notes:
            lines.append("")
            lines.append("说明")
            for message in self.notes:
                lines.append(f"  - {message}")

        if self.warnings:
            lines.append("")
            lines.append("警告")
            for message in self.warnings:
                lines.append(f"  - {message}")
        lines.append("")
        return "\n".join(lines)
