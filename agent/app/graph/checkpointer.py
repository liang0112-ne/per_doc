"""会话持久化：LangGraph checkpointer 的生命周期管理。

**为什么需要 checkpointer**：多轮对话要记住「上一轮说了什么」，
而中断（审批挂起）后要能**恢复**。这两件事都靠 checkpointer ——
它是 LangGraph 持久化「图状态」的机制。

**为什么用 SQLite 而不是内存**：内存版重启就没了，
而「会话历史」是对用户有价值的数据。SQLite 零依赖、单文件、备份方便。

**为什么单独一个文件而不是与业务库同库**：agent 服务与 per_doc 后端是
**两个独立进程、两个独立数据库**（规则 A3）。agent 不直连 per_doc 库，
per_doc 也不 import agent 的包。

    10|**线程隔离**：``thread_id = f"{account}:{conversation_id}"`` ——
不同账号即使 conversation_id 相同也不会串号。这是**会话隔离的物理保证**。

**为什么必须用异步版 saver（``AsyncSqliteSaver``）**：对话接口走的是
``agent.astream(...)``（**异步**流式），LangGraph 在异步路径上调用
``checkpointer.aget_tuple``。同步的 ``SqliteSaver`` 显式抛出
``NotImplementedError: The SqliteSaver does not support async methods`` ——
这不是「能降级」的错误，而是**每次对话都会 500**。

同步的 ``SqliteSaver`` 只在**同步**接口（列会话、删会话）里用得上；
而 ``AsyncSqliteSaver`` 的同步方法（如 ``list`` / ``delete_thread``）
会通过 ``run_coroutine_threadsafe`` 转发到事件循环 —— 因此
**一个异步 saver 同时覆盖了同步与异步两条路径**。
"""

from __future__ import annotations

import logging
import threading
from typing import Any

import aiosqlite
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.core.config import settings

logger = logging.getLogger(__name__)


def build_thread_id(account: str, conversation_id: str) -> str:
    """构造线程标识。

    **为什么必须带账号**：``conversation_id`` 是前端生成的，
    不同用户可能撞号。不带账号会导致「A 的会话内容出现在 B 的对话里」——
    这是权限事故，而不只是 bug。

    Args:
        account: 账号。
        conversation_id: 会话标识。

    Returns:
        线程标识。
    """
    return f"{account or 'guest'}:{conversation_id}"


def parse_thread_id(thread_id: str) -> tuple[str, str]:
    """拆解线程标识。

    **为什么要小心「没有冒号」的情况**：``partition`` 在没找到分隔符时
    会把整个串当作第一段 —— 于是 ``"no-colon"`` 会被解析成
    ``账号="no-colon", 会话=""``。这会让会话列表把**别人的线程**
    当成自己的账号下的会话列出来（越权）。

    因此这里显式判断：**必须有冒号且两侧都非空**，
    否则一律退回 ``("guest", "")`` —— 宁可认不出这个线程，
    也不能认错成别人的。

    Args:
        thread_id: 线程标识。

    Returns:
        ``(账号, 会话标识)``；格式不符时账号为 ``guest``、会话为空串。
    """
    account, separator, conversation_id = (thread_id or "").partition(":")
    if not separator or not account or not conversation_id:
        return ("guest", "")
    return (account, conversation_id)


class CheckpointerManager:
    """checkpointer 的生命周期管理器。

    **为什么要自己管而不是直接用**：``AsyncSqliteSaver`` 需要一个
    **长连接**（``aiosqlite.Connection``），且连接绑定在**创建它的事件循环**上。
    FastAPI 的异步接口跑在 uvicorn 的主事件循环里，而同步接口跑在线程池里 ——
    所以连接必须在**主事件循环**里创建（否则 ``AsyncSqliteSaver`` 记录的
    ``self.loop`` 与实际运行循环不一致，同步方法会死锁）。

    因此本管理器在**启动时**（lifespan 的 async 上下文里）建立连接，
    在**关闭时**关闭它 —— 两次都发生在主事件循环里。

    Attributes:
        _saver: 实际的 saver。
        _connection: aiosqlite 连接。
        _lock: 创建锁。
    """

    def __init__(self) -> None:
        """初始化管理器（尚未建立连接）。"""
        self._saver: AsyncSqliteSaver | None = None
        self._connection: aiosqlite.Connection | None = None
        self._lock = threading.Lock()

    async def start(self) -> AsyncSqliteSaver:
        """建立连接并初始化表结构。

        **必须在主事件循环里调用**：``AsyncSqliteSaver`` 在构造时记录
        当前事件循环，同步方法（``list`` / ``delete_thread``）靠它转发。
        在别的事件循环里创建会让同步调用永远等不到结果。

        Returns:
            saver 实例。
        """
        with self._lock:
            if self._saver is not None:
                return self._saver
            settings.db_file.parent.mkdir(parents=True, exist_ok=True)
            connection = await aiosqlite.connect(str(settings.db_file))
            saver = AsyncSqliteSaver(connection)
            await saver.setup()
            self._connection = connection
            self._saver = saver
            logger.info("会话持久化已就绪 (%s)", settings.db_file.name)
            return saver

    async def stop(self) -> None:
        """关闭连接（应用关闭时调用）。"""
        with self._lock:
            if self._connection is not None:
                try:
                    await self._connection.close()
                except Exception:  # noqa: BLE001 - 关闭失败不应阻止进程退出
                    logger.warning("关闭会话库连接失败", exc_info=True)
            self._connection = None
            self._saver = None

    def get(self) -> AsyncSqliteSaver | None:
        """取当前的 saver。

        Returns:
            saver；尚未启动时返回 ``None``。
        """
        return self._saver

    @property
    def enabled(self) -> bool:
        """是否已就绪。"""
        return self._saver is not None


# 进程级管理器
manager = CheckpointerManager()


def get_checkpointer() -> Any | None:
    """取当前 checkpointer。

    Returns:
        saver；尚未启动时返回 ``None``。
    """
    return manager.get()


__all__ = [
    "CheckpointerManager",
    "build_thread_id",
    "get_checkpointer",
    "manager",
    "parse_thread_id",
]
