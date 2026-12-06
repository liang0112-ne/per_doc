"""存量数据源读取。

只负责「从源库读表」，不做任何字段映射与业务判断，
映射规则集中在 ``scripts.migration.mapping``，编排集中在 ``runner``。

为什么用 SQLAlchemy 而不是直接用 ``sqlite3``：

- 方案要求「读取源 SQLite / MySQL 连接串」，用 SQLAlchemy 可让两种源库
  共用一套读取代码，新增 MySQL 只需换连接串，无需改读取逻辑
- MySQL 驱动（``pymysql``）作为可选依赖，未安装时给出明确提示而非
  抛出难以理解的 ImportError

源库表名带前缀（存量实现通过 ``conf.GetDatabasePrefix()`` 控制，默认 ``md_``），
因此表名拼接统一走 :meth:`LegacySource.table_name`。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)

# 默认表前缀，与存量实现的 ``conf.GetDatabasePrefix()`` 默认值一致
DEFAULT_SOURCE_PREFIX = "md_"

# MySQL 驱动缺失时的提示
_MYSQL_DRIVER_HINT = (
    "读取 MySQL 源库需要安装驱动：pip install pymysql（或在连接串中改用 mysql+mysqldb 等其它驱动）"
)


class LegacySource:
    """存量数据源（只读）。

    用法::

        with LegacySource("sqlite:///D:/mindoc/mindoc_db") as source:
            rows = source.fetch_all("members")

    Attributes:
        prefix: 源库表名前缀。
    """

    def __init__(self, url: str, prefix: str = DEFAULT_SOURCE_PREFIX) -> None:
        """初始化数据源。

        Args:
            url: 源库连接串。SQLite 支持传文件路径（自动补 ``sqlite:///``）。
            prefix: 源库表名前缀。

        Raises:
            ValueError: 连接串无法识别。
        """
        self.url = normalize_source_url(url)
        self.prefix = prefix
        self._engine: Engine | None = None

    # ---------- 生命周期 ----------

    def __enter__(self) -> LegacySource:
        """打开连接。"""
        self.connect()
        return self

    def __exit__(self, *_exc_info: object) -> None:
        """关闭连接。"""
        self.close()

    def connect(self) -> Engine:
        """建立连接（惰性）。

        Returns:
            SQLAlchemy Engine。

        Raises:
            ValueError: 连接串无法识别或缺少驱动。
        """
        if self._engine is not None:
            return self._engine
        try:
            self._engine = create_engine(self.url, future=True)
            # 立即建立一次连接，让驱动缺失等错误在此暴露而非首次查询时
            with self._engine.connect():
                pass
        except ModuleNotFoundError as exc:
            raise ValueError(f"{_MYSQL_DRIVER_HINT}（原始错误：{exc}）") from exc
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"无法连接源库：{exc}") from exc
        return self._engine

    def close(self) -> None:
        """关闭连接。"""
        if self._engine is not None:
            self._engine.dispose()
            self._engine = None

    # ---------- 读取 ----------

    def table_name(self, name: str) -> str:
        """拼接带前缀的源表名。"""
        return f"{self.prefix}{name}"

    def has_table(self, name: str) -> bool:
        """判断源库中是否存在某张表。"""
        engine = self.connect()
        inspector = inspect(engine)
        return self.table_name(name) in inspector.get_table_names()

    def fetch_all(
        self,
        name: str,
        columns: list[str] | None = None,
        order_by: str | None = None,
    ) -> list[dict[str, Any]]:
        """读取整张表。

        Args:
            name: 不含前缀的表名。
            columns: 需要读取的列；``None`` 表示全部列。
            order_by: 排序表达式（不含表名）；``None`` 表示不排序。

        Returns:
            行字典列表。

        Raises:
            ValueError: 表不存在。
        """
        table = self.table_name(name)
        engine = self.connect()
        if not self.has_table(name):
            raise ValueError(f"源库中不存在表 {table}")

        select_parts = ", ".join(columns) if columns else "*"
        sql = f"SELECT {select_parts} FROM {table}"  # noqa: S608 - 列名与表名均为代码内常量
        if order_by:
            sql += f" ORDER BY {order_by}"  # noqa: S608 - 同上
        with engine.connect() as connection:
            rows = connection.execute(text(sql)).mappings().all()
        return [dict(row) for row in rows]

    def count(self, name: str) -> int:
        """统计表内行数。"""
        table = self.table_name(name)
        engine = self.connect()
        with engine.connect() as connection:
            value = connection.execute(text(f"SELECT count(*) FROM {table}")).scalar()  # noqa: S608
        return int(value or 0)


def normalize_source_url(url: str) -> str:
    """把用户输入的源库地址规范化为 SQLAlchemy 连接串。

    支持三种写法：

    - 完整连接串（``sqlite:///D:/data.db``、``mysql+pymysql://user:pwd@host/db``）
    - SQLite 文件路径（``D:/data/mindoc_db``）
    - SQLite 文件 URL（``file:///D:/data/mindoc_db``）

    Args:
        url: 用户输入。

    Returns:
        规范化后的连接串。

    Raises:
        ValueError: 输入为空或无法识别。
    """
    raw = (url or "").strip()
    if not raw:
        raise ValueError("源库地址不能为空")

    lowered = raw.lower()
    if "://" in lowered:
        if lowered.startswith("file://"):
            path = raw[len("file://") :].lstrip("/")
            return f"sqlite:///{Path(path).as_posix()}"
        return raw

    if lowered.startswith("mysql") or lowered.startswith("postgres"):
        raise ValueError("数据库类型需要完整连接串，例如 mysql+pymysql://user:pwd@host:3306/db")

    path = Path(raw)
    if not path.exists():
        raise ValueError(f"源库文件不存在：{path}")
    return f"sqlite:///{path.resolve().as_posix()}"
