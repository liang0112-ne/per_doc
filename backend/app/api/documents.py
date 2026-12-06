"""文档接口。

只做「参数解析 → 校验 → 调 service → 组装响应」，
ORM 查询与事务边界都在 ``app.services.document_service`` 中。

接口清单：
- ``POST   /api/spaces/{key}/documents``            新建文档
- ``GET    /api/spaces/{key}/documents``            文档列表
- ``GET    /api/spaces/{key}/documents/{id}``       文档详情
- ``PUT    /api/spaces/{key}/documents/{id}``       更新文档（乐观锁）
- ``PATCH  /api/spaces/{key}/documents/{id}/rename`` 重命名文档（不校验乐观锁）
- ``DELETE /api/spaces/{key}/documents/{id}``       删除文档（含子节点）
- ``POST   /api/spaces/{key}/documents/{id}/move``   移动 / 调整排序
- ``POST   /api/spaces/{key}/documents/{id}/open``   设置展开状态
- ``POST   /api/spaces/{key}/documents/{id}/publish`` 重新渲染并发布

说明：历史版本相关接口属 B9；渲染预览接口在 ``api/render.py``。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import (
    current_user,
    get_db,
    require_csrf,
    require_login_if_configured,
    require_writer,
)
from app.core.session import read_granted_space_ids
from app.models.member import Member
from app.schemas.document import (
    DocumentCreate,
    DocumentMove,
    DocumentOut,
    DocumentRename,
    DocumentSaveOut,
    DocumentUpdate,
)
from app.services import document_service, render_service, space_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/spaces/{key}/documents", tags=["documents"])


@router.post("", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def create_document(
    key: str,
    payload: DocumentCreate,
    db: Session = Depends(get_db),
    operator: Member = Depends(require_writer),
    _csrf: None = Depends(require_csrf),
) -> DocumentOut:
    """新建文档节点。"""
    space = space_service.require_space(db, key)
    document = document_service.create_document(db, space, payload, operator)
    return DocumentOut.model_validate(document)


@router.get("", response_model=list[DocumentOut])
def list_documents(
    key: str,
    request: Request,
    parent_id: int | None = Query(default=None, ge=0),
    db: Session = Depends(get_db),
    member: Member | None = Depends(require_login_if_configured),
) -> list[DocumentOut]:
    """列出文档库下的文档节点。

    读取权限与文档库一致：默认要求登录；关闭强制登录后，
    公开库任何人可读，私有库需已提交访问密码。
    """
    space = space_service.require_space(db, key)
    granted = read_granted_space_ids(request.cookies.get(settings.access_cookie_name))
    space_service.require_readable(space, member, granted)
    documents = document_service.list_documents(db, space.space_id, parent_id)
    return [DocumentOut.model_validate(document) for document in documents]


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(
    key: str,
    document_id: int,
    request: Request,
    db: Session = Depends(get_db),
    member: Member | None = Depends(require_login_if_configured),
) -> DocumentOut:
    """读取文档详情（含 Markdown 源码）。"""
    space = space_service.require_space(db, key)
    granted = read_granted_space_ids(request.cookies.get(settings.access_cookie_name))
    space_service.require_readable(space, member, granted)
    document = document_service.require_document(db, space.space_id, document_id)
    return DocumentOut.model_validate(document)


@router.put("/{document_id}", response_model=DocumentOut | DocumentSaveOut)
def update_document(
    key: str,
    document_id: int,
    payload: DocumentUpdate,
    lite: bool = Query(
        default=False,
        description="为 true 时只返回轻量响应（不含正文与渲染 HTML），用于高频自动保存",
    ),
    db: Session = Depends(get_db),
    operator: Member = Depends(require_writer),
    _csrf: None = Depends(require_csrf),
) -> DocumentOut | DocumentSaveOut:
    """更新文档内容与名称。

    请求体必须携带 ``version``，与服务端当前版本不一致时返回 409。

    ``lite=true`` 时返回 ``DocumentSaveOut``（只含 id / 名称 / 版本号 / 修改时间），
    供自动保存这类高频调用使用 —— 避免每次都把整篇正文与渲染 HTML 传回浏览器。
    """
    space = space_service.require_space(db, key)
    document = document_service.update_document(db, space, document_id, payload, operator)
    if lite:
        return DocumentSaveOut(
            document_id=document.document_id,
            document_name=document.document_name,
            version=document.version,
            modify_time=document.modify_time,
        )
    return DocumentOut.model_validate(document)


@router.patch("/{document_id}/rename", response_model=DocumentOut)
def rename_document(
    key: str,
    document_id: int,
    payload: DocumentRename,
    db: Session = Depends(get_db),
    operator: Member = Depends(require_writer),
    _csrf: None = Depends(require_csrf),
) -> DocumentOut:
    """重命名文档（不改正文）。

    与 ``PUT /documents/{id}`` 的区别：不校验乐观锁版本号。
    改名是元数据操作，不存在正文那样的竞争场景；强制校验会让
    「树上改个名字」因 version 过期而被 409 拒绝，用户完全无法改名。

    改名后版本号仍会自增 —— 客户端缓存的 version 需要失效，
    否则该文档后续的正文保存会带着过期 version 撞 409。
    """
    space = space_service.require_space(db, key)
    document = document_service.rename_document(
        db, space, document_id, payload.document_name, operator
    )
    return DocumentOut.model_validate(document)


@router.delete("/{document_id}")
def delete_document(
    key: str,
    document_id: int,
    db: Session = Depends(get_db),
    operator: Member = Depends(require_writer),
    _csrf: None = Depends(require_csrf),
) -> dict[str, object]:
    """删除文档及其全部子节点。"""
    space = space_service.require_space(db, key)
    removed = document_service.delete_document(db, space, document_id, operator)
    return {"success": True, "removed": removed}


@router.post("/{document_id}/move", response_model=DocumentOut)
def move_document(
    key: str,
    document_id: int,
    payload: DocumentMove,
    db: Session = Depends(get_db),
    operator: Member = Depends(require_writer),
    _csrf: None = Depends(require_csrf),
) -> DocumentOut:
    """移动文档：换父级或调整同级顺序。"""
    space = space_service.require_space(db, key)
    document = document_service.move_document(db, space, document_id, payload, operator)
    return DocumentOut.model_validate(document)


@router.post("/{document_id}/open", response_model=DocumentOut)
def set_open_state(
    key: str,
    document_id: int,
    is_open: int = Query(ge=0, le=2, description="0 收起 / 1 展开 / 2 空目录"),
    db: Session = Depends(get_db),
    operator: Member = Depends(current_user),
    _csrf: None = Depends(require_csrf),
) -> DocumentOut:
    """设置节点的展开状态。

    展开状态是**浏览偏好**而非内容，普通用户也需要它来展开文档树，
    因此只要求登录、不要求管理员资格。

    注意：该状态存放在文档行上（``md_documents.is_open``），是全站共享的，
    普通用户的展开操作会影响管理员看到的默认视图 —— 这是取舍后的结果，
    换成「按用户分别存储」需要新增一张偏好表，超出当前范围。
    """
    space = space_service.require_space(db, key)
    document = document_service.set_open_state(db, space, document_id, is_open, operator)
    return DocumentOut.model_validate(document)


@router.post("/{document_id}/publish")
def publish_document(
    key: str,
    document_id: int,
    db: Session = Depends(get_db),
    operator: Member = Depends(require_writer),
    _csrf: None = Depends(require_csrf),
) -> dict[str, object]:
    """重新渲染并发布文档。

    用于「Markdown 已保存但 HTML 未同步」或「渲染规则变更后重新生成」的场景。
    重新渲染不改变 Markdown 内容，因此不递增 ``version``，前端持有的版本号仍然有效。
    """
    space = space_service.require_space(db, key)
    document = render_service.publish_document(db, space.space_id, document_id)
    return {
        "success": True,
        "document_id": document.document_id,
        "content": document.content or "",
    }
