"""持久化后端的注册表。

**规则 B2**：业务代码不判断「是不是 MongoDB」。

**默认后端是 SQLite**（LangGraph 自带的 ``SqliteStore``）——
零外部依赖，且与会话库（checkpointer）同处一个 ``agent.db`` 文件，
备份一次就带走全部状态。

**MongoDB 后端是插槽**：实现 ``BaseStore`` 协议后在这里追加一行注册，
业务代码零改动（规则 B1：接口照 ERP-AGENT 设计，实现可插拔）。
"""

from __future__ import annotations

import threading

from langgraph.store.base import BaseStore
from langgraph.store.sqlite import SqliteStore

from app.backends.registry import BackendRegistry

# 持久化后端注册表
store_registry: BackendRegistry[BaseStore] = BackendRegistry(name="store", default="sqlite")

# 进程级 store 单例：store 内部持有连接，反复创建会漏连接
_store: BaseStore | None = None
_store_lock = threading.Lock()


def _build_sqlite() -> BaseStore:
    """构造默认的 SQLite store。

    **连接选项**：

    - ``check_same_thread=False``：FastAPI 的同步路由跑在线程池里，
      而 store 是进程级单例 —— 连接必然被多线程共用。
    - ``isolation_level=None``：**关闭 Python 层的隐式事务管理**。
      LangGraph 的 ``SqliteStore`` 自己用 ``BEGIN`` 显式开事务，
      而 sqlite3 默认的隐式模式会在执行 ``INSERT`` 时自动开一个事务，
      两者叠加就出现「cannot start a transaction within a transaction」。
      关掉隐式模式后，事务完全由 LangGraph 控制。
    - ``busy_timeout``：并发写时等锁而不是立刻报「database is locked」。
    """
    import sqlite3

    from app.core.config import settings

    settings.db_file.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        str(settings.db_file),
        check_same_thread=False,
        isolation_level=None,
        timeout=30.0,
    )
    return SqliteStore(connection)


store_registry.register("sqlite", _build_sqlite)


def get_store(name: str | None = None) -> BaseStore:
    """按名取持久化后端（默认后端是**进程级单例**）。

    Args:
        name: 后端名；为空时用默认后端。

    Returns:
        store 实例。

    Raises:
        ValueError: 后端未注册。
    """
    global _store
    if name is not None and name != store_registry.default_name:
        # 非默认后端不做单例：它们的生命周期由调用方管理
        return store_registry.create(name)
    with _store_lock:
        if _store is None:
            _store = store_registry.create()
        return _store


def reset_store() -> None:
    """丢弃进程级 store 单例（测试用）。"""
    global _store
    with _store_lock:
        _store = None


__all__ = ["get_store", "reset_store", "store_registry"]
