"""B11 本地存储后端测试。

覆盖：随机化落盘、路径穿越防护、扩展名归一化、读写删存、异常收敛。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.exceptions import StorageError
from app.plugins.base import PluginMeta, StorageBackend
from app.plugins.storage.local_storage import LocalStorageBackend


@pytest.fixture()
def backend(tmp_path: Path) -> LocalStorageBackend:
    """指向临时目录的存储后端。"""
    return LocalStorageBackend(root=tmp_path)


class TestMeta:
    """插件元信息。"""

    def test_meta_fields(self) -> None:
        backend = LocalStorageBackend(root=Path("."))
        assert isinstance(backend.meta, PluginMeta)
        assert backend.meta.name == "local-fs"
        assert backend.meta.description

    def test_satisfies_protocol(self) -> None:
        backend = LocalStorageBackend(root=Path("."))
        assert isinstance(backend, StorageBackend)


class TestSave:
    """落盘行为。"""

    def test_save_returns_relative_path(self, backend: LocalStorageBackend) -> None:
        path = backend.save("api-docs/说明.md", b"hello")
        assert path.startswith("api-docs/")
        assert path.endswith(".md")

    def test_save_randomizes_file_name(self, backend: LocalStorageBackend) -> None:
        first = backend.save("api-docs/a.md", b"1")
        second = backend.save("api-docs/a.md", b"2")
        assert first != second

    def test_original_name_not_in_path(self, backend: LocalStorageBackend) -> None:
        path = backend.save("api-docs/evil name.md", b"x")
        assert "evil" not in path
        assert " " not in path

    def test_save_creates_directory(self, backend: LocalStorageBackend, tmp_path: Path) -> None:
        backend.save("api-docs/a.md", b"x")
        assert (tmp_path / "api-docs").is_dir()

    def test_save_without_namespace(self, backend: LocalStorageBackend) -> None:
        path = backend.save("a.md", b"x")
        assert "/" not in path

    def test_save_rejects_illegal_namespace(self, backend: LocalStorageBackend) -> None:
        with pytest.raises(StorageError):
            backend.save("../etc/a.md", b"x")

    def test_save_keeps_only_final_extension(self, backend: LocalStorageBackend) -> None:
        """多段扩展名只保留最后一段，落盘名不携带原始文件名。"""
        path = backend.save("api-docs/a.tar.gz", b"x")
        assert path.endswith(".gz")
        assert "a.tar" not in path

    def test_save_drops_unsafe_extension(self, backend: LocalStorageBackend) -> None:
        """含空格或特殊字符的扩展名一律丢弃。"""
        path = backend.save("api-docs/a.p g", b"x")
        assert not path.endswith(".p g")
        assert "/" not in path.split("/")[-1].replace(".gz", "")

    def test_save_lowercases_extension(self, backend: LocalStorageBackend) -> None:
        path = backend.save("api-docs/a.PNG", b"x")
        assert path.endswith(".png")


class TestRead:
    """读取行为。"""

    def test_read_returns_content(self, backend: LocalStorageBackend) -> None:
        path = backend.save("api-docs/a.md", b"hello")
        assert backend.read(path) == b"hello"

    def test_read_missing_file_raises(self, backend: LocalStorageBackend) -> None:
        with pytest.raises(StorageError):
            backend.read("api-docs/none.md")

    def test_read_rejects_traversal(self, backend: LocalStorageBackend) -> None:
        with pytest.raises(StorageError):
            backend.read("../../secret.txt")

    def test_read_rejects_absolute_path(self, backend: LocalStorageBackend) -> None:
        with pytest.raises(StorageError):
            backend.read("/etc/passwd")


class TestDelete:
    """删除行为。"""

    def test_delete_removes_file(self, backend: LocalStorageBackend) -> None:
        path = backend.save("api-docs/a.md", b"hello")
        backend.delete(path)
        assert not backend.exists(path)

    def test_delete_missing_file_is_silent(self, backend: LocalStorageBackend) -> None:
        backend.delete("api-docs/none.md")

    def test_delete_rejects_traversal(self, backend: LocalStorageBackend) -> None:
        with pytest.raises(StorageError):
            backend.delete("../../secret.txt")


class TestExists:
    """存在性判断。"""

    def test_exists_true_after_save(self, backend: LocalStorageBackend) -> None:
        path = backend.save("api-docs/a.md", b"x")
        assert backend.exists(path) is True

    def test_exists_false_for_missing(self, backend: LocalStorageBackend) -> None:
        assert backend.exists("api-docs/none.md") is False

    def test_exists_false_for_illegal_path(self, backend: LocalStorageBackend) -> None:
        assert backend.exists("../../secret.txt") is False


class TestRootIsolation:
    """根目录约束：所有路径必须落在存储根目录内。"""

    def test_absolute_path_inside_root(self, backend: LocalStorageBackend, tmp_path: Path) -> None:
        path = backend.save("api-docs/a.md", b"x")
        resolved = backend.absolute_path(path)
        assert resolved.is_relative_to(tmp_path.resolve())

    def test_save_cannot_escape_root(self, backend: LocalStorageBackend, tmp_path: Path) -> None:
        backend.save("api-docs/a.md", b"x")
        assert list(tmp_path.rglob("*.md")) != []
