"""HTTP 边界层。

每个业务域一个 router 模块，统一在此汇总挂载到应用。
本层只做参数解析、校验、调用 service、组装响应：
- 禁止写 ORM 查询
- 禁止 ``db.commit()``（事务边界在 service）
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api import (
    admin,
    admin_agent,
    admin_agent_skills,
    agent,
    attachments,
    auth,
    documents,
    export,
    history,
    internal_agent,
    internal_retrieval,
    options,
    render,
    search,
    spaces,
    tree,
)

api_router = APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(spaces.router)
api_router.include_router(tree.router)
api_router.include_router(documents.router)
api_router.include_router(history.router)
api_router.include_router(render.router)
api_router.include_router(search.router)
api_router.include_router(attachments.router)
api_router.include_router(export.router)
api_router.include_router(options.router)
api_router.include_router(admin.router)
# 智能体配置后台（模型档案 / 检索 / 记忆等分组配置）
api_router.include_router(admin_agent.router)
# Skills 管理（用户私有 Skill / 市场安装）
api_router.include_router(admin_agent_skills.router)
# 智能体代理层（用户侧）—— 前端只与 per_doc 交互
api_router.include_router(agent.router)
# 内部通道（agent 服务回写）—— 独立前缀，只对服务开放
api_router.include_router(internal_agent.router)
# 内部通道（agent 回写派生索引：切片 / 向量）—— 失败语义与业务回写不同，独立成 router
api_router.include_router(internal_retrieval.router)

__all__ = ["api_router"]
