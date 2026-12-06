"""渲染接口。

- ``POST /api/render/preview``  Markdown 预览渲染（编辑器实时预览）

本层只做参数解析 → 调 service → 组装响应，不写 ORM 查询、不做事务。
文档的「重新渲染并发布」接口属文档域，挂在 ``api/documents.py`` 上。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.deps import current_user_optional
from app.models.member import Member
from app.schemas.document import RenderResultOut
from app.services import render_service

router = APIRouter(tags=["render"])


class MarkdownPreviewIn(BaseModel):
    """Markdown 预览请求体。"""

    markdown: str = Field(default="", description="Markdown 源码")
    toc: bool = Field(default=False, description="是否附带标题目录")


@router.post("/render/preview", response_model=RenderResultOut)
def preview_markdown(
    payload: MarkdownPreviewIn,
    _member: Member | None = Depends(current_user_optional),
) -> RenderResultOut:
    """把 Markdown 渲染为 HTML，用于编辑器的实时预览。

    预览是纯计算，不落库，因此不需要 CSRF；
    但渲染开销由插件实现控制，避免被当作渲染服务滥用。
    """
    html = render_service.render_markdown(payload.markdown, {"toc": payload.toc})
    toc = render_service.render_toc(payload.markdown) if payload.toc else []
    return RenderResultOut(html=html, toc=toc)
