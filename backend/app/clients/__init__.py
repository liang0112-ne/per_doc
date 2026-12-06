"""per_doc → agent 服务的后端适配层（HTTP 客户端）。

**与 per_doc 后端的分层对应**：

| 层 | per_doc 后端 | agent 服务 |
|---|---|---|
| HTTP 边界 | ``app/api/`` | ``app/api/`` |
| 业务编排 | ``app/services/`` | ``app/agents/`` |
| 外部适配 | ``app/clients/`` | ``app/integrations/`` |

**为什么 per_doc 侧有 ``clients/`` 而 agent 侧叫 ``integrations/``**：
per_doc 要访问的外部系统不止 agent（将来还有邮件、对象存储），
用 ``clients/`` 表明「这里是出站调用」；
agent 侧只访问 per_doc 一个系统，用 ``integrations/`` 表明「这里是入站集成」。
命名服务于理解，不强求一致。
"""

from __future__ import annotations

from app.clients.agent_client import AgentClient

__all__ = ["AgentClient"]
