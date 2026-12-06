"""外部脚本切片器（方案 §4.5.3 方式 C）。

**契约**：

```text
stdin  ← {"markdown": "<全文>", "document_id": 123, "space_id": 1}
stdout → [{"content": "...", "heading_path": "...", "token_count": 123}, ...]
exit code 0 = 成功；非 0 = 失败
```

**脚本失败时降级到默认策略**，不抛错、不中断索引 ——
索引是派生数据，一个用户的自定义脚本挂掉不该影响其他人。

**安全边界（规则 A11）**：脚本以子进程方式执行，有墙钟超时，
但**这不是对抗性安全边界** —— 脚本能读写进程能触及的文件系统。
用于「可信的内部脚本」，不要用于「用户上传的脚本」。

**为什么用子进程而不是沙箱后端**：沙箱后端（``app.sandbox``）执行的是
**源码字符串**，而外部脚本是**文件**；契约也不同（stdin/stdout JSON vs
``INPUT`` 变量 + ``RESULT`` 返回）。复用沙箱会引入不必要的耦合。
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

from app.retrieval.chunker import Chunk, estimate_tokens

logger = logging.getLogger(__name__)

# 脚本输出的单条切片内容长度上限
MAX_CHUNK_CONTENT = 200_000

# 脚本产出的切片数量上限
MAX_CHUNKS = 10_000


class ScriptChunker:
    """调用外部脚本完成切片。

    Attributes:
        name: 注册表键（固定为 ``script``）。
    """

    name = "script"

    def __init__(self, script_path: str, timeout: int = 30) -> None:
        """初始化脚本切片器。

        Args:
            script_path: 脚本路径。
            timeout: 墙钟超时（秒）。
        """
        self._script_path = script_path
        self._timeout = max(1, timeout)

    def split(self, markdown: str, *, document_id: int, space_id: int) -> list[Chunk]:
        """调用脚本完成切片。

        Args:
            markdown: 文档 Markdown 源码。
            document_id: 文档 id。
            space_id: 所属文档库 id。

        Returns:
            切片列表；脚本失败时返回空列表（调用方负责降级）。
        """
        if not markdown or not markdown.strip():
            return []

        path = Path(self._script_path)
        if not path.is_file():
            logger.warning("切片脚本不存在：%s", self._script_path)
            return []

        payload = json.dumps(
            {"markdown": markdown, "document_id": document_id, "space_id": space_id},
            ensure_ascii=False,
        )

        try:
            completed = subprocess.run(  # noqa: S603 - 命令是脚本自身路径，无 shell
                [sys.executable, str(path)],
                input=payload,
                capture_output=True,
                timeout=self._timeout,
                check=False,
                env=self._build_env(),
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.TimeoutExpired:
            logger.warning("切片脚本超时（%s 秒）：%s", self._timeout, path.name)
            return []
        except OSError as exc:
            logger.warning("切片脚本无法启动：%s", type(exc).__name__)
            return []

        if completed.returncode != 0:
            logger.warning(
                "切片脚本退出码 %s：%s", completed.returncode, path.name
            )
            return []

        return self._parse(completed.stdout)

    def _parse(self, stdout: str) -> list[Chunk]:
        """解析脚本输出。

        Args:
            stdout: 脚本标准输出。

        Returns:
            切片列表；输出不合法时返回空列表。
        """
        text = stdout.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except ValueError:
            logger.warning("切片脚本输出不是合法 JSON")
            return []
        if not isinstance(parsed, list):
            logger.warning("切片脚本输出应为 JSON 数组")
            return []

        chunks: list[Chunk] = []
        for item in parsed[:MAX_CHUNKS]:
            if not isinstance(item, dict):
                continue
            content = str(item.get("content", "")).strip()
            if not content:
                continue
            token_count = item.get("token_count")
            try:
                tokens = int(token_count) if token_count is not None else 0
            except (TypeError, ValueError):
                tokens = 0
            chunks.append(
                Chunk(
                    ordinal=len(chunks),
                    content=content[:MAX_CHUNK_CONTENT],
                    heading_path=str(item.get("heading_path", ""))[:500],
                    token_count=tokens if tokens > 0 else estimate_tokens(content),
                )
            )
        return chunks

    def _build_env(self) -> dict[str, str]:
        """构造子进程环境变量。

        **只透传必要项**：不继承完整环境，避免把模型密钥泄漏给脚本。

        **但必须保留系统根目录变量**：Windows 上 Python 启动时需要
        ``SYSTEMROOT``（否则报「failed to get random numbers」——
        这是 CPython 初始化哈希随机数时读不到系统目录导致的），
        POSIX 上需要 ``HOME`` / ``TMPDIR`` 才能定位临时目录。

        Args:
            无。

        Returns:
            环境变量字典。
        """
        env: dict[str, str] = {
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
            "no_proxy": "*",
        }
        # 解释器路径依赖 PATH
        path = os.environ.get("PATH")
        if path:
            env["PATH"] = path
        # 系统根目录变量：Windows 必须保留，否则 Python 起不来
        for name in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "HOMEDRIVE", "HOMEPATH"):
            value = os.environ.get(name)
            if value:
                env[name] = value
        # 用户目录：POSIX 上 Python 需要它定位站点包
        for name in ("HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP"):
            value = os.environ.get(name)
            if value:
                env[name] = value
        return env


__all__ = ["MAX_CHUNK_CONTENT", "MAX_CHUNKS", "ScriptChunker"]
