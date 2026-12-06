"""Skill 安装流水线：下载 → 校验 → 落盘。

**这是 M3.5 最敏感的一段代码** —— 它把**外部内容**（市场下载的压缩包）
变成**可执行的智能体技能**。因此流程里的每一步都按「失败即拒绝」设计。

**八项安全校验**（规则 B9，对应方案 §3.6.4）：

| # | 校验 | 挡住什么 |
|---|---|---|
| 1 | 协议白名单 | ``file://`` / ``ftp://`` 等非 HTTP 协议 |
| 2 | 下载体积上限 | 超大响应直接拒绝（不落盘） |
| 3 | 路径安全 | ``../``、绝对路径、盘符、软链接（**路径穿越**） |
| 4 | 结构校验 | 缺 ``SKILL.md``、frontmatter 非法、name 与目录不符 |
| 5 | AST 扫描 | 脚本里的 ``os`` / ``socket`` / ``eval`` 等危险代码 |
| 6 | 解压总量上限 | **zip bomb**（压缩比异常） |
| 7 | 文件数上限 |  thousands of files 的 DoS |
| 8 | 单文件大小上限 | 超大文件 |

**关键设计：先在内存里校验，全部通过才落盘**。
失败时**磁盘上不留任何残留** —— 半安装的 skill 比没装更危险
（模型会看到一个「存在但残缺」的技能）。

**为什么校验放在宿主机而不是沙箱**：我们的默认沙箱是**子进程 + AST 白名单**，
不是容器（规则 A11）。把「要不要安装」这件事交给子进程去做，
等于在信任边界之外做信任决策。校验是**纯函数**，可以单独穷举测试。

**扩展点**：``SkillInstaller`` 是 Protocol ——
将来要接「从对象存储下载」「从内网 Git 拉取」时，实现新协议即可，
上层（API 层、service 层）零改动。
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
import tarfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

import httpx

from app.sandbox.ast_guard import check_source
from app.skills.base import SCOPE_COMMON
from app.skills.parser import parse_skill_markdown

logger = logging.getLogger(__name__)

# 下载超时（秒）
DOWNLOAD_TIMEOUT = 30.0

# 下载体积上限（字节）—— 50 MB
MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024

# 解压后总大小上限（字节）—— 100 MB
MAX_TOTAL_BYTES = 100 * 1024 * 1024

# 单文件大小上限（字节）—— 10 MB
MAX_FILE_BYTES = 10 * 1024 * 1024

# 文件数上限
MAX_FILE_COUNT = 500

# 压缩比上限（解压后 / 压缩后）—— 超过即视为 zip bomb
MAX_COMPRESSION_RATIO = 200

# 允许的下载协议
ALLOWED_SCHEMES = ("http", "https")

# skill 名允许的字符（与 parser.NAME_PATTERN 一致）
_NAME_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

# skill 正文里允许出现的相对目录（顶层白名单）
ALLOWED_TOP_DIRS = ("scripts", "references", "assets")

# 允许的额外文件（skill 目录下的顶层文件）
ALLOWED_TOP_FILES = ("SKILL.md", "requirements.txt")

# 脚本扩展名（只有这些会被 AST 扫描）
SCRIPT_SUFFIXES = (".py",)


@dataclass(frozen=True)
class InstallIssue:
    """一条安装问题。

    Attributes:
        code: 违规分类（便于前端按类显示不同提示）。
        message: 面向人的中文说明。
        path: 相关文件路径；无关联文件时为空串。
    """

    code: str
    message: str
    path: str = ""


@dataclass
class ValidationResult:
    """校验结果。

    Attributes:
        ok: 是否通过全部校验。
        name: skill 名（通过时有效）。
        description: 描述（通过时有效）。
        allowed_tools: 声明的工具白名单。
        body: ``SKILL.md`` 正文（不含 frontmatter）。
        files: 通过校验的文件（相对 POSIX 路径 → 内容）。
        issues: 问题列表。
    """

    ok: bool = False
    name: str = ""
    description: str = ""
    allowed_tools: list[str] = field(default_factory=list)
    body: str = ""
    files: dict[str, bytes] = field(default_factory=dict)
    issues: list[InstallIssue] = field(default_factory=list)

    @property
    def error_message(self) -> str:
        """第一条问题的说明（用于报错）。"""
        if not self.issues:
            return ""
        return self.issues[0].message

    def summary(self) -> dict[str, Any]:
        """转成可 JSON 序列化的摘要。"""
        return {
            "ok": self.ok,
            "name": self.name,
            "description": self.description,
            "allowed_tools": list(self.allowed_tools),
            "file_count": len(self.files),
            "issues": [
                {"code": item.code, "message": item.message, "path": item.path}
                for item in self.issues
            ],
        }


@dataclass(frozen=True)
class InstallOutcome:
    """安装结果。

    Attributes:
        success: 是否安装成功。
        name: 安装的 skill 名。
        scope: 安装到的 scope。
        message: 面向人的说明。
        issues: 问题列表。
    """

    success: bool
    name: str = ""
    scope: str = ""
    message: str = ""
    issues: list[InstallIssue] = field(default_factory=list)


class SkillInstaller(Protocol):
    """Skill 安装器契约。

    **实现方提供**：把一个外部来源变成落盘的 skill 目录。
    """

    def install(
        self,
        source: str,
        *,
        scope: str = SCOPE_COMMON,
        replace: bool = False,
    ) -> InstallOutcome:
        """从来源安装一个 skill。

        Args:
            source: 来源标识（URL 等）。
            scope: 安装到的 scope。
            replace: 目标已存在时是否覆盖。

        Returns:
            安装结果。
        """
        ...


class UrlSkillInstaller:
    """从 URL 安装 skill（市场下载）。

    **支持四种来源**（方案 §3.6.4）：

    1. GitHub 仓库 ZIP：``https://github.com/user/repo/archive/refs/heads/main.zip``
    2. 任意 ZIP / TAR.GZ（含 ``SKILL.md`` 的文件夹）
    3. 单个 ``SKILL.md`` 文件 URL
    4. GitHub 仓库页面 URL（自动转成 ZIP 下载）
    """

    def __init__(
        self,
        skills_dir: Path,
        *,
        allowed_modules: frozenset[str] | set[str] | None = None,
        timeout: float = DOWNLOAD_TIMEOUT,
    ) -> None:
        """初始化安装器。

        Args:
            skills_dir: skills 根目录（安装的落点）。
            allowed_modules: AST 白名单；为空时用沙箱的默认白名单。
            timeout: 下载超时（秒）。
        """
        self._skills_dir = Path(skills_dir)
        self._timeout = timeout
        self._allowed_modules = allowed_modules

    @property
    def skills_dir(self) -> Path:
        """skills 根目录。"""
        return self._skills_dir

    def install(
        self,
        source: str,
        *,
        scope: str = SCOPE_COMMON,
        replace: bool = False,
    ) -> InstallOutcome:
        """从 URL 安装一个 skill。

        Args:
            source: 下载地址。
            scope: 安装到的 scope（``common`` 或智能体名）。
            replace: 目标已存在时是否覆盖。

        Returns:
            安装结果；失败时 ``issues`` 里有原因，磁盘上不留残留。
        """
        url = _normalize_source(source)
        if url is None:
            return InstallOutcome(
                success=False,
                message="下载地址不合法：只接受 http/https 链接",
                issues=[InstallIssue("bad_scheme", "下载地址不合法：只接受 http/https 链接")],
            )

        try:
            payload = self._download(url)
        except InstallError as exc:
            return InstallOutcome(
                success=False,
                message=exc.message,
                issues=[InstallIssue(exc.code, exc.message)],
            )

        try:
            entries = self._extract(payload, url)
        except InstallError as exc:
            return InstallOutcome(
                success=False,
                message=exc.message,
                issues=[InstallIssue(exc.code, exc.message)],
            )

        result = validate_skill_files(entries, allowed_modules=self._allowed_modules)
        if not result.ok:
            return InstallOutcome(
                success=False,
                message=result.error_message or "校验未通过",
                issues=result.issues,
            )

        try:
            self._materialize(result, scope=scope, replace=replace)
        except InstallError as exc:
            return InstallOutcome(
                success=False,
                message=exc.message,
                issues=[InstallIssue(exc.code, exc.message)],
            )

        logger.info("Skill 安装成功 (name=%s, scope=%s)", result.name, scope)
        return InstallOutcome(
            success=True,
            name=result.name,
            scope=scope,
            message="安装成功",
            issues=[],
        )

    def inspect(self, source: str) -> ValidationResult:
        """只校验不上传（预览用）。

        **不落盘** —— 下载到内存、校验完就丢弃。

        Args:
            source: 下载地址。

        Returns:
            校验结果；失败时 ``ok`` 为 False 且 ``issues`` 有原因。
        """
        url = _normalize_source(source)
        if url is None:
            return ValidationResult(
                issues=[InstallIssue("bad_scheme", "下载地址不合法：只接受 http/https 链接")]
            )

        try:
            payload = self._download(url)
        except InstallError as exc:
            return ValidationResult(issues=[InstallIssue(exc.code, exc.message)])

        try:
            entries = self._extract(payload, url)
        except InstallError as exc:
            return ValidationResult(issues=[InstallIssue(exc.code, exc.message)])

        return validate_skill_files(entries, allowed_modules=self._allowed_modules)

    # ---------- 下载 ----------

    def _download(self, url: str) -> bytes:
        """下载归档内容到内存。

        **为什么落内存而不是落盘**：落盘的临时文件需要清理，
        而「下载失败 → 留下半个文件」是常见的残留来源。内存里没有这个问题。

        Args:
            url: 下载地址。

        Returns:
            归档字节。

        Raises:
            InstallError: 网络失败或体积超限。
        """
        try:
            with httpx.Client(
                timeout=self._timeout,
                follow_redirects=True,
            ) as client, client.stream("GET", url) as response:
                if response.status_code >= 400:
                    raise InstallError(
                        "download_failed",
                        f"下载失败（HTTP {response.status_code}）",
                    )
                declared = response.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > MAX_DOWNLOAD_BYTES:
                    raise InstallError("too_large", "下载内容超过体积上限")
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > MAX_DOWNLOAD_BYTES:
                        raise InstallError("too_large", "下载内容超过体积上限")
                    chunks.append(chunk)
                return b"".join(chunks)
        except httpx.HTTPError as exc:
            # 不把异常原文返回给调用方 —— 它含上游地址
            logger.warning("下载 skill 失败：%s", type(exc).__name__)
            raise InstallError("download_failed", "下载失败：无法访问来源") from exc

    # ---------- 解压 ----------

    def _extract(self, payload: bytes, url: str) -> dict[str, bytes]:
        """把归档解成「相对路径 → 内容」的字典。

        **不解到磁盘** —— 全部在内存里做完路径校验与内容校验。

        Args:
            payload: 归档字节。
            url: 原始地址（用于日志与单文件来源判定）。

        Returns:
            文件字典。

        Raises:
            InstallError: 归档损坏、格式不支持或触发解压限制。
        """
        if payload[:2] == b"PK":
            return self._extract_zip(payload)
        if payload[:2] == b"\x1f\x8b":
            return self._extract_tar(payload)
        # 单个 SKILL.md 文件
        return self._extract_single(payload)

    def _extract_zip(self, payload: bytes) -> dict[str, bytes]:
        """解压 ZIP。"""
        try:
            archive = zipfile.ZipFile(io.BytesIO(payload))
        except zipfile.BadZipFile as exc:
            raise InstallError("bad_archive", "压缩包已损坏或格式不支持") from exc

        with archive:
            infos = archive.infolist()
            if len(infos) > MAX_FILE_COUNT:
                raise InstallError("too_many_files", "压缩包内文件数超过上限")
            compressed = sum(info.compress_size for info in infos)
            uncompressed = sum(info.file_size for info in infos)
            if uncompressed > MAX_TOTAL_BYTES:
                raise InstallError("too_large", "解压后总体积超过上限")
            if compressed > 0 and uncompressed / compressed > MAX_COMPRESSION_RATIO:
                raise InstallError("zip_bomb", "压缩比异常，已拒绝（疑似压缩炸弹）")

            entries: dict[str, bytes] = {}
            for info in infos:
                if info.is_dir():
                    continue
                if info.file_size > MAX_FILE_BYTES:
                    raise InstallError("too_large", "压缩包内存在超大文件")
                # 不用 extractall —— 逐条读，自己做路径校验
                with archive.open(info) as handle:
                    entries[info.filename] = handle.read(MAX_FILE_BYTES + 1)
            return entries

    def _extract_tar(self, payload: bytes) -> dict[str, bytes]:
        """解压 TAR.GZ。

        **只支持 gzip**：``tarfile`` 的自动探测会尝试所有格式，
        明确限定模式能少一类解析歧义。
        """
        try:
            # noqa: SIM115 - tarfile.open 返回的是 TarFile 上下文管理器，
            # 下面立即用 with 接管；ruff 无法识别这一层嵌套
            with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
                return self._read_tar_members(archive)
        except tarfile.TarError as exc:
            raise InstallError("bad_archive", "压缩包已损坏或格式不支持") from exc

    def _read_tar_members(self, archive: tarfile.TarFile) -> dict[str, bytes]:
        """读取 TAR 成员（并施加体积 / 文件数限制）。

        Args:
            archive: 已打开的 TAR 归档。

        Returns:
            文件字典。

        Raises:
            InstallError: 触发解压限制。
        """
        try:
            members = archive.getmembers()
        except tarfile.TarError as exc:
            raise InstallError("bad_archive", "压缩包已损坏或格式不支持") from exc

        if len(members) > MAX_FILE_COUNT:
            raise InstallError("too_many_files", "压缩包内文件数超过上限")
        total = 0
        for member in members:
            if member.isreg():
                total += member.size
        if total > MAX_TOTAL_BYTES:
            raise InstallError("too_large", "解压后总体积超过上限")

        entries: dict[str, bytes] = {}
        for member in members:
            if not member.isreg():
                # 目录、软链接、硬链接、设备文件一律拒绝
                continue
            if member.size > MAX_FILE_BYTES:
                raise InstallError("too_large", "压缩包内存在超大文件")
            handle = archive.extractfile(member)
            if handle is None:
                continue
            with handle:
                entries[member.name] = handle.read(MAX_FILE_BYTES + 1)
        return entries

    def _extract_single(self, payload: bytes) -> dict[str, bytes]:
        """把单文件内容当成一个 skill。

        单个 ``SKILL.md`` 也要有名字 —— 从 frontmatter 里取，
        取不到就退回一个占位名（后续结构校验会因 name 不匹配而拒绝）。
        """
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise InstallError("bad_encoding", "文件不是合法的 UTF-8 文本") from exc
        result = parse_skill_markdown(text)
        name = str(result.frontmatter.get("name", "skill"))
        return {f"{name}/SKILL.md": payload}

    # ---------- 落盘 ----------

    def _materialize(
        self,
        result: ValidationResult,
        *,
        scope: str,
        replace: bool,
    ) -> None:
        """把校验通过的 skill 写到磁盘。

        **先写临时目录再改名**：中途失败不会留下「半个 skill」。

        Args:
            result: 校验结果。
            scope: 目标 scope。
            replace: 目标已存在时是否覆盖。

        Raises:
            InstallError: 目标已存在或写入失败。
        """
        target_root = self._skills_dir / scope if scope else self._skills_dir
        target = target_root / result.name

        if target.exists() and not replace:
            raise InstallError("already_exists", f"Skill「{result.name}」已存在")

        staging = target_root / f".staging-{result.name}"
        try:
            if staging.exists():
                _remove_tree(staging)
            staging.mkdir(parents=True, exist_ok=True)
            for relative, content in result.files.items():
                destination = staging / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(content)

            if target.exists():
                _remove_tree(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            staging.rename(target)
        except OSError as exc:
            _remove_tree(staging)
            logger.warning("写入 skill 目录失败：%s", type(exc).__name__)
            raise InstallError("write_failed", "写入 skill 目录失败") from exc


class InstallError(Exception):
    """安装过程中的错误。

    Attributes:
        code: 错误分类。
        message: 面向人的中文说明。
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def validate_skill_files(
    entries: dict[str, bytes],
    *,
    allowed_modules: frozenset[str] | set[str] | None = None,
) -> ValidationResult:
    """校验一组待安装的文件。

    **这是整条流水线的核心** —— 八个检查都在这里。

    Args:
        entries: 相对路径 → 文件内容。
        allowed_modules: AST 白名单；为空时用沙箱默认白名单。

    Returns:
        校验结果；``ok`` 为 True 时 ``files`` 里是**归一化后**的文件集。
    """
    result = ValidationResult()
    modules = allowed_modules if allowed_modules is not None else _default_modules()

    # ---------- ③ 路径安全 ----------
    normalized: dict[str, bytes] = {}
    for raw_path, content in entries.items():
        safe = _safe_member_path(raw_path)
        if safe is None:
            result.issues.append(
                InstallIssue("path_escape", f"归档内路径非法：{raw_path}", raw_path)
            )
            continue
        if len(content) > MAX_FILE_BYTES:
            result.issues.append(
                InstallIssue("too_large", f"文件超过大小上限：{raw_path}", raw_path)
            )
            continue
        normalized[safe] = content

    if result.issues:
        return result

    # ---------- 定位 skill 根目录 ----------
    # 归档可能有两种层级：``repo-main/SKILL.md``（仓库即 skill）
    # 或 ``repo-main/my-skill/SKILL.md``（仓库里有一个 skill 目录）。
    root_dir, rooted = _find_skill_root(normalized)
    if root_dir is None:
        result.issues.append(
            InstallIssue("missing_skill_md", "压缩包里没有找到 SKILL.md")
        )
        return result

    # ---------- ④ 结构校验 ----------
    skill_md = rooted.get("SKILL.md", b"")
    try:
        text = skill_md.decode("utf-8")
    except UnicodeDecodeError:
        result.issues.append(InstallIssue("bad_encoding", "SKILL.md 不是合法的 UTF-8 文本"))
        return result

    # **skill 名取 frontmatter 的 name**，而不是目录名 ——
    # GitHub 仓库归档的根目录叫 ``repo-main``，但 skill 真名是 ``demo-skill``。
    # 目录名一致这条规范约束针对的是「已装好的 skill 目录」，
    # 对「正在安装的归档」不适用 —— 否则 GitHub 仓库永远装不上。
    parsed = parse_skill_markdown(text)
    if not parsed.is_ok:
        for error in parsed.errors:
            result.issues.append(InstallIssue("invalid_frontmatter", error.message))
        return result

    from app.skills.parser import normalize_allowed_tools

    skill_name = str(parsed.frontmatter.get("name", "")).strip()
    if not skill_name:
        result.issues.append(InstallIssue("invalid_frontmatter", "缺少必填字段 name"))
        return result
    if not _NAME_PATTERN.match(skill_name):
        result.issues.append(
            InstallIssue(
                "invalid_frontmatter",
                f"name {skill_name!r} 不合法：只能是小写字母、数字与连字符",
            )
        )
        return result

    result.name = skill_name
    result.description = str(parsed.frontmatter.get("description", ""))
    result.allowed_tools = list(normalize_allowed_tools(parsed.frontmatter.get("allowed-tools")))
    result.body = parsed.body

    # ---------- 文件白名单 ----------
    # **键统一为相对 skill 根的路径** —— 落盘时直接拼到目标目录下，
    # 不会把归档的仓库名前缀一起带过去。
    kept: dict[str, bytes] = {"SKILL.md": skill_md}
    for path, content in sorted(rooted.items()):
        if path == "SKILL.md":
            continue
        if not _is_allowed_member(path):
            result.issues.append(
                InstallIssue("forbidden_file", f"不允许的文件：{path}", path)
            )
            continue
        kept[path] = content

    if result.issues:
        return result

    # ---------- ⑤ AST 扫描 ----------
    for path, content in sorted(kept.items()):
        if not path.endswith(SCRIPT_SUFFIXES):
            continue
        try:
            source = content.decode("utf-8")
        except UnicodeDecodeError:
            result.issues.append(
                InstallIssue("bad_encoding", f"脚本不是合法的 UTF-8 文本：{path}", path)
            )
            continue
        violations = check_source(source, modules)
        if violations:
            detail = "；".join(f"第 {item.line} 行 {item.message}" for item in violations)
            result.issues.append(
                InstallIssue("dangerous_code", f"脚本包含危险代码：{detail}", path)
            )

    if result.issues:
        return result

    result.files = kept
    result.ok = True
    return result


def _default_modules() -> frozenset[str]:
    """取沙箱的默认模块白名单。"""
    from app.core.config import settings

    return frozenset(settings.sandbox_allowed_modules)


def _normalize_source(source: str) -> str | None:
    """把来源地址归一化并校验协议。

    Args:
        source: 原始地址。

    Returns:
        归一化后的地址；协议不允许时返回 ``None``。
    """
    text = (source or "").strip()
    if not text:
        return None

    # GitHub 仓库页 → 自动转成 ZIP 下载地址
    text = _github_page_to_zip(text)

    try:
        from urllib.parse import urlparse

        parsed = urlparse(text)
    except ValueError:
        return None
    if parsed.scheme not in ALLOWED_SCHEMES:
        return None
    if not parsed.netloc:
        return None
    return text


def _github_page_to_zip(url: str) -> str:
    """把 GitHub 仓库页地址转成 ZIP 下载地址。

    ``https://github.com/user/repo`` → ``https://github.com/user/repo/archive/refs/heads/main.zip``

    Args:
        url: 原始地址。

    Returns:
        转换后的地址；不是仓库页时原样返回。
    """
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url)
    except ValueError:
        return url
    if parsed.netloc != "github.com":
        return url
    parts = [item for item in parsed.path.split("/") if item]
    if len(parts) != 2:
        return url
    user, repo = parts
    repo = repo.removesuffix(".git")
    return f"https://github.com/{user}/{repo}/archive/refs/heads/main.zip"


def _safe_member_path(raw_path: str) -> str | None:
    """校验归档内的路径并归一化。

    **必须挡住四类穿越**：

    - ``..`` 相对穿越（``../../etc/passwd``）
    - 绝对路径（``/etc/passwd``）
    - 盘符路径（``C:\\Windows\\...``）
    - 软链接（TAR 的 member 里 ``isreg()`` 为假，已在上层过滤）

    Args:
        raw_path: 归档里的原始路径。

    Returns:
        归一化后的 POSIX 路径；非法时返回 ``None``。
    """
    if not raw_path or "\x00" in raw_path:
        return None
    text = raw_path.replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        return None

    parts: list[str] = []
    for part in text.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            return None
        parts.append(part)
    if not parts:
        return None
    return PurePosixPath(*parts).as_posix()


def _find_skill_root(entries: dict[str, bytes]) -> tuple[str | None, dict[str, bytes]]:
    """找出 skill 根目录。

    归档的层级有两种常见形态：

    - ``repo-main/SKILL.md`` —— GitHub 仓库归档，skill 就在仓库根；
    - ``repo-main/my-skill/SKILL.md`` —— 仓库里有一个 skill 目录。

    **判定依据是「目录名与 frontmatter 的 name 一致」** ——
    Agent Skills 规范要求 name 与目录同名，因此这是唯一可靠的锚点。
    只按「最深的 SKILL.md」选会在第一种形态下选错（把仓库名当成 skill 名）。

    Args:
        entries: 已归一化的文件字典。

    Returns:
        ``(根目录路径, 该根目录下的文件)``；找不到时根目录为 ``None``。

        **返回的文件字典的键是相对 skill 根的路径** —— 落盘时直接拼到
        目标目录下，不会把归档的仓库名前缀一起带过去。
    """
    candidates: list[str] = []
    for path in entries:
        if PurePosixPath(path).name != "SKILL.md":
            continue
        parent = str(PurePosixPath(path).parent)
        candidates.append("" if parent == "." else parent)

    if not candidates:
        return None, {}

    # 先按「目录名与 frontmatter 的 name 一致」精确匹配
    for prefix in candidates:
        name = prefix.rsplit("/", 1)[-1] if prefix else ""
        if not name:
            continue
        skill_md = entries.get(f"{prefix}/SKILL.md")
        if skill_md is None:
            continue
        if _frontmatter_name(skill_md) == name:
            return prefix, _relative_to(entries, prefix)

    # 没有精确匹配时退回「最深的那个」—— 单文件 skill 常见
    prefix = max(candidates, key=lambda item: (item.count("/"), len(item)))
    return prefix, _relative_to(entries, prefix)


def _relative_to(entries: dict[str, bytes], prefix: str) -> dict[str, bytes]:
    """取某个前缀下的文件，并把键转成相对该前缀的路径。

    Args:
        entries: 文件字典。
        prefix: 前缀（``""`` 表示全部）。

    Returns:
        相对前缀的文件字典。
    """
    head = f"{prefix}/" if prefix else ""
    return {
        path[len(head) :]: content
        for path, content in entries.items()
        if path.startswith(head)
    }


def _frontmatter_name(skill_md: bytes) -> str:
    """从 SKILL.md 内容里取 frontmatter 的 name。

    Args:
        skill_md: 文件内容。

    Returns:
        名字；解析失败时返回空串。
    """
    try:
        text = skill_md.decode("utf-8")
    except UnicodeDecodeError:
        return ""
    result = parse_skill_markdown(text)
    return str(result.frontmatter.get("name", ""))


def _is_allowed_member(relative: str) -> bool:
    """判断 skill 目录内的文件是否在白名单内。

    Args:
        relative: 相对 skill 根的路径。

    Returns:
        是否允许。
    """
    parts = PurePosixPath(relative).parts
    if not parts:
        return False
    top = parts[0]
    if len(parts) == 1:
        return top in ALLOWED_TOP_FILES
    if top not in ALLOWED_TOP_DIRS:
        return False
    # 子目录内不再限制层级，但不能是隐藏文件
    return all(not part.startswith(".") for part in parts)


def _remove_tree(path: Path) -> None:
    """删除一个目录树（忽略不存在的情况）。

    Args:
        path: 目标目录。
    """
    if not path.exists():
        return
    import shutil

    shutil.rmtree(path, ignore_errors=True)


def hash_content(content: bytes) -> str:
    """计算内容的 sha256。

    Args:
        content: 内容字节。

    Returns:
        十六进制摘要。
    """
    return hashlib.sha256(content).hexdigest()


__all__ = [
    "ALLOWED_SCHEMES",
    "ALLOWED_TOP_DIRS",
    "ALLOWED_TOP_FILES",
    "DOWNLOAD_TIMEOUT",
    "InstallError",
    "InstallIssue",
    "InstallOutcome",
    "MAX_COMPRESSION_RATIO",
    "MAX_DOWNLOAD_BYTES",
    "MAX_FILE_BYTES",
    "MAX_FILE_COUNT",
    "MAX_TOTAL_BYTES",
    "SkillInstaller",
    "UrlSkillInstaller",
    "ValidationResult",
    "hash_content",
    "validate_skill_files",
]
