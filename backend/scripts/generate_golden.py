"""从存量数据库导出 golden 基准文件（§5.4 A-8）。

用途：把「真实存量文档」变成渲染一致性基准 —— 渲染规则或检索逻辑
改动后，用这些基准对比输出，及时发现漂移。

与手写的 ``tests/fixtures/golden/*.md`` 样例互补：

- 手写样例覆盖「各类语法的最小用例」，适合定位是哪条规则变了；
- 本脚本导出的样例覆盖「真实业务文档」，适合发现「规则变了但没人注意到」。

流程：

1. 读取存量 SQLite 库（默认 ``mindoc_windows_amd64/mindoc_db``）；
2. 取出每篇文档的 Markdown 源码（没有源码的用 ``release`` HTML 降级）；
3. 用 per_doc 的渲染器渲染出 HTML 与目录；
4. 写入 ``tests/fixtures/golden/legacy/`` 下的 ``.md`` / ``.html`` / ``.toc.json``。

用法::

    python -m scripts.generate_golden                     # 默认库与全部文档
    python -m scripts.generate_golden --limit 50          # 只取前 50 篇
    python -m scripts.generate_golden --db <路径>         # 指定库
    python -m scripts.generate_golden --out <目录>        # 指定输出目录
    python -m scripts.generate_golden --overwrite         # 覆盖已有基准

说明：

- 文件名用 ``<document_id>_<identify>``，identify 可能含中文，
  故统一做文件名安全化（替换非法字符）。
- 存量库里可能有大量空文档（刚建的空目录），默认跳过空正文。
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sqlite3
import sys
from pathlib import Path

# 允许以 `python backend/scripts/generate_golden.py` 直接运行
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.plugins import register_all  # noqa: E402
from app.plugins.registry import get_default_renderer  # noqa: E402
from app.utils.tokenizer import tokenize_query  # noqa: E402
from scripts.migration.html_text import release_to_markdown  # noqa: E402

logger = logging.getLogger(__name__)

# 仓库根目录（backend 的上一级）
REPO_ROOT = Path(__file__).resolve().parents[2]

# 工作区根目录（per_doc 的上一级）—— 存量库与 per_doc 平级存放
WORKSPACE_ROOT = REPO_ROOT.parent

# 默认存量库位置
DEFAULT_DB = WORKSPACE_ROOT / "mindoc_windows_amd64" / "mindoc_db"

# 默认输出目录
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "golden" / "legacy"

# 文件名中的非法字符（Windows 尤其严格）
_ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def sanitize(name: str) -> str:
    """把名字转成安全的文件名片段。

    Args:
        name: 原始名字。

    Returns:
        替换掉非法字符、去掉首尾空白与点的片段。
    """
    cleaned = _ILLEGAL_CHARS.sub("_", (name or "").strip())
    cleaned = cleaned.strip(". ")
    return cleaned or "untitled"


def connect(db_path: Path) -> sqlite3.Connection:
    """打开存量库（只读）。

    Args:
        db_path: 库文件路径。

    Returns:
        已连接的 SQLite 连接。

    Raises:
        FileNotFoundError: 库文件不存在。
    """
    if not db_path.exists():
        raise FileNotFoundError(f"找不到存量库：{db_path}")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    """取表的列名集合。

    Args:
        conn: 数据库连接。
        table: 表名。

    Returns:
        列名集合；表不存在时返回空集合。
    """
    try:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    except sqlite3.Error:
        return set()
    return {str(row["name"]) for row in rows}


def pick_table(conn: sqlite3.Connection, candidates: list[str]) -> str:
    """从候选表名里挑第一个存在的。

    存量库的表名在不同版本间可能带 ``md_`` 前缀，故按候选列表探测。

    Args:
        conn: 数据库连接。
        candidates: 候选表名（按优先级）。

    Returns:
        实际存在的表名。

    Raises:
        RuntimeError: 一个候选都不存在。
    """
    existing = {
        str(row["name"])
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    for candidate in candidates:
        if candidate in existing:
            return candidate
        prefixed = f"md_{candidate}"
        if prefixed in existing:
            return prefixed
    raise RuntimeError(f"找不到文档表（候选：{candidates}）")


def _safe_identifier(name: str) -> str:
    """校验标识符（表名 / 列名）可安全用于 SQL 拼接。

    本脚本的查询语句需要动态拼接列名（不同版本的存量库列名不一致），
    因此必须确保参与拼接的标识符不含引号等注入字符。

    实际上这里的候选名全部来自代码里的字面量白名单，存量库只用于判断
    「该列是否存在」，不会把库里的内容带进 SQL；但显式校验能让这个
    前提显式化，也避免后续改动不小心引入注入。

    Args:
        name: 待校验的标识符。

    Returns:
        原样返回的标识符。

    Raises:
        ValueError: 标识符不合法。
    """
    if not name or not name.replace("_", "").isalnum():
        raise ValueError(f"非法标识符：{name!r}")
    return name


def fetch_documents(conn: sqlite3.Connection) -> list[dict[str, object]]:
    """取出存量文档的正文。

    优先用 ``markdown`` 字段；为空时用 ``release``（渲染后的 HTML）
    降级为纯文本 —— 与迁移脚本的处理口径保持一致（见
    ``scripts/migration/html_text.py``）。

    Args:
        conn: 数据库连接。

    Returns:
        文档列表，每项含 ``document_id`` / ``identify`` / ``document_name`` /
        ``markdown``。
    """
    table = pick_table(conn, ["documents", "document"])
    columns = table_columns(conn, table)

    id_col = "document_id" if "document_id" in columns else "id"
    identify_col = "identify" if "identify" in columns else None
    name_col = "document_name" if "document_name" in columns else None
    markdown_col = "markdown" if "markdown" in columns else None
    release_col = "release" if "release" in columns else None

    select_cols = [id_col]
    for col in (identify_col, name_col, markdown_col, release_col):
        if col:
            select_cols.append(col)

    safe_table = _safe_identifier(table)
    safe_cols = ", ".join(_safe_identifier(col) for col in select_cols)
    rows = conn.execute(
        # noqa 说明：列名与表名均已过 _safe_identifier 白名单校验（只允许字母数字下划线），
        # 拼接的标识符不来自数据库内容，不存在注入面。
        f"SELECT {safe_cols} FROM {safe_table} ORDER BY {_safe_identifier(id_col)}"  # noqa: S608
    ).fetchall()

    documents: list[dict[str, object]] = []
    for row in rows:
        raw_markdown = str(row[markdown_col]) if markdown_col else ""
        source = raw_markdown.strip()
        if not source and release_col:
            source = release_to_markdown(str(row[release_col] or ""))
        if not source:
            # 空正文（刚建的空目录）不入基准 —— 渲染空串没有回归价值
            continue
        documents.append(
            {
                "document_id": row[id_col],
                "identify": str(row[identify_col] or "") if identify_col else "",
                "document_name": str(row[name_col] or "") if name_col else "",
                "markdown": source,
            }
        )
    return documents


def extract_keywords(source: str, count: int = 3) -> list[str]:
    """从文档正文里抽取候选检索词。

    必须用**分词器本身**来挑词，不能用正则切连续中文片段 ——
    正则会切出跨词边界的碎片（如「业协会会费收缴办」），这类串不是词，
    分词器对它们的切法与对正文的切法不一致，检索就不一定能召回。

    取「查询侧 token」里最长的几个：查询侧用的是精确模式，
    精确模式的 token 一定也是搜索引擎模式 token 的子集，
    因此用它做检索一定能命中索引。

    Args:
        source: 文档 Markdown 源码。
        count: 取几个候选词。

    Returns:
        候选词列表（去重后按长度降序）。
    """
    seen: set[str] = set()
    candidates: list[str] = []
    for token in tokenize_query(source):
        if len(token) < 2 or token in seen:
            continue
        seen.add(token)
        candidates.append(token)
    candidates.sort(key=len, reverse=True)
    return candidates[:count]


def sample_documents(
    documents: list[dict[str, object]],
    count: int,
) -> list[dict[str, object]]:
    """按等距方式抽取代表性子集。

    直接取前 N 篇会偏向同一批文档（存量库按 id 顺序入库，
    同一空间的文档连号），基准就只覆盖了一种内容形态。
    等距抽样能覆盖不同空间、不同长度、不同结构的文档。

    Args:
        documents: 全部文档。
        count: 期望抽取的数量。

    Returns:
        抽取出的文档（保持原顺序）。
    """
    total = len(documents)
    if count >= total:
        return documents
    if count <= 0:
        return []
    step = total / count
    picked: list[dict[str, object]] = []
    seen: set[int] = set()
    for index in range(count):
        position = int(index * step)
        while position in seen and position < total - 1:
            position += 1
        seen.add(position)
        picked.append(documents[position])
    return picked


def generate(
    db_path: Path,
    out_dir: Path,
    limit: int | None = None,
    sample: int | None = None,
    overwrite: bool = False,
) -> int:
    """生成 golden 基准文件。

    Args:
        db_path: 存量库路径。
        out_dir: 输出目录。
        limit: 最多导出多少篇；``None`` 表示全部。
        sample: 等距抽取多少篇（与 ``limit`` 同时给时以 ``sample`` 为准）。
        overwrite: 是否覆盖已有基准文件。

    Returns:
        实际写出的文件数。
    """
    # 插件注册在应用启动时执行，脚本是独立进程，需显式注册一次
    register_all()
    renderer = get_default_renderer()
    if renderer is None:
        raise RuntimeError("渲染器未注册")

    out_dir.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    try:
        documents = fetch_documents(conn)
    finally:
        conn.close()

    if sample is not None:
        documents = sample_documents(documents, sample)
    if limit is not None:
        documents = documents[:limit]

    written = 0
    for document in documents:
        identify = str(document["identify"] or "")
        name = str(document["document_name"] or "")
        stem = f"{document['document_id']}_{sanitize(identify or name)}"

        md_file = out_dir / f"{stem}.md"
        html_file = out_dir / f"{stem}.html"
        toc_file = out_dir / f"{stem}.toc.json"
        retrieval_file = out_dir / f"{stem}.retrieval.json"

        if not overwrite and html_file.exists():
            logger.info("跳过已有基准：%s", stem)
            continue

        source = str(document["markdown"])
        html = renderer.render(source)
        toc = renderer.render_toc(source)
        keywords = extract_keywords(source)

        md_file.write_text(source, encoding="utf-8")
        html_file.write_text(html, encoding="utf-8")
        toc_file.write_text(
            json.dumps(toc, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        retrieval_file.write_text(
            json.dumps(
                {
                    "document_id": document["document_id"],
                    "identify": identify,
                    "keywords": keywords,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        written += 4
        logger.info("已导出基准：%s", stem)

    logger.info("共导出 %s 个文件到 %s", written, out_dir)
    return written


def main() -> int:
    """命令行入口。"""
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    parser = argparse.ArgumentParser(description="从存量库导出 golden 基准文件")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="存量库路径")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="输出目录")
    parser.add_argument("--limit", type=int, default=None, help="最多导出多少篇")
    parser.add_argument(
        "--sample",
        type=int,
        default=60,
        help="等距抽取多少篇（默认 60；传 0 表示全部导出）",
    )
    parser.add_argument("--overwrite", action="store_true", help="覆盖已有基准文件")
    args = parser.parse_args()

    sample = args.sample if args.sample and args.sample > 0 else None

    try:
        generate(
            db_path=Path(args.db),
            out_dir=Path(args.out),
            limit=args.limit,
            sample=sample,
            overwrite=args.overwrite,
        )
    except (FileNotFoundError, RuntimeError) as exc:
        logger.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
