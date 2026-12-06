"""历史版本（DocumentHistory）业务逻辑。

职责边界：
- 写入快照（每次文档创建 / 修改前落一份旧内容快照）
- 列出 / 查询 / 删除历史版本
- 恢复历史版本（恢复前先给当前内容留快照，保证可回退）
- 版本对比（行级 diff）

本模块不感知 HTTP（不抛 ``HTTPException``、不 import ``Depends``），
响应组装由 ``app.api.history`` 完成。

与存量实现（``mindoc-master/models/DocumentHistory.go``）的差异：

- 存量实现用「时间戳」当版本号，per_doc 的 ``version`` 是递增计数器，
  两套口径不混用：快照里的 ``version`` 记录的是**快照时刻**的文档版本号
- 存量实现在「保存后」写历史（存的是旧内容），per_doc 同样存旧内容，
  但写入时机放在事务内与文档变更同一次提交，避免出现「文档已改、历史未写」
- 存量实现的历史裁剪按「文档库级」配置，per_doc 沿用
  ``md_spaces.history_count``（每个文档保留的历史版本数，0 表示不限）
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.core.exceptions import NotFoundError
from app.models.document import Document
from app.models.history import DocumentHistory
from app.models.member import Member
from app.models.space import Space
from app.services import render_service, search_service
from app.utils.diff import DiffResult, diff_lines

logger = logging.getLogger(__name__)

# 操作类型
ACTION_CREATE = "create"
ACTION_MODIFY = "modify"
ACTION_RESTORE = "restore"

# 操作名称
ACTION_NAME_CREATE = "创建文档"
ACTION_NAME_MODIFY = "修改文档"
ACTION_NAME_RESTORE = "恢复文档"


def write_snapshot(
    db: Session,
    document: Document,
    operator: Member,
    action: str = ACTION_MODIFY,
    action_name: str = ACTION_NAME_MODIFY,
) -> DocumentHistory:
    """写入一份文档快照。

    快照内容取自调用时刻的文档状态，因此**调用顺序很重要**：
    修改文档时应先写快照（旧内容），再改文档。

    Args:
        db: 数据库会话。
        document: 目标文档。
        operator: 操作者。
        action: 操作类型。
        action_name: 操作名称。

    Returns:
        新建的快照对象（未提交，由调用方的事务边界统一提交）。
    """
    snapshot = DocumentHistory(
        document_id=document.document_id,
        document_name=document.document_name,
        parent_id=document.parent_id,
        markdown=document.markdown,
        content=document.content,
        action=action,
        action_name=action_name,
        # member_id 记录文档作者，modify_at 记录本次快照的操作者
        member_id=document.member_id,
        modify_at=operator.member_id,
        version=document.version,
        is_open=document.is_open,
    )
    db.add(snapshot)
    db.flush()
    prune_histories(db, document.document_id, document.space_id)
    return snapshot


def list_histories(
    db: Session,
    document_id: int,
    page: int = 1,
    page_size: int = 20,
    order_by: str = "history_id",
    order: str = "desc",
    modify_at: int | None = None,
) -> tuple[list[DocumentHistory], int]:
    """分页列出文档的历史版本。

    Args:
        db: 数据库会话。
        document_id: 文档 id。
        page: 页码，从 1 开始。
        page_size: 每页条数。
        order_by: 排序字段；``history_id``（版本号）/ ``version``（文档版本号）/
            ``modify_time``（时间）/ ``modify_at``（修改人 id）。
        order: 排序方向；``asc`` 或 ``desc``。
        modify_at: 按修改人过滤；``None`` 表示不过滤。

    Returns:
        ``(快照列表, 总数)``。
    """
    conditions = [DocumentHistory.document_id == document_id]
    if modify_at is not None:
        conditions.append(DocumentHistory.modify_at == modify_at)

    total = int(
        db.scalar(select(func.count()).select_from(DocumentHistory).where(*conditions)) or 0
    )
    column = _sort_column(order_by)
    stmt = (
        select(DocumentHistory)
        .where(*conditions)
        .order_by(column.desc() if order == "desc" else column.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(db.scalars(stmt).all()), total


def _sort_column(order_by: str) -> InstrumentedAttribute[Any]:
    """把排序字段名映射到列；未知字段回退为 ``history_id``。"""
    mapping = {
        "history_id": DocumentHistory.history_id,
        "version": DocumentHistory.version,
        "modify_time": DocumentHistory.modify_time,
        "modify_at": DocumentHistory.modify_at,
    }
    return mapping.get(order_by, DocumentHistory.history_id)


def get_history(db: Session, document_id: int, history_id: int) -> DocumentHistory:
    """取指定历史版本；不存在或不属于该文档时抛 ``NotFoundError``。

    Args:
        db: 数据库会话。
        document_id: 文档 id。
        history_id: 历史版本 id。

    Returns:
        历史版本快照。

    Raises:
        NotFoundError: 快照不存在。
    """
    history = db.scalar(
        select(DocumentHistory).where(
            DocumentHistory.history_id == history_id,
            DocumentHistory.document_id == document_id,
        )
    )
    if history is None:
        raise NotFoundError("历史版本不存在")
    return history


def delete_history(db: Session, document_id: int, history_id: int) -> None:
    """删除一条历史版本。

    Args:
        db: 数据库会话。
        document_id: 文档 id。
        history_id: 历史版本 id。

    Raises:
        NotFoundError: 快照不存在。
    """
    history = get_history(db, document_id, history_id)
    db.delete(history)
    db.commit()
    logger.info(
        "历史版本删除成功 (document_id=%s, history_id=%s)",
        document_id,
        history_id,
    )


def restore_history(
    db: Session,
    space: Space,
    document: Document,
    history_id: int,
    operator: Member,
) -> Document:
    """把文档恢复到指定历史版本。

    恢复前的当前内容会先落一份快照（``action = restore``），
    这样「恢复」本身也可被再次恢复，不会丢内容。

    Args:
        db: 数据库会话。
        space: 所属文档库。
        document: 目标文档。
        history_id: 要恢复的历史版本 id。
        operator: 操作者。

    Returns:
        恢复后的文档。

    Raises:
        NotFoundError: 快照不存在。
    """
    history = get_history(db, document.document_id, history_id)

    # 先给当前内容留快照，保证恢复动作可回退
    write_snapshot(db, document, operator, action=ACTION_RESTORE, action_name=ACTION_NAME_RESTORE)

    document.document_name = history.document_name or document.document_name
    document.markdown = history.markdown
    # 重新渲染而非直接复用快照里的 HTML：快照的 HTML 是当时渲染规则的产物，
    # 渲染规则升级后旧 HTML 与当前样式不一致，重新渲染保证阅读效果统一
    document.content = render_service.render_markdown(history.markdown)
    document.is_open = history.is_open
    # 恢复是内容变更，必须递增版本号，否则前端的乐观锁会失效
    document.version += 1
    document.modify_at = operator.member_id
    document.modify_time = func.now()

    # 全文索引同步：恢复改变了正文内容，索引需重写
    search_service.index_document(db, document)
    db.commit()
    db.refresh(document)
    logger.info(
        "历史版本恢复成功 (document_id=%s, history_id=%s, version=%s)",
        document.document_id,
        history_id,
        document.version,
    )
    return document


def compare_history(
    db: Session,
    document: Document,
    history_id: int,
) -> tuple[DocumentHistory, DiffResult]:
    """对比历史版本与当前内容，返回行级差异。

    对比基准是 **Markdown 源码**而非渲染 HTML：
    HTML 会随渲染规则变化，源码才是用户真正编辑的内容。

    Args:
        db: 数据库会话。
        document: 目标文档。
        history_id: 参与对比的历史版本 id。

    Returns:
        ``(历史版本, 差异结果)``。

    Raises:
        NotFoundError: 快照不存在。
    """
    history = get_history(db, document.document_id, history_id)
    result = diff_lines(history.markdown, document.markdown)
    return history, result


def compare_two_histories(
    db: Session,
    document_id: int,
    base_history_id: int,
    target_history_id: int,
) -> tuple[DocumentHistory, DocumentHistory, DiffResult]:
    """对比两个历史版本，返回行级差异。

    差异方向为「旧版本 → 新版本」：``base`` 视为旧内容，
    ``target`` 视为新内容。这样与「历史版本 vs 当前内容」
    的方向语义一致（删除行在前、新增行在后）。

    Args:
        db: 数据库会话。
        document_id: 文档 id。
        base_history_id: 作为基准（旧）的历史版本 id。
        target_history_id: 作为目标（新）的历史版本 id。

    Returns:
        ``(基准版本, 目标版本, 差异结果)``。

    Raises:
        NotFoundError: 任一快照不存在。
    """
    base = get_history(db, document_id, base_history_id)
    target = get_history(db, document_id, target_history_id)
    result = diff_lines(base.markdown, target.markdown)
    return base, target, result


def resolve_modify_name(db: Session, history: DocumentHistory) -> str | None:
    """取快照最后修改人的账号。

    用户可能已被删除，此时返回 ``None`` 而非报错。

    Args:
        db: 数据库会话。
        history: 历史版本快照。

    Returns:
        账号名；无法解析时返回 ``None``。
    """
    if not history.modify_at:
        return None
    member = db.get(Member, history.modify_at)
    return member.account if member is not None else None


def prune_histories(db: Session, document_id: int, space_id: int) -> None:
    """按文档库配置裁剪历史版本数量。

    ``md_spaces.history_count`` 为 0 表示不限制；否则只保留最新的 N 条，
    多余的按 ``history_id`` 从旧到新删除。

    Args:
        db: 数据库会话。
        document_id: 文档 id。
        space_id: 文档库 id。
    """
    history_count = db.scalar(select(Space.history_count).where(Space.space_id == space_id))
    limit = int(history_count or 0)
    if limit <= 0:
        return

    total = int(
        db.scalar(
            select(func.count())
            .select_from(DocumentHistory)
            .where(DocumentHistory.document_id == document_id)
        )
        or 0
    )
    if total <= limit:
        return

    excess = total - limit
    old_ids = list(
        db.scalars(
            select(DocumentHistory.history_id)
            .where(DocumentHistory.document_id == document_id)
            .order_by(DocumentHistory.history_id.asc())
            .limit(excess)
        ).all()
    )
    if not old_ids:
        return

    db.execute(delete(DocumentHistory).where(DocumentHistory.history_id.in_(old_ids)))
    logger.info(
        "历史版本裁剪 (document_id=%s, removed=%s, limit=%s)",
        document_id,
        len(old_ids),
        limit,
    )
