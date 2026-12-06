"""agent 服务路由统一挂载点。

分组用 ``APIRouter``，在此统一 ``include``（与 per_doc 后端同构的工程习惯）。

路由分组规划（按 AG 模块进度逐步接入）：

| 前缀 | 模块 | 说明 |
|---|---|---|
| （无） | AG1 | 健康检查；受保护的示例路由用于验证服务间鉴权 |
| ``/agent`` | AG8 / AG10 | 智能体清单、对话、审批 |
| ``/agent/index`` | AG14 | 索引重建通知与统计（M2 检索层） |

**M3 接入的路由**：

- ``GET  /agent/agents`` —— 智能体清单
- ``POST /agent/chat`` —— SSE 流式对话
- ``GET  /agent/approvals`` —— 待审批列表
- ``POST /agent/approvals`` —— 提交审批决策

**M3.5 接入的路由**：

- ``GET  /agent/skills`` —— 磁盘 Skill 清单
- ``POST /agent/skills/install`` —— 从 URL 安装（市场下载）
- ``POST /agent/skills/validate`` —— 只校验不上传

**M6 接入的路由**：

- ``GET    /agent/conversations`` —— 会话列表
- ``GET    /agent/conversations/{id}/messages`` —— 会话消息历史
- ``DELETE /agent/conversations/{id}`` —— 删除会话
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.chat import router as chat_router
from app.api.conversations import router as conversations_router
from app.api.index import router as index_router
from app.api.skills import router as skills_router
from app.core.auth import verify_service_token
from app.core.config import settings

api_router = APIRouter()

api_router.include_router(chat_router)
api_router.include_router(conversations_router)
api_router.include_router(index_router)
api_router.include_router(skills_router)


@api_router.get("/agent/auth-probe", tags=["system"])
def auth_probe(_: str = Depends(verify_service_token)) -> dict[str, str]:
    """鉴权探针：仅用于验证服务间密钥链路是否打通。

    业务路由接入后它承担「路由确实挂载 + 密钥确实生效」的自证职责；
    业务路由就位后仍保留，作为鉴权链路的常驻探针。
    """
    return {"status": "ok", "app": settings.service_name}
