"""审批超时清理任务。

**为什么需要**：审批单挂起后如果一直没人处理，会堆积成僵尸状态。
到期自动拒绝，让文档库的「待确认」列表保持干净。

**为什么是守护线程而不是线程池**：``ThreadPoolExecutor`` 的工作线程
**非守护**，解释器退出时会等它们结束 —— 而审批清理要等下一个周期才结束，
会让服务「退不出去」。M2 的索引同步已经踩过这个坑。

**扫描周期**：默认 5 分钟。审批 TTL 是小时级，5 分钟的粒度足够 ——
过期早几分钟或晚几分钟没有实际区别。
"""

from __future__ import annotations

import logging
import threading

from app.approvals.repository import ApprovalStore

logger = logging.getLogger(__name__)

# 默认扫描周期（秒）
DEFAULT_INTERVAL = 300


class ApprovalSweeper:
    """审批超时清理器。

    Attributes:
        store: 审批仓储。
        interval: 扫描周期（秒）。
    """

    def __init__(self, store: ApprovalStore, *, interval: int = DEFAULT_INTERVAL) -> None:
        """初始化清理器。

        Args:
            store: 审批仓储。
            interval: 扫描周期（秒）。
        """
        self._store = store
        self._interval = max(30, interval)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._accounts: set[str] = set()

    @property
    def running(self) -> bool:
        """是否在运行。"""
        return self._thread is not None and self._thread.is_alive()

    def track(self, account: str) -> None:
        """登记一个账号（其审批单会被纳入扫描）。

        **为什么需要显式登记**：审批单按命名空间隔离，
        清理器不可能凭空知道有哪些账号 —— 除非它能列出所有命名空间。
        登记法更简单，也避免了「清理器能读到别人账号的数据」。

        Args:
            account: 账号。
        """
        if account:
            self._accounts.add(account)

    def sweep_once(self) -> int:
        """执行一次扫描。

        Returns:
            过期并被拒绝的审批单数。
        """
        expired = 0
        for account in list(self._accounts):
            try:
                for record in self._store.list_pending(account, limit=200):
                    if not record.is_expired():
                        continue
                    updated = self._store.expire(account, record.approval_id)
                    if updated is not None:
                        expired += 1
            except Exception:  # noqa: BLE001 - 单个账号失败不影响其余
                logger.warning("扫描账号 %s 的审批单失败", account, exc_info=True)
        if expired:
            logger.info("已自动拒绝 %d 个超时审批单", expired)
        return expired

    def start(self) -> None:
        """启动后台线程。"""
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="approval-sweeper", daemon=True)
        self._thread.start()
        logger.info("审批清理任务已启动（周期 %s 秒）", self._interval)

    def stop(self) -> None:
        """停止后台线程。"""
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=5)
        self._thread = None

    def _loop(self) -> None:
        """后台循环。"""
        while not self._stop.wait(self._interval):
            try:
                self.sweep_once()
            except Exception:  # noqa: BLE001 - 清理失败不应让线程退出
                logger.exception("审批清理任务异常")


__all__ = ["DEFAULT_INTERVAL", "ApprovalSweeper"]
