"""历史版本接口。

- ``GET    /api/spaces/{key}/documents/{id}/history``            历史版本列表
- ``GET    /api/spaces/{key}/documents/{id}/history/{hid}``      历史版本详情
- ``POST   /api/spaces/{key}/documents/{id}/history/{hid}/restore`` 恢复历史版本
- ``DELETE /api/spaces/{key}/documents/{id}/history/{hid}``      删除历史版本
- ``GET    /api/spaces/{key}/documents/{id}/compare/{hid}``       历史版本 vs 当前内容
- ``GET    /api/spaces/{key}/documents/{id}/compare``             两个历史版本互比

本层只做参数解析 → 调 service → 组装响应，不写 ORM 查询、不做事务。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import (
    get_db,
    require_csrf,
    require_login_if_configured,
    require_writer,
)
from app.core.session import read_granted_space_ids
from app.models.history import DocumentHistory
from app.models.member import Member
from app.schemas.document import DocumentOut
from app.schemas.history import (
    DiffCompareOut,
    DiffLineOut,
    DiffOut,
    HistoryBriefOut,
    HistoryListOut,
    HistoryOut,
)
from app.services import document_service, history_service, space_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/spaces/{key}/documents", tags=["history"])


@router.get("/{document_id}/history", response_model=HistoryListOut)
def list_history(
    key: str,
    document_id: int,
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    order_by: str = Query(
        default="history_id",
        description="排序字段：history_id / version / modify_time / modify_at",
    ),
    order: str = Query(default="desc", description="排序方向：asc / desc"),
    modify_at: int | None = Query(default=None, ge=0, description="按修改人 id 过滤"),
    db: Session = Depends(get_db),
    member: Member | None = Depends(require_login_if_configured),
) -> HistoryListOut:
    """分页列出文档的历史版本。

    支持按版本号 / 时间 / 修改人排序，以及按修改人过滤。
    """
    space = space_service.require_space(db, key)
    granted = read_granted_space_ids(request.cookies.get(settings.access_cookie_name))
    space_service.require_readable(space, member, granted)
    document_service.require_document(db, space.space_id, document_id)

    histories, total = history_service.list_histories(
        db,
        document_id,
        page,
        page_size,
        order_by=order_by,
        order=order,
        modify_at=modify_at,
    )
    items = [_to_brief(db, history) for history in histories]
    return HistoryListOut(total=total, page=page, page_size=page_size, items=items)


@router.get("/{document_id}/history/{history_id}", response_model=HistoryOut)
def get_history(
    key: str,
    document_id: int,
    history_id: int,
    request: Request,
    db: Session = Depends(get_db),
    member: Member | None = Depends(require_login_if_configured),
) -> HistoryOut:
    """读取一条历史版本的详情（含 Markdown 与渲染 HTML）。"""
    space = space_service.require_space(db, key)
    granted = read_granted_space_ids(request.cookies.get(settings.access_cookie_name))
    space_service.require_readable(space, member, granted)
    document_service.require_document(db, space.space_id, document_id)

    history = history_service.get_history(db, document_id, history_id)
    return _to_detail(_to_brief(db, history), history)


@router.post("/{document_id}/history/{history_id}/restore", response_model=DocumentOut)
def restore_history(
    key: str,
    document_id: int,
    history_id: int,
    db: Session = Depends(get_db),
    operator: Member = Depends(require_writer),
    _csrf: None = Depends(require_csrf),
) -> DocumentOut:
    """把文档恢复到指定历史版本，返回恢复后的文档。

    恢复会递增文档版本号，前端需用返回的新版本号继续编辑。
    """
    space = space_service.require_space(db, key)
    document = document_service.require_document(db, space.space_id, document_id)

    restored = history_service.restore_history(db, space, document, history_id, operator)
    return DocumentOut.model_validate(restored)


@router.delete("/{document_id}/history/{history_id}")
def delete_history(
    key: str,
    document_id: int,
    history_id: int,
    db: Session = Depends(get_db),
    operator: Member = Depends(require_writer),
    _csrf: None = Depends(require_csrf),
) -> dict[str, object]:
    """删除一条历史版本。"""
    space = space_service.require_space(db, key)
    document_service.require_document(db, space.space_id, document_id)
    history_service.delete_history(db, document_id, history_id)
    return {"success": True, "history_id": history_id}


@router.get("/{document_id}/compare/{history_id}", response_model=DiffOut)
def compare_history(
    key: str,
    document_id: int,
    history_id: int,
    request: Request,
    db: Session = Depends(get_db),
    member: Member | None = Depends(require_login_if_configured),
) -> DiffOut:
    """对比历史版本与当前内容，返回行级差异。"""
    space = space_service.require_space(db, key)
    granted = read_granted_space_ids(request.cookies.get(settings.access_cookie_name))
    space_service.require_readable(space, member, granted)
    document = document_service.require_document(db, space.space_id, document_id)

    history, result = history_service.compare_history(db, document, history_id)
    return DiffOut(
        history_id=history.history_id,
        document_id=document.document_id,
        added=result.added,
        removed=result.removed,
        identical=result.is_identical,
        lines=[
            DiffLineOut(
                kind=line.kind,
                content=line.content,
                old_line=line.old_line,
                new_line=line.new_line,
            )
            for line in result.lines
        ],
    )


@router.get("/{document_id}/compare", response_model=DiffCompareOut)
def compare_two_histories(
    key: str,
    document_id: int,
    request: Request,
    base_history_id: int = Query(..., ge=1, description="基准（旧）版本 id"),
    target_history_id: int = Query(..., ge=1, description="目标（新）版本 id"),
    db: Session = Depends(get_db),
    member: Member | None = Depends(require_login_if_configured),
) -> DiffCompareOut:
    """对比两个历史版本，返回行级差异。

    方向为「base → target」，与「历史版本 vs 当前内容」语义一致。
    """
    space = space_service.require_space(db, key)
    granted = read_granted_space_ids(request.cookies.get(settings.access_cookie_name))
    space_service.require_readable(space, member, granted)
    document_service.require_document(db, space.space_id, document_id)

    base, target, result = history_service.compare_two_histories(
        db, document_id, base_history_id, target_history_id
    )
    return DiffCompareOut(
        base_history_id=base.history_id,
        target_history_id=target.history_id,
        base_version=base.version,
        target_version=target.version,
        document_id=document_id,
        added=result.added,
        removed=result.removed,
        identical=result.is_identical,
        lines=[
            DiffLineOut(
                kind=line.kind,
                content=line.content,
                old_line=line.old_line,
                new_line=line.new_line,
            )
            for line in result.lines
        ],
    )


def _to_brief(db: Session, history: DocumentHistory) -> HistoryBriefOut:
    """把历史版本对象转为列表项，附带最后修改人的账号。

    账号解析放在 service 层（``history_service.resolve_modify_name``），
    api 层不直接查库。
    """
    return HistoryBriefOut(
        history_id=history.history_id,
        document_id=history.document_id,
        document_name=history.document_name,
        action=history.action,
        action_name=history.action_name,
        member_id=history.member_id,
        modify_at=history.modify_at,
        modify_name=history_service.resolve_modify_name(db, history),
        version=history.version,
        modify_time=history.modify_time,
    )


def _to_detail(brief: HistoryBriefOut, history: DocumentHistory) -> HistoryOut:
    """把列表项扩展为详情（含正文）。"""
    return HistoryOut(
        **brief.model_dump(),
        parent_id=history.parent_id,
        markdown=history.markdown,
        content=history.content,
        is_open=history.is_open,
    )
