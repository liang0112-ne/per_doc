"""索引同步的后台任务（自愈）。

**三种自愈触发**（方案 §4.6.3）：

| 方式 | 机制 | 可靠性 | 触发时机 |
|---|---|---|---|
| ① 主动通知 | per_doc 保存后回调 agent | 高 | 主路径 |
| ② 兜底轮询 | 本模块的周期任务 | 中 | 通知丢失时 |
| ③ 启动校验 | 进程启动时全量比对 | 高 | 服务重启后 |

**为什么②③必须有**：通知是 HTTP，可能因为 agent 服务当时没起来而丢失。
索引是**派生数据**，丢了必须能自己恢复 —— 这与 per_doc 侧
``ensure_index`` / ``rebuild_index`` 的设计哲学一致。

**为什么用内容哈希而不是时间戳**：时间戳受事务提交顺序影响，
边界情况会误判；内容哈希精确，且「改了又改回原样」时索引依然有效。
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from app.retrieval.service import RetrievalService

logger = logging.getLogger(__name__)

# 轮询间隔（秒）
DEFAULT_POLL_INTERVAL = 300

# 单次轮询最多重建多少篇文档（防止一次性重建拖垮服务）
MAX_REBUILD_PER_ROUND = 50


class IndexSyncWorker:
    """索引同步后台任务。

    Attributes:
        interval: 轮询间隔（秒）。
    """

    def __init__(
        self,
        service: RetrievalService,
        *,
        interval: int = DEFAULT_POLL_INTERVAL,
    ) -> None:
        """初始化后台任务。

        Args:
            service: 检索服务。
            interval: 轮询间隔（秒）。
        """
        self._service = service
        self._interval = max(30, interval)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def start(self) -> None:
        """启动后台任务（幂等）。"""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="index-sync-worker", daemon=True
        )
        self._thread.start()
        logger.info("索引同步任务已启动 (interval=%ss)", self._interval)

    def stop(self) -> None:
        """停止后台任务。"""
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=5)
        self._thread = None

    def _run(self) -> None:
        """轮询主循环。"""
        while not self._stop.is_set():
            # 用 wait 而不是 sleep：stop() 能立刻唤醒它，不必等满一个周期
            if self._stop.wait(self._interval):
                break
            try:
                self.sync_once()
            except Exception:  # noqa: BLE001 - 单轮失败不影响后续轮次
                logger.exception("索引同步轮询失败")

    def sync_once(self) -> int:
        """执行一轮同步。

        1. 找出索引已过期的文档；
        2. 逐篇重建；
        3. 刷新内存向量索引。

        **拉取过期列表失败时抛错**：调用方（轮询循环）会记录并等下轮重试。
        静默返回 0 会让「per_doc 挂了」看起来像「一切正常」。

        Returns:
            本轮重建的文档数。

        Raises:
            UpstreamError: 拉取过期文档列表失败。
        """
        stale = self._service.stale_documents()
        if not stale:
            return 0

        targets = stale[:MAX_REBUILD_PER_ROUND]
        if len(stale) > len(targets):
            logger.info(
                "待重建文档 %s 篇，本轮只处理 %s 篇（其余下轮继续）",
                len(stale),
                len(targets),
            )

        rebuilt = 0
        for document_id in targets:
            try:
                count = self._service.reindex_document(document_id)
                rebuilt += 1
                logger.info("索引重建完成 (document_id=%s, chunks=%s)", document_id, count)
            except Exception:  # noqa: BLE001 - 单篇失败不影响其余文档
                logger.exception("索引重建失败 (document_id=%s)", document_id)

        if rebuilt:
            self._service.refresh_vector_index()
        return rebuilt

    def startup_check(self) -> dict[str, Any]:
        """启动时的全量校验。

        **校验什么**：per_doc 侧的文档数与 agent 侧的切片数是否匹配。
        差距过大说明索引不完整（首次部署、迁移、agent 长时间未运行）。

        **为什么在后台线程做**：校验要访问 per_doc，可能是网络往返。
        放在启动路径上同步做，会让 agent 的启动时间取决于 per_doc
        是否可达 —— per_doc 挂了不该拖住 agent 的启动。

        Args:
            无。

        Returns:
            校验结果字典（``ok`` / ``chunks`` / ``stale`` / ``message``）。
        """
        try:
            stale = self._service.stale_documents()
        except Exception:  # noqa: BLE001 - 校验失败不应阻止服务启动
            logger.exception("启动校验失败")
            return {"ok": False, "chunks": 0, "stale": 0, "message": "校验失败"}

        try:
            self._service.refresh_vector_index()
        except Exception:  # noqa: BLE001 - 向量拉取失败不影响服务启动
            logger.exception("启动时拉取向量失败")

        chunks = self._service.vector_index_size
        result = {
            "ok": True,
            "chunks": chunks,
            "stale": len(stale),
            "message": "索引校验完成",
        }
        if stale:
            logger.info("启动校验发现 %s 篇文档索引过期，将由轮询任务重建", len(stale))
        else:
            logger.info("启动校验完成 (chunks=%s)", chunks)
        return result


__all__ = ["DEFAULT_POLL_INTERVAL", "MAX_REBUILD_PER_ROUND", "IndexSyncWorker"]
