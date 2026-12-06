"""agent 服务入口：创建独立 FastAPI 应用、注册全局异常处理器与路由。

与 per_doc 后端是两个**独立进程、独立依赖**的应用（规则 A1 / A2）：
    - 独立端口（默认 8382，与 per_doc 的 8281 隔离）
    - 独立配置前缀（``AGENT_``）
    - 独立依赖（langchain / langgraph 不进 per_doc 镜像）
    - 只信任来自 per_doc 的请求（共享密钥 + 只监听本机/内网，规则 A5）

业务路由在 ``app.api.router`` 统一挂载。

**M3 的装配顺序**（有依赖，不能乱）：

```text
1. Skills          —— 独立、自洽，最先装
2. 智能体定义      —— 依赖目录扫描，失败即拒绝启动
3. 会话持久化      —— 图的 checkpointer
4. 索引同步任务    —— M2 的产物，独立于智能体
5. 审批清理任务    —— 依赖 store
```

**为什么智能体定义非法就拒绝启动**：智能体定义决定了这个智能体
「会用什么工具、能写什么」。一个写错的 YAML 会让智能体**以错误的能力运行**
（比如本该只读却挂了写工具）—— 那比启动失败危险得多。
"""

from __future__ import annotations

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.agents.bootstrap import bootstrap_agents
from app.api.index import get_service
from app.api.router import api_router
from app.core.config import settings
from app.core.exceptions import AgentError
from app.core.logging import setup_logging
from app.graph.checkpointer import manager as checkpointer_manager
from app.retrieval.sync import IndexSyncWorker
from app.skills.bootstrap import bootstrap_skills

setup_logging()
logger = logging.getLogger(__name__)

# 智能体定义目录
AGENTS_DIR = Path(__file__).resolve().parent.parent / "agents"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """应用生命周期：启动时装配各项能力，关闭时释放资源。

    **严格模式**：``SKILL.md`` 或智能体定义格式非法时**让服务起不来** ——
    配置由运维直接编辑，格式错误几乎总是笔误，
    静默跳过会变成「我明明写了却不生效」这种极难排查的问题。

    **索引同步任务**（M2）：启动时做一次全量校验，
    之后按周期轮询重建过期的文档 —— 这是「通知丢失」时的兜底（方案 §4.6.3）。
    """
    bootstrap_skills(strict=True)
    bootstrap_agents(AGENTS_DIR, strict=True)

    # checkpointer 必须在**主事件循环**里建立连接 ——
    # AsyncSqliteSaver 记录创建它的事件循环，同步接口（列会话 / 删会话）
    # 靠它把调用转发回事件循环。在别的循环里建会导致同步调用死锁。
    await checkpointer_manager.start()

    worker: IndexSyncWorker | None = None
    try:
        service = get_service()
        worker = IndexSyncWorker(service)
        # 启动校验放到后台线程：它要访问 per_doc，做成同步会让
        # agent 的启动时间取决于 per_doc 是否可达 ——
        # per_doc 挂了不该拖住 agent 的启动。
        threading.Thread(
            target=worker.startup_check, name="index-startup-check", daemon=True
        ).start()
        worker.start()
    except Exception:  # noqa: BLE001 - 索引任务启动失败不应阻止服务启动
        logger.exception("索引同步任务启动失败（检索将退回纯关键词路）")

    try:
        yield
    finally:
        if worker is not None:
            worker.stop()
        await checkpointer_manager.stop()


app = FastAPI(
    title="per_doc Agent Service",
    version="0.1.0",
    description="per_doc 智能体服务：检索增强问答、工具调用、Skills 执行",
    debug=settings.debug,
    lifespan=lifespan,
)

# 业务路由统一挂载
app.include_router(api_router)


@app.exception_handler(AgentError)
async def handle_agent_error(request: Request, exc: AgentError) -> JSONResponse:
    """把业务异常转换为统一响应体，不暴露堆栈与内部细节。"""
    logger.info("业务异常 %s %s -> %s", request.method, request.url.path, exc.code)
    return JSONResponse(status_code=exc.http_status, content=exc.to_dict())


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """把 Pydantic 校验错误转换为统一响应体。

    ``exc.errors()`` 的 ``ctx`` 中可能含有原始异常对象，无法 JSON 序列化，
    必须转成字符串后再返回，否则序列化阶段会抛出二次异常。
    """
    return JSONResponse(
        status_code=422,
        content={"code": 4000, "message": "参数校验失败", "detail": _safe_errors(exc)},
    )


@app.exception_handler(StarletteHTTPException)
async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """把框架级 HTTP 异常也收敛到统一响应结构。"""
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.status_code * 10, "message": str(exc.detail), "detail": None},
    )


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    """健康检查，供启动脚本与探活使用。

    **不要求服务间密钥** —— 探针需要能在无凭据的情况下确认进程存活。
    它只返回「进程活着」，不泄露任何配置或内部状态。
    """
    return {"status": "ok", "app": settings.service_name}


def _safe_errors(exc: RequestValidationError) -> list[dict[str, object]]:
    """把校验错误转换成可 JSON 序列化的结构。"""
    safe: list[dict[str, object]] = []
    for error in exc.errors():
        item: dict[str, object] = {
            "loc": [str(part) for part in error.get("loc", ())],
            "msg": str(error.get("msg", "")),
            "type": str(error.get("type", "")),
        }
        context = error.get("ctx")
        if isinstance(context, dict):
            item["ctx"] = {key: str(value) for key, value in context.items()}
        safe.append(item)
    return safe
