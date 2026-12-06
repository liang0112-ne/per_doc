"""存量附件的物理文件迁移。

存量的附件落盘结构是 ``uploads/{文档库标识}/{images|videos|files}/{文件名}``，
per_doc 的存储后端统一为 ``uploads/{文档库标识}/{随机名}.{后缀}``。

因此迁移需要做两件事：

1. 把物理文件复制到新目录（并用随机名重命名，避免同名覆盖与路径穿越）
2. 重写数据库里的 ``file_path``（相对路径）与 ``http_path``（下载接口）

物理文件的复制通过存储后端完成，**不直接写磁盘**，这样迁移脚本与
运行时上传走同一条落盘路径，后续换成对象存储时迁移逻辑无需改动。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from app.plugins import registry

logger = logging.getLogger(__name__)

# 存量附件路径中的目录分隔符，统一按 ``/`` 处理
_LEGACY_SEPARATOR = "\\"


@dataclass
class FileCopyResult:
    """一次物理文件复制的结果。"""

    relative_path: str | None
    size: int = 0
    error: str | None = None

    @property
    def succeeded(self) -> bool:
        """是否复制成功。"""
        return self.relative_path is not None and self.error is None


def normalize_legacy_path(file_path: str) -> str:
    """把存量附件路径规范化为「相对工作目录」的 POSIX 风格路径。

    存量 ``file_path`` 形如 ``/uploads/{identify}/images/xxx.png``
    （``strings.TrimPrefix(filePath, conf.WorkingDirectory`` 的结果，
    Windows 上也可能残留反斜杠）。

    Args:
        file_path: 存量路径。

    Returns:
        形如 ``uploads/{identify}/images/xxx.png`` 的相对路径。
    """
    normalized = (file_path or "").replace(_LEGACY_SEPARATOR, "/").strip()
    while normalized.startswith("/"):
        normalized = normalized[1:]
    return normalized


def resolve_legacy_file(legacy_root: Path, file_path: str) -> Path | None:
    """把存量相对路径解析为源端绝对路径。

    Args:
        legacy_root: 存量系统的工作目录（含 ``uploads`` 子目录）。
        file_path: 存量附件相对路径。

    Returns:
        存在的绝对路径；文件不存在或越界时返回 ``None``。
    """
    relative = normalize_legacy_path(file_path)
    if not relative:
        return None
    candidate = (legacy_root / relative).resolve()
    root = legacy_root.resolve()
    # 存量库中的路径若被篡改指向工作目录之外，直接拒绝
    if not candidate.is_relative_to(root):
        logger.warning("存量附件路径越界，已跳过：%s", file_path)
        return None
    if not candidate.is_file():
        return None
    return candidate


def copy_attachment_file(
    legacy_root: Path,
    file_path: str,
    namespace: str,
) -> FileCopyResult:
    """把一个存量附件文件复制到新的存储目录。

    Args:
        legacy_root: 存量系统的工作目录。
        file_path: 存量附件相对路径。
        namespace: 目标命名空间（文档库标识）。

    Returns:
        复制结果；失败时 ``error`` 给出原因。
    """
    source = resolve_legacy_file(legacy_root, file_path)
    if source is None:
        return FileCopyResult(relative_path=None, error=f"源文件不存在：{file_path}")

    backend = registry.get_default_storage()
    if backend is None:
        return FileCopyResult(relative_path=None, error="存储后端未就绪")

    try:
        data = source.read_bytes()
    except OSError as exc:
        logger.exception("读取存量附件失败：%s", source)
        return FileCopyResult(relative_path=None, error=f"读取失败：{exc}")

    try:
        relative = backend.save(f"{namespace}/{source.name}", data)
    except Exception as exc:  # noqa: BLE001 - 存储后端异常统一降级为失败结果
        logger.exception("写入存量附件失败：%s", source)
        return FileCopyResult(relative_path=None, error=f"写入失败：{exc}")

    return FileCopyResult(relative_path=relative, size=len(data))
