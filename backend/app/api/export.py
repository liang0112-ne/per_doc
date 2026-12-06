"""导出接口。

只做「参数解析 → 校验 → 调 service → 组装响应」，
ORM 查询与导出编排都在 ``app.services.export_service`` 中。

接口清单：
- ``GET  /api/export/formats``          查询可用的导出格式
- ``GET  /api/spaces/{key}/export``      导出整个文档库为 PDF
- ``GET  /api/spaces/{key}/documents/{id}/export``  导出单个文档为 PDF

权限口径与文档库可见性保持一致：
公开库任何人可导出，私有库需登录或已提交访问密码。

导出是**只读**操作，因此不要求 CSRF Token。
"""

from __future__ import annotations

import logging
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import get_db, require_login_if_configured
from app.core.session import read_granted_space_ids
from app.models.member import Member
from app.schemas.export import ExportFormatOut
from app.services import document_service, export_service, space_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["export"])


@router.get("/export/formats", response_model=ExportFormatOut)
def list_export_formats() -> ExportFormatOut:
    """查询当前可用的导出格式。

    前端据此决定是否显示「导出」按钮，避免用户点了才报错。
    """
    formats = export_service.list_export_formats()
    return ExportFormatOut(enabled=export_service.is_enabled(), formats=formats)


@router.get("/spaces/{key}/export")
def export_space(
    key: str,
    request: Request,
    db: Session = Depends(get_db),
    member: Member | None = Depends(require_login_if_configured),
) -> Response:
    """导出整个文档库为 PDF。"""
    space = space_service.require_space(db, key)
    granted = read_granted_space_ids(request.cookies.get(settings.access_cookie_name))
    space_service.require_readable(space, member, granted)

    content = export_service.export_space_pdf(db, space)
    return _pdf_response(content, f"{space.space_name}.pdf")


@router.get("/spaces/{key}/documents/{document_id}/export")
def export_document(
    key: str,
    document_id: int,
    request: Request,
    db: Session = Depends(get_db),
    member: Member | None = Depends(require_login_if_configured),
) -> Response:
    """导出单个文档为 PDF。"""
    space = space_service.require_space(db, key)
    granted = read_granted_space_ids(request.cookies.get(settings.access_cookie_name))
    space_service.require_readable(space, member, granted)

    document = document_service.require_document(db, space.space_id, document_id)
    content = export_service.export_document_pdf(db, space, document)
    return _pdf_response(content, f"{document.document_name}.pdf")


def _pdf_response(content: bytes, file_name: str) -> Response:
    """把 PDF 字节包装成下载响应。

    中文文件名需要百分号编码，否则部分浏览器会截断或乱码。
    """
    quoted = quote(file_name)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
            "Content-Length": str(len(content)),
        },
    )
