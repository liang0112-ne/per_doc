"""索引同步的通知方（per_doc → agent）。

**为什么通知是「尽力而为」**：索引是派生数据，能靠轮询与启动校验自愈。
通知只是把「一致化的延迟」从「下次轮询周期」压到「秒级」，
因此**通知失败绝不能影响用户的保存操作**。

**触发点**挂在现有的 service 钩子上（方案 §4.6.1）——
与全文索引同步在**完全相同的位置**，不新增钩子、不改调用模式：

```text
document_service 事务提交
   ↓
search_service.index_document(...)          ← 现有 FTS5 索引（同步，毫秒级）
   ↓
agent_index_notify.notify_document_changed(...)  ← ★ 本模块：通知 agent
```

**为什么通知必须异步**：agent 收到通知后会**回头**读 per_doc 的文档正文并重建索引，
整个过程（切片 + 嵌入 + 回写）要几百毫秒到几秒。若同步等待，
用户的保存请求会被拖到同样的时长 —— 保存是高频操作，不能被后台任务拖慢。

**为什么用守护线程而不是线程池**：``ThreadPoolExecutor`` 的工作线程是
**非守护线程**，解释器退出时会等它们跑完。若此时有一个 HTTP 请求
正卡在超时上，**进程就退不出去了** —— pytest 会挂在那里直到超时。
守护线程不会阻塞退出，这正是这里需要的语义。

**为什么通知必须在 commit 之后**：事务未提交时 agent 读到的还是旧正文，
索引就成了「旧内容的新索引」。
"""

from __future__ import annotations

import contextlib
import logging
import threading

from app.clients.agent_client import AgentClient

logger = logging.getLogger(__name__)

# 通知用的短超时（秒）
#
# **为什么比默认短**：通知是「让一致性更快」的优化，不是正确性依赖。
# per_doc 不可达时应该快速放弃（索引会靠轮询自愈），
# 而不是让后台线程在超时上干等 —— 后台线程卡太久会堆积。
NOTIFY_TIMEOUT = 5

# 已在途的通知计数（用于优雅关闭时等待完成）
_inflight = 0
_inflight_lock = threading.Lock()


def notify_document_changed(document_ids: list[int]) -> None:
    """异步通知 agent 服务重建这些文档的索引。

    **不阻塞调用方**：立即返回，实际通知在后台守护线程完成。

    Args:
        document_ids: 变更的文档 id 列表。
    """
    _submit(document_ids)


def notify_document_deleted(document_ids: list[int]) -> None:
    """异步通知 agent 服务删除这些文档的索引。

    Args:
        document_ids: 删除的文档 id 列表。
    """
    _submit(document_ids)


def _submit(document_ids: list[int]) -> None:
    """把通知任务投递给后台守护线程。

    Args:
        document_ids: 文档 id 列表。
    """
    if not document_ids:
        return
    ids = list(document_ids)
    global _inflight
    with _inflight_lock:
        _inflight += 1
    thread = threading.Thread(target=_run, args=(ids,), name="index-notify", daemon=True)
    thread.start()


def _run(document_ids: list[int]) -> None:
    """实际发出通知。

    **这个函数跑在守护线程里，不能让任何异常逃出去**：
    异常会打到 pytest 的日志捕获流上，而那个流可能在测试结束后已被关闭 ——
    于是一个「通知失败」变成了「I/O operation on closed file」，
    表现为**随机的、与本用例无关的测试失败**（实测：每次失败的用例都不同）。

    因此这里把异常处理做到底：既不让异常逃出线程，也不让日志本身再抛。
    """
    global _inflight
    try:
        client = AgentClient(timeout=NOTIFY_TIMEOUT)
        client.notify_index_changed(document_ids)
    except Exception:  # noqa: BLE001 - 通知失败不能影响用户的保存操作
        _safe_warn("通知 agent 重建索引失败（索引将靠轮询自愈）")
    finally:
        with _inflight_lock:
            _inflight -= 1


def _safe_warn(message: str) -> None:
    """打一条警告日志，但**不让日志本身抛异常**。

    **为什么需要**：后台守护线程可能在测试会话结束后才结束，
    此时 pytest 的日志捕获流已经关闭，``logger.warning`` 会抛
    ``ValueError: I/O operation on closed file``。
    那个异常发生在守护线程里，pytest 会把它当成测试失败报出来 ——
    表现为「随机某个用例失败」，极难定位。

    Args:
        message: 警告文案。
    """
    with contextlib.suppress(Exception):  # noqa: BLE001 - 日志失败绝不能影响业务流程
        logger.warning(message)


def flush(timeout: float = 5.0) -> None:
    """等待在途的通知完成（优雅关闭时调用）。

    Args:
        timeout: 最长等待时间（秒）。
    """
    deadline = timeout
    while deadline > 0:
        with _inflight_lock:
            if _inflight == 0:
                return
        threading.Event().wait(0.1)
        deadline -= 0.1


__all__ = [
    "NOTIFY_TIMEOUT",
    "flush",
    "notify_document_changed",
    "notify_document_deleted",
]
