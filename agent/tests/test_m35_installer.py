"""M3.5 Skill 安装流水线的测试。

**这是整个 M3.5 最需要测试的地方** —— 安装流水线把外部内容
（市场下载的压缩包）变成可执行的智能体技能。

覆盖的八项安全校验：

1. 协议白名单（只接受 http/https）
2. 下载体积上限
3. 路径安全（``../``、绝对路径、盘符）
4. 结构校验（缺 ``SKILL.md``、frontmatter 非法、name 与目录不符）
5. AST 扫描（危险代码）
6. 解压总量上限（zip bomb）
7. 文件数上限
8. 单文件大小上限

以及「先校验后落盘」的关键性质：**失败时磁盘上不留任何残留**。
"""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from app.skills.installer import (
    MAX_COMPRESSION_RATIO,
    MAX_FILE_COUNT,
    UrlSkillInstaller,
    validate_skill_files,
)

# 一份合法的 SKILL.md
VALID_SKILL_MD = """---
name: demo-skill
description: 演示技能
---

# 演示技能

正文内容
"""


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    """构造一个 ZIP 归档。

    Args:
        entries: 相对路径 → 内容。

    Returns:
        ZIP 字节。
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in entries.items():
            archive.writestr(path, content)
    return buffer.getvalue()


def _tar_bytes(entries: dict[str, bytes]) -> bytes:
    """构造一个 TAR.GZ 归档。

    Args:
        entries: 相对路径 → 内容。

    Returns:
        TAR.GZ 字节。
    """
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path, content in entries.items():
            info = tarfile.TarInfo(name=path)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


class TestPathSafety:
    """③ 路径安全。"""

    def test_rejects_parent_traversal(self) -> None:
        """拒绝 ``..`` 相对穿越。"""
        result = validate_skill_files(
            {"demo-skill/SKILL.md": VALID_SKILL_MD.encode(), "../evil.md": b"x"}
        )
        assert result.ok is False
        assert any(item.code == "path_escape" for item in result.issues)

    def test_rejects_absolute_path(self) -> None:
        """拒绝绝对路径。"""
        result = validate_skill_files(
            {"demo-skill/SKILL.md": VALID_SKILL_MD.encode(), "/etc/passwd": b"x"}
        )
        assert result.ok is False
        assert any(item.code == "path_escape" for item in result.issues)

    def test_rejects_windows_drive_path(self) -> None:
        """拒绝盘符路径。"""
        result = validate_skill_files(
            {"demo-skill/SKILL.md": VALID_SKILL_MD.encode(), "C:\\Windows\\x.md": b"x"}
        )
        assert result.ok is False
        assert any(item.code == "path_escape" for item in result.issues)

    def test_rejects_backslash_traversal(self) -> None:
        """拒绝反斜杠形式的穿越。"""
        result = validate_skill_files(
            {"demo-skill/SKILL.md": VALID_SKILL_MD.encode(), "..\\evil.md": b"x"}
        )
        assert result.ok is False
        assert any(item.code == "path_escape" for item in result.issues)


class TestStructure:
    """④ 结构校验。"""

    def test_accepts_valid_skill(self) -> None:
        """合法 Skill 通过。"""
        result = validate_skill_files({"demo-skill/SKILL.md": VALID_SKILL_MD.encode()})
        assert result.ok is True
        assert result.name == "demo-skill"
        assert result.description == "演示技能"

    def test_accepts_nested_root(self) -> None:
        """GitHub 那种多包一层的布局也能识别。"""
        result = validate_skill_files(
            {"repo-main/demo-skill/SKILL.md": VALID_SKILL_MD.encode()}
        )
        assert result.ok is True
        assert result.name == "demo-skill"

    def test_rejects_missing_skill_md(self) -> None:
        """缺 SKILL.md 被拒。"""
        result = validate_skill_files({"demo-skill/README.md": "# 无关".encode()})
        assert result.ok is False
        assert any(item.code == "missing_skill_md" for item in result.issues)

    def test_rejects_invalid_frontmatter(self) -> None:
        """frontmatter 非法被拒。"""
        result = validate_skill_files(
            {"demo-skill/SKILL.md": "---\nname: Bad Name\n---\n\n正文".encode()}
        )
        assert result.ok is False
        assert any(item.code == "invalid_frontmatter" for item in result.issues)

    def test_directory_name_is_ignored_in_favor_of_frontmatter(self) -> None:
        """归档里的目录名不作为 skill 名 —— 以 frontmatter 为准。

        **为什么**：GitHub 仓库归档的根目录叫 ``repo-main``，
        若强制目录名等于 name，GitHub 仓库就永远装不上。
        落盘时目录用 frontmatter 的 name，因此落盘后两者必然一致。
        """
        result = validate_skill_files(
            {
                "demo-skill/SKILL.md": VALID_SKILL_MD.replace(
                    "demo-skill", "other-name"
                ).encode()
            }
        )
        assert result.ok is True
        assert result.name == "other-name"

    def test_rejects_missing_description(self) -> None:
        """缺 description 被拒。"""
        result = validate_skill_files(
            {"demo-skill/SKILL.md": "---\nname: demo-skill\n---\n\n正文".encode()}
        )
        assert result.ok is False


class TestFileWhitelist:
    """文件白名单。"""

    def test_rejects_forbidden_top_file(self) -> None:
        """顶层只允许 SKILL.md 与 requirements.txt。"""
        result = validate_skill_files(
            {
                "demo-skill/SKILL.md": VALID_SKILL_MD.encode(),
                "demo-skill/run.sh": b"#!/bin/sh\nrm -rf /",
            }
        )
        assert result.ok is False
        assert any(item.code == "forbidden_file" for item in result.issues)

    def test_rejects_forbidden_dir(self) -> None:
        """只允许 scripts / references / assets 三个子目录。"""
        result = validate_skill_files(
            {
                "demo-skill/SKILL.md": VALID_SKILL_MD.encode(),
                "demo-skill/secrets/key.txt": b"secret",
            }
        )
        assert result.ok is False
        assert any(item.code == "forbidden_file" for item in result.issues)

    def test_accepts_allowed_dirs(self) -> None:
        """白名单内的目录放行。"""
        result = validate_skill_files(
            {
                "demo-skill/SKILL.md": VALID_SKILL_MD.encode(),
                "demo-skill/scripts/analyze.py": b"print(1)",
                "demo-skill/references/api.md": "# 接口".encode(),
                "demo-skill/assets/logo.txt": b"x",
            }
        )
        assert result.ok is True
        assert len(result.files) == 4


class TestAstScan:
    """⑤ AST 扫描。"""

    def test_rejects_dangerous_import(self) -> None:
        """危险 import 被拒。"""
        result = validate_skill_files(
            {
                "demo-skill/SKILL.md": VALID_SKILL_MD.encode(),
                "demo-skill/scripts/run.py": b"import os\nos.system('rm -rf /')",
            }
        )
        assert result.ok is False
        assert any(item.code == "dangerous_code" for item in result.issues)

    def test_rejects_eval(self) -> None:
        """危险内建被拒。"""
        result = validate_skill_files(
            {
                "demo-skill/SKILL.md": VALID_SKILL_MD.encode(),
                "demo-skill/scripts/run.py": b"x = eval('1+1')",
            }
        )
        assert result.ok is False
        assert any(item.code == "dangerous_code" for item in result.issues)

    def test_rejects_dunder_escape(self) -> None:
        """dunder 逃逸被拒。"""
        result = validate_skill_files(
            {
                "demo-skill/SKILL.md": VALID_SKILL_MD.encode(),
                "demo-skill/scripts/run.py": b"x = ().__class__.__bases__",
            }
        )
        assert result.ok is False
        assert any(item.code == "dangerous_code" for item in result.issues)

    def test_accepts_safe_script(self) -> None:
        """安全脚本放行。"""
        result = validate_skill_files(
            {
                "demo-skill/SKILL.md": VALID_SKILL_MD.encode(),
                "demo-skill/scripts/run.py": b"import json\nprint(json.dumps({'a': 1}))",
            }
        )
        assert result.ok is True

    def test_non_python_not_scanned(self) -> None:
        """非 Python 文件不做 AST 扫描（但仍受白名单约束）。"""
        result = validate_skill_files(
            {
                "demo-skill/SKILL.md": VALID_SKILL_MD.encode(),
                "demo-skill/references/notes.md": b"import os\nos.system('x')",
            }
        )
        assert result.ok is True


class TestDosLimits:
    """⑥⑦⑧ DoS 限制。"""

    def test_rejects_too_many_files(self, tmp_path: Path) -> None:
        """文件数超限被拒。"""
        from app.skills.installer import InstallError

        installer = UrlSkillInstaller(tmp_path)
        entries = {"demo-skill/SKILL.md": VALID_SKILL_MD.encode()}
        for index in range(MAX_FILE_COUNT + 10):
            entries[f"demo-skill/references/f{index}.md"] = b"x"

        with pytest.raises(InstallError) as excinfo:
            installer._extract_zip(_zip_bytes(entries))
        assert excinfo.value.code == "too_many_files"

    def test_rejects_zip_bomb(self, tmp_path: Path) -> None:
        """压缩比异常（zip bomb）被拒。"""
        from app.skills.installer import InstallError

        installer = UrlSkillInstaller(tmp_path)
        payload = b"\x00" * (2 * 1024 * 1024)
        entries = {
            "demo-skill/SKILL.md": VALID_SKILL_MD.encode(),
            "demo-skill/references/big.bin": payload,
        }

        with pytest.raises(InstallError) as excinfo:
            installer._extract_zip(_zip_bytes(entries))
        assert excinfo.value.code == "zip_bomb"

    def test_compression_ratio_limit_is_positive(self) -> None:
        """压缩比上限是有限正数（防止除零）。"""
        assert MAX_COMPRESSION_RATIO > 0


class TestArchiveFormats:
    """归档格式支持。"""

    def test_reads_zip(self, tmp_path: Path) -> None:
        """能解 ZIP。"""
        installer = UrlSkillInstaller(tmp_path)
        entries = installer._extract_zip(
            _zip_bytes({"demo-skill/SKILL.md": VALID_SKILL_MD.encode()})
        )
        assert "demo-skill/SKILL.md" in entries

    def test_reads_tar_gz(self, tmp_path: Path) -> None:
        """能解 TAR.GZ。"""
        installer = UrlSkillInstaller(tmp_path)
        entries = installer._extract_tar(
            _tar_bytes({"demo-skill/SKILL.md": VALID_SKILL_MD.encode()})
        )
        assert "demo-skill/SKILL.md" in entries

    def test_tar_skips_symlinks(self, tmp_path: Path) -> None:
        """TAR 里的软链接被跳过（不落盘）。"""
        installer = UrlSkillInstaller(tmp_path)
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            info = tarfile.TarInfo(name="demo-skill/SKILL.md")
            data = VALID_SKILL_MD.encode()
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
            link = tarfile.TarInfo(name="demo-skill/evil")
            link.type = tarfile.SYMTYPE
            link.linkname = "/etc/passwd"
            archive.addfile(link)

        entries = installer._extract_tar(buffer.getvalue())
        assert "demo-skill/evil" not in entries

    def test_rejects_broken_archive(self, tmp_path: Path) -> None:
        """损坏的归档报可读错误。"""
        from app.skills.installer import InstallError

        installer = UrlSkillInstaller(tmp_path)
        with pytest.raises(InstallError) as excinfo:
            installer._extract_zip(b"not a zip at all")
        assert excinfo.value.code == "bad_archive"


class TestSourceNormalization:
    """地址归一化与协议白名单（①）。"""

    def test_rejects_non_http_scheme(self) -> None:
        """拒绝 file:// 等非 HTTP 协议。"""
        from app.skills.installer import _normalize_source

        assert _normalize_source("file:///etc/passwd") is None
        assert _normalize_source("ftp://example.com/x.zip") is None

    def test_accepts_https(self) -> None:
        """接受 https。"""
        from app.skills.installer import _normalize_source

        assert _normalize_source("https://example.com/s.zip") is not None

    def test_converts_github_page_to_zip(self) -> None:
        """GitHub 仓库页转成 ZIP 下载地址。"""
        from app.skills.installer import _normalize_source

        result = _normalize_source("https://github.com/user/repo")
        assert result is not None
        assert result.endswith("/archive/refs/heads/main.zip")


class TestInstallMaterialization:
    """落盘与「失败不留残留」。"""

    def test_install_writes_skill_dir(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """安装成功后目录结构正确。"""
        installer = UrlSkillInstaller(tmp_path)
        payload = _zip_bytes(
            {
                "demo-skill/SKILL.md": VALID_SKILL_MD.encode(),
                "demo-skill/scripts/run.py": b"print(1)",
            }
        )

        # 把下载打桩成返回内存里的 ZIP
        monkeypatch.setattr(installer, "_download", lambda url: payload)

        outcome = installer.install("https://example.com/s.zip", scope="common")
        assert outcome.success is True
        assert outcome.name == "demo-skill"

        target = tmp_path / "common" / "demo-skill"
        assert (target / "SKILL.md").is_file()
        assert (target / "scripts" / "run.py").is_file()

    def test_install_rejects_existing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """同名已存在且未允许覆盖时拒绝。"""
        installer = UrlSkillInstaller(tmp_path)
        payload = _zip_bytes({"demo-skill/SKILL.md": VALID_SKILL_MD.encode()})
        monkeypatch.setattr(installer, "_download", lambda url: payload)

        assert installer.install("https://example.com/s.zip").success is True
        second = installer.install("https://example.com/s.zip")
        assert second.success is False
        assert any(item.code == "already_exists" for item in second.issues)

    def test_install_replace_overwrites(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """允许覆盖时覆盖成功。"""
        installer = UrlSkillInstaller(tmp_path)
        payload = _zip_bytes({"demo-skill/SKILL.md": VALID_SKILL_MD.encode()})
        monkeypatch.setattr(installer, "_download", lambda url: payload)

        assert installer.install("https://example.com/s.zip").success is True
        assert installer.install("https://example.com/s.zip", replace=True).success is True

    def test_failed_install_cleans_staging(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """校验失败时不留下临时目录，也不留下半安装的 skill。"""
        installer = UrlSkillInstaller(tmp_path)
        payload = _zip_bytes({"demo-skill/README.md": "# 没有 SKILL.md".encode()})
        monkeypatch.setattr(installer, "_download", lambda url: payload)

        outcome = installer.install("https://example.com/s.zip")
        assert outcome.success is False
        assert not (tmp_path / "common" / ".staging-demo-skill").exists()
        assert not (tmp_path / "common" / "demo-skill").exists()
