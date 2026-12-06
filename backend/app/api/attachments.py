"""附件接口。

只做「参数解析 → 校验 → 调 service → 组装响应」，
ORM 查询与事务边界都在 ``app.services.attachment_service`` 中。

接口清单：
- ``POST   /api/attachments``                        上传附件（multipart）
- ``GET    /api/attachments/{id}``                   附件元信息
- ``GET    /api/attachments/{id}/download``          下载附件
- ``DELETE /api/attachments/{id}``                  删除附件
- ``GET    /api/spaces/{key}/attachments``           列出文档库 / 文档下的附件

读写权限与文档库可见性保持一致：
公开库任何人可下载，私有库需登录或已提交访问密码；上传与删除要求登录。
"""

from __future__ import annotations

import logging
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import (
    get_db,
    require_csrf,
    require_login_if_configured,
    require_writer,
)
from app.core.exceptions import PermissionError, ValidationError
from app.core.session import read_granted_space_ids
from app.models.attachment import Attachment
from app.models.member import Member
from app.schemas.attachment import AttachmentListOut, AttachmentOut
from app.services import attachment_service, option_service, space_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["attachments"])

# 一次上传允许的最大字节数，与配置上限保持一致，
# 超出后直接拒绝，避免把超大文件读进内存
_CHUNK_SIZE = 1024 * 1024


@router.post(
    "/attachments",
    response_model=AttachmentOut,
    status_code=201,
)
async def upload_attachment(
    request: Request,
    file: UploadFile = File(description="待上传的文件"),
    space: str = Form(description="所属文档库标识"),
    document_id: int | None = Form(default=None, description="归属文档 id，可为空"),
    db: Session = Depends(get_db),
    operator: Member = Depends(require_writer),
    _csrf: None = Depends(require_csrf),
) -> AttachmentOut:
    """上传附件。

    文件内容按块读取，超过配置的大小上限立即中断，避免内存被大文件占满。
    """
    target = space_service.require_space(db, space)
    data = await _read_upload(db, file)
    attachment = attachment_service.create_attachment(
        db,
        target,
        file.filename or "",
        data,
        operator,
        document_id=document_id,
    )
    return AttachmentOut.model_validate(attachment)


@router.get("/attachments/{attachment_id}", response_model=AttachmentOut)
def get_attachment(
    attachment_id: int,
    request: Request,
    db: Session = Depends(get_db),
    member: Member | None = Depends(require_login_if_configured),
) -> AttachmentOut:
    """读取附件元信息。"""
    attachment = attachment_service.require_attachment(db, attachment_id)
    _require_readable(db, attachment, request, member)
    return AttachmentOut.model_validate(attachment)


@router.get("/attachments/{attachment_id}/download")
def download_attachment(
    attachment_id: int,
    request: Request,
    db: Session = Depends(get_db),
    member: Member | None = Depends(require_login_if_configured),
) -> Response:
    """下载附件内容。

    下载统一走本接口而非静态目录，避免绕过文档库的可见性判定。
    """
    attachment = attachment_service.require_attachment(db, attachment_id)
    _require_readable(db, attachment, request, member)

    content = attachment_service.read_attachment_content(db, attachment)
    # 中文文件名需要百分号编码，否则部分浏览器会截断
    quoted = quote(attachment.file_name)
    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"},
    )


@router.delete("/attachments/{attachment_id}")
def delete_attachment(
    attachment_id: int,
    db: Session = Depends(get_db),
    operator: Member = Depends(require_writer),
    _csrf: None = Depends(require_csrf),
) -> dict[str, bool]:
    """删除附件及其物理文件。

    附件是文档内容的一部分，删除属于内容写操作 —— 权限口径与文档删除（B7）
    一致：仅管理员可删。
    """
    attachment = attachment_service.require_attachment(db, attachment_id)
    attachment_service.delete_attachment(db, attachment)
    return {"success": True}


@router.get("/spaces/{key}/attachments", response_model=AttachmentListOut)
def list_attachments(
    key: str,
    request: Request,
    document_id: int | None = Query(default=None, ge=1, description="按文档过滤"),
    db: Session = Depends(get_db),
    member: Member | None = Depends(require_login_if_configured),
) -> AttachmentListOut:
    """列出文档库下的附件（可按文档过滤）。"""
    target = space_service.require_space(db, key)
    granted = read_granted_space_ids(request.cookies.get(settings.access_cookie_name))
    space_service.require_readable(target, member, granted)

    items = attachment_service.list_attachments(db, target.space_id, document_id)
    return AttachmentListOut(
        total=attachment_service.count_attachments(db, target.space_id, document_id),
        items=[AttachmentOut.model_validate(item) for item in items],
    )


def _require_readable(
    db: Session,
    attachment: Attachment,
    request: Request,
    member: Member | None,
) -> None:
    """校验当前请求者是否有权读取该附件所属的文档库。"""
    target = space_service.get_space_by_id(db, attachment.space_id)
    if target is None:
        raise PermissionError("文档库不存在")
    granted = read_granted_space_ids(request.cookies.get(settings.access_cookie_name))
    space_service.require_readable(target, member, granted)


async def _read_upload(db: Session, file: UploadFile) -> bytes:
    """按块读取上传内容，超过大小上限立即中断。

    上限取自配置项 ``max_upload_size``（后台可改），与 service 层的
    校验口径一致：这里拦住超大请求，service 层拦住绕过上层的调用。

    Raises:
        ValidationError: 文件为空或超过大小上限。
    """
    limit = option_service.get_int(db, "max_upload_size")
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if limit > 0 and total > limit:
            raise ValidationError(f"文件大小超过限制（{limit / 1024 / 1024:.1f}MB）")
        chunks.append(chunk)

    if total == 0:
        raise ValidationError("上传文件为空")
    return b"".join(chunks)
