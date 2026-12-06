"""搜索接口。

只做「参数解析 → 校验 → 调 service → 组装响应」，
ORM 查询与事务边界都在 ``app.services.search_service`` 中。

接口清单：
- ``GET /api/search``          全局搜索（可限定文档库范围）

检索结果的可见性与文档库列表保持一致：
登录用户可见全部文档库；游客只可见公开库与已提交访问密码的私有库。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import get_db, require_login_if_configured
from app.core.session import read_granted_space_ids
from app.models.member import Member
from app.schemas.search import SearchItemOut, SearchResultOut
from app.services import search_service, space_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/search", tags=["search"])


@router.get("", response_model=SearchResultOut)
def search(
    request: Request,
    q: str = Query(min_length=1, max_length=200, description="搜索关键词"),
    space: str | None = Query(default=None, description="限定文档库标识"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    member: Member | None = Depends(require_login_if_configured),
) -> SearchResultOut:
    """全局搜索。

    Args:
        request: 当前请求，用于读取访问凭据 Cookie。
        q: 搜索关键词。
        space: 限定搜索范围的文档库标识；不传表示搜索全部可见文档库。
        page: 页码，从 1 开始。
        page_size: 每页条数。
        db: 数据库会话。
        member: 当前登录用户；``None`` 表示游客（仅在关闭强制登录时可能出现）。

    Returns:
        分页搜索结果。
    """
    granted = read_granted_space_ids(request.cookies.get(settings.access_cookie_name))
    visible_spaces = space_service.list_spaces(db=db, member=member, granted_space_ids=granted)
    visible_map = {item.identify: item for item in visible_spaces}

    if space:
        # 限定库内搜索时，目标库必须可见，否则按「不存在」处理，
        # 避免通过响应差异探测私有库是否存在
        target = visible_map.get(space)
        if target is None:
            return SearchResultOut(
                total=0,
                page=page,
                page_size=page_size,
                keyword=q,
                scope="space",
                engine=search_service.ENGINE_FTS,
                items=[],
            )
        space_ids = [target.space_id]
        scope = "space"
    else:
        space_ids = [item.space_id for item in visible_spaces]
        scope = "all"

    search_service.ensure_index(db)
    hits, total, engine = search_service.search_documents(
        db=db,
        keyword=q,
        space_ids=space_ids,
        page=page,
        page_size=page_size,
    )

    documents = search_service.collect_documents(db, [hit.document_id for hit in hits])
    space_ids = list({document.space_id for document in documents.values()})
    spaces = search_service.get_space_map(db, space_ids)

    items: list[SearchItemOut] = []
    for hit in hits:
        document = documents.get(hit.document_id)
        if document is None:
            # 索引与正文不一致（文档已被删除），跳过该条
            continue
        owner_space = spaces.get(document.space_id)
        if owner_space is None:
            continue
        items.append(
            SearchItemOut(
                document_id=document.document_id,
                document_name=document.document_name,
                space_id=document.space_id,
                space_name=owner_space.space_name,
                space_identify=owner_space.identify,
                parent_id=document.parent_id,
                version=document.version,
                snippet=search_service.build_snippet(document.markdown, q),
                score=hit.score,
                modify_time=document.modify_time,
            )
        )

    return SearchResultOut(
        total=total,
        page=page,
        page_size=page_size,
        keyword=q,
        scope=scope,
        engine=engine,
        items=items,
    )
