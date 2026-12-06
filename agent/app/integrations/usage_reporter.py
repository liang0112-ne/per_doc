"""agent → per_doc 的**内部回写**通道（token 用量上报）。

**与工具调用的区别**：

| | 工具调用 | 内部回写 |
|---|---|---|
| 目的 | 取数据（读文档） | 写数据（记审计） |
| 鉴权 | 透传调用者 session Cookie | **共享密钥**（``X-Agent-Token``） |
| 身份 | 调用者的身份 | agent 服务自身 |

**为什么回写用共享密钥而不是透传 Cookie**：这是**服务对服务**的写入，
不是「某个用户在看文档」。透传用户 Cookie 反而会让 per_doc 把这条记录
归到某个用户头上 —— 语义错误。

**为什么不用透传 Cookie 的另一个理由**：用量记录包含**全站**的调用，
不只属于发起对话的那个用户。归属应该是「agent 服务」，
而操作者信息由 agent 侧在载荷里显式带上。

**失败不阻断**：用量上报是**旁路**行为 —— 上报失败不该让用户的问答失败。
因此本模块的所有方法都**吞掉异常**，只记日志。

**依赖方向**：本模块依赖 ``app.integrations.per_doc_client``（复用其 HTTP 封装），
不反向依赖 —— 符合 ``integrations → core`` 的单向约定。
"""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import settings
from app.integrations.per_doc_client import PerDocClient

logger = logging.getLogger(__name__)

# 内部回写通道的路径（per_doc 侧）
USAGE_PATH = "/api/internal/agent/usage"


class UsageReporter:
    """把 token 用量上报给 per_doc。

    Attributes:
        client: per_doc HTTP 客户端；为空时按配置创建。
    """

    def __init__(self, client: PerDocClient | None = None) -> None:
        """初始化上报器。

        Args:
            client: per_doc 客户端；为空时按配置创建。
        """
        self._client = client if client is not None else PerDocClient()

    @property
    def client(self) -> PerDocClient:
        """当前使用的 per_doc 客户端。"""
        return self._client

    def report(self, payload: dict[str, Any]) -> bool:
        """上报一次用量。

        Args:
            payload: 用量载荷（形状见 ``md_logs`` 表的 ``action=agent_chat`` 约定；
                具体结构随 M3 的 ``app.llm.usage`` 重建）。

        Returns:
            是否上报成功。失败时返回 ``False``，**不抛异常** ——
            用量上报是旁路行为，失败不该影响用户的问答。
        """
        try:
            response = self._client.request(
                "POST",
                USAGE_PATH,
                headers={settings.token_header_name: settings.service_token},
                json=payload,
            )
        except Exception as exc:  # noqa: BLE001 - 上报失败不阻断主流程
            logger.warning("上报 token 用量失败：%s", type(exc).__name__)
            return False

        if response.status_code >= 400:
            logger.warning(
                "per_doc 拒绝了用量上报（HTTP %s）：%s",
                response.status_code,
                _safe_detail(response),
            )
            return False

        logger.info("token 用量已上报：%s", payload.get("total_tokens"))
        return True


def _safe_detail(response: Any) -> str:
    """取响应体的简短描述（不整段打印，避免日志过长）。"""
    try:
        return str(response.json())[:200]
    except Exception:  # noqa: BLE001 - 响应体可能不是 JSON
        return "<无法解析的响应体>"


__all__ = ["USAGE_PATH", "UsageReporter"]
