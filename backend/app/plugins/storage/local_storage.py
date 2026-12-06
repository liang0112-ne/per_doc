"""本地文件系统存储后端。

实现 ``app.plugins.base.StorageBackend`` 契约（见 ``backend/rules/backend.mdc`` §13.2）。

安全约定：

- **物理文件名随机化**：落盘名用 ``uuid4`` 生成，原始文件名只保存在数据库，
  避免路径穿越、可执行文件名注入与同名覆盖
- **逻辑路径白名单**：命名空间（文档库标识）与原始名都不直接参与落盘，
  只有 ``[A-Za-z0-9_-]`` 的命名空间会被接受
- **根目录约束**：所有读写路径解析后必须仍位于存储根目录内，否则拒绝

本模块只关心「字节流的存取」，不感知数据库与 HTTP；
落库与权限判定由 ``app.services.attachment_service`` 负责。
"""

from __future__ import annotations

import logging
import re
import secrets
from pathlib import Path

from app.core.config import settings
from app.core.exceptions import StorageError
from app.plugins.base import PluginMeta

logger = logging.getLogger(__name__)

# 命名空间允许的字符集：文档库标识由 identifier 规则保证只含字母数字与短横线
_NAMESPACE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,100}$")

# 存储根目录名，插件注册名与之一致，便于按名取用
PLUGIN_NAME = "local-fs"


class LocalStorageBackend:
    """本地文件系统存储后端。"""

    meta = PluginMeta(
        name=PLUGIN_NAME,
        version="1.0.0",
        description="本地文件系统存储后端（默认实现）",
        capabilities=("local", "filesystem"),
    )

    def __init__(self, root: Path | None = None) -> None:
        """初始化存储后端。

        Args:
            root: 存储根目录；``None`` 时取配置中的 ``upload_dir``。
        """
        self._root = Path(root) if root is not None else settings.upload_path

    @property
    def root(self) -> Path:
        """存储根目录。"""
        return self._root

    def save(self, file_name: str, data: bytes) -> str:
        """保存文件并返回可访问的相对路径。

        Args:
            file_name: 逻辑文件名，可形如 ``"{命名空间}/{原始文件名}"``；
                原始文件名只用于取扩展名，不参与落盘。
            data: 文件内容。

        Returns:
            形如 ``"{命名空间}/{随机名}.ext"`` 的相对路径。

        Raises:
            StorageError: 命名空间非法或写入失败。
        """
        namespace, extension = self._split(file_name)
        stored_name = f"{secrets.token_hex(16)}{extension}"
        relative = f"{namespace}/{stored_name}" if namespace else stored_name

        target = self._resolve(relative)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        except OSError as exc:
            logger.exception("写入附件失败：%s", relative)
            raise StorageError("附件写入失败") from exc
        return relative

    def read(self, file_path: str) -> bytes:
        """读取文件内容。

        Args:
            file_path: ``save()`` 返回的相对路径。

        Returns:
            文件内容。

        Raises:
            StorageError: 文件不存在或读取失败。
        """
        target = self._resolve(file_path)
        try:
            return target.read_bytes()
        except FileNotFoundError as exc:
            raise StorageError("附件文件不存在") from exc
        except OSError as exc:
            logger.exception("读取附件失败：%s", file_path)
            raise StorageError("附件读取失败") from exc

    def delete(self, file_path: str) -> None:
        """删除文件；文件不存在时静默返回。

        Args:
            file_path: ``save()`` 返回的相对路径。

        Raises:
            StorageError: 删除失败。
        """
        target = self._resolve(file_path)
        try:
            target.unlink(missing_ok=True)
        except OSError as exc:
            logger.exception("删除附件失败：%s", file_path)
            raise StorageError("附件删除失败") from exc

    def exists(self, file_path: str) -> bool:
        """判断文件是否存在。

        Args:
            file_path: ``save()`` 返回的相对路径。

        Returns:
            文件存在返回 True。
        """
        try:
            return self._resolve(file_path).is_file()
        except StorageError:
            # 路径非法等同于「不存在」，不向上冒泡
            return False

    def absolute_path(self, file_path: str) -> Path:
        """返回相对路径对应的绝对路径，供下载接口使用。"""
        return self._resolve(file_path)

    def _split(self, file_name: str) -> tuple[str, str]:
        """拆解逻辑文件名，返回「安全的命名空间」与「小写扩展名」。"""
        namespace = ""
        base = file_name.replace("\\", "/").split("/")[-1]
        parts = [part for part in file_name.replace("\\", "/").split("/") if part]
        if len(parts) >= 2:
            namespace = parts[0]

        if namespace and not _NAMESPACE_PATTERN.match(namespace):
            # 命名空间来自文档库标识，非法说明数据被篡改，直接拒绝而非静默降级
            raise StorageError("附件存储路径非法")

        extension = Path(base).suffix.lower()
        if len(extension) > 20 or not re.fullmatch(r"\.[A-Za-z0-9]+", extension):
            # 只保留「.后缀字母数字」形态，特殊字符或超长后缀一律丢弃，
            # 避免落盘文件名里出现空格、分号等易引发解析歧义的字符
            extension = ""
        return namespace, extension

    def _resolve(self, file_path: str) -> Path:
        """把相对路径解析为绝对路径，并确保不越出存储根目录。

        Raises:
            StorageError: 路径非法或越界。
        """
        if not file_path or file_path.startswith("/") or ".." in Path(file_path).parts:
            raise StorageError("附件存储路径非法")
        target = (self._root / file_path).resolve()
        root = self._root.resolve()
        if not target.is_relative_to(root):
            raise StorageError("附件存储路径非法")
        return target
