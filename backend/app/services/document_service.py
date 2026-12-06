"""文档（Document）业务逻辑。

职责边界：
- 文档的增删改查
- 乐观锁版本校验（``version`` 比对，冲突抛 ``ConflictError``）
- 节点移动（换父级 / 调整顺序），复用 ``tree_service`` 的排序维护
- 删除时递归清理子节点与历史版本
- 事务边界（``commit`` / ``rollback``）统一在本模块

本模块不感知 HTTP（不抛 ``HTTPException``、不 import ``Depends``），
也不产出响应 schema —— 响应组装由 ``app.api`` 层完成。

权限模型（与 ``space_service`` 保持一致）：

| 身份 | 读 | 写 |
|---|---|---|
| 登录用户 | 全部文档库 | 全部文档库 |
| 游客 | 公开库 / 已提交访问密码的私有库 | 一律不可写 |

历史版本（``md_document_history``）的写入接入 B9 模块：新建文档写首版快照，
更新文档在内容或名称变更前写旧内容快照，其余逻辑（列表 / 恢复 / 对比）由
``history_service`` 负责，本模块只调用不重复实现。
"""

from __future__ import annotations

import logging

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.document import Document
from app.models.member import Member
from app.models.space import Space
from app.schemas.document import DocumentCreate, DocumentMove, DocumentUpdate
from app.services import (
    agent_index_notify,
    attachment_service,
    history_service,
    render_service,
    search_service,
    tree_service,
)
from app.utils.identifier import generate_identify, suggest_identify

logger = logging.getLogger(__name__)


def get_document(db: Session, space_id: int, document_id: int) -> Document | None:
    """按主键查询文档；不存在或不属于该库时返回 ``None``。"""
    return db.scalar(
        select(Document).where(
            Document.document_id == document_id,
            Document.space_id == space_id,
        )
    )


def require_document(db: Session, space_id: int, document_id: int) -> Document:
    """按主键取文档，不存在或不属于该库时抛 ``NotFoundError``。"""
    document = get_document(db, space_id, document_id)
    if document is None:
        raise NotFoundError("文档不存在")
    return document


def list_documents(
    db: Session,
    space_id: int,
    parent_id: int | None = None,
) -> list[Document]:
    """列出文档库下的文档节点。

    Args:
        db: 数据库会话。
        space_id: 文档库 id。
        parent_id: 按父节点过滤；``None`` 表示不过滤。

    Returns:
        按 ``order_sort``、``document_id`` 升序排列的文档列表。
    """
    stmt = select(Document).where(Document.space_id == space_id)
    if parent_id is not None:
        stmt = stmt.where(Document.parent_id == parent_id)
    stmt = stmt.order_by(Document.order_sort.asc(), Document.document_id.asc())
    return list(db.scalars(stmt).all())


def create_document(
    db: Session,
    space: Space,
    payload: DocumentCreate,
    operator: Member,
) -> Document:
    """新建文档节点。

    创建时会：
    1. 校验父节点存在且属于该库
    2. 生成或校验唯一标识
    3. 用 ``tree_service.next_order_sort`` 分配同级排序值（不自写计数逻辑）
    4. 初始化版本号为 1
    5. 写入首版历史快照（``action = create``），使「创建」这一状态本身也可被恢复

    Args:
        db: 数据库会话。
        space: 所属文档库。
        payload: 创建参数。
        operator: 操作者。

    Returns:
        新建的文档。

    Raises:
        NotFoundError: 父节点不存在。
        ValidationError: 父节点非法、标识格式非法等。
        ConflictError: 标识在该库内已被占用。
    """
    parent_id = payload.parent_id
    if parent_id == tree_service.ROOT_PARENT_ID:
        # 顶层请求统一落到库根节点下：根节点是文档库的挂载点，
        # 直接挂在 parent_id=0 会让文档与根节点成为兄弟，破坏「根 → 文档」结构
        parent_id = tree_service.resolve_root_parent_id(db, space.space_id)
    else:
        parent = db.get(Document, parent_id)
        if parent is None or parent.space_id != space.space_id:
            raise NotFoundError("父级文档不存在")

    identify = _resolve_identify(db, space.space_id, payload)
    order_sort = tree_service.next_order_sort(db, space.space_id, parent_id)

    document = Document(
        document_name=payload.document_name,
        identify=identify,
        space_id=space.space_id,
        parent_id=parent_id,
        order_sort=order_sort,
        markdown=payload.markdown or "",
        # 渲染后的 HTML 由渲染模块（B8）写入
        content=render_service.render_markdown(payload.markdown),
        member_id=operator.member_id,
        modify_at=operator.member_id,
        version=1,
        is_open=0,
    )
    db.add(document)
    db.flush()
    # 首版快照：内容为空，等价于「文档尚未被编辑」的状态，
    # 保留它是为了让恢复操作始终有可回退的落点
    history_service.write_snapshot(
        db,
        document,
        operator,
        action=history_service.ACTION_CREATE,
        action_name=history_service.ACTION_NAME_CREATE,
    )
    # 全文索引同步：索引是派生数据，写入失败不阻断文档创建
    search_service.index_document(db, document)
    db.commit()
    db.refresh(document)
    # 切片索引同步：通知 agent 服务重建该文档的切片与向量。
    # 必须在 commit **之后** —— agent 收到通知会回头读正文，
    # 事务未提交时它读到的是旧内容，索引就成了「旧内容的新索引」。
    agent_index_notify.notify_document_changed([document.document_id])
    logger.info(
        "文档创建成功 (document_id=%s, space_id=%s, parent_id=%s)",
        document.document_id,
        space.space_id,
        parent_id,
    )
    return document


def update_document(
    db: Session,
    space: Space,
    document_id: int,
    payload: DocumentUpdate,
    operator: Member,
) -> Document:
    """更新文档内容与名称，带乐观锁校验。

    乐观锁算法：
    客户端提交读到的 ``version``，服务端比对当前 ``document.version``；
    不一致说明期间有其它会话改过，抛 ``ConflictError`` 让客户端决定是否覆盖。
    一致则自增版本号并写入。

    Args:
        db: 数据库会话。
        space: 所属文档库。
        document_id: 目标文档 id。
        payload: 更新参数。
        operator: 操作者。

    Returns:
        更新后的文档。

    Raises:
        NotFoundError: 文档不存在。
        ConflictError: 版本号不一致。
    """
    document = require_document(db, space.space_id, document_id)

    if payload.version != document.version:
        raise ConflictError("文档已被其他会话修改，请刷新后重试")

    # 根节点是文档库的挂载点（identify 恒为 root），改名会让它在树上「消失」——
    # 前端按 identify 识别并隐藏根节点，改名后该节点会被当成普通文档展示出来。
    if (
        payload.document_name is not None
        and document.identify == tree_service.ROOT_DOCUMENT_IDENTIFY
    ):
        raise ValidationError("根节点不可改名")

    # 变更前先给旧内容留快照，快照与文档变更在同一次事务内提交，
    # 避免出现「文档已改、历史未写」的中间态
    has_content_change = payload.markdown is not None and payload.markdown != document.markdown
    has_name_change = payload.document_name is not None and payload.document_name != (
        document.document_name
    )
    if has_content_change or has_name_change:
        history_service.write_snapshot(
            db,
            document,
            operator,
            action=history_service.ACTION_MODIFY,
            action_name=history_service.ACTION_NAME_MODIFY,
        )

    if payload.document_name is not None:
        document.document_name = payload.document_name
    if has_content_change:
        document.markdown = payload.markdown
        # Markdown 变了，旧的 HTML 已失效，必须同步重渲染。
        # 只在内容**真的变了**时才渲染 —— 保存路径上重渲染是重活
        # （markdown-it 解析 + pygments 高亮），内容没变却重渲染纯属浪费，
        # 会把自动保存的响应时间拉长，进而拉长「保存请求在途」的窗口。
        document.content = render_service.render_markdown(payload.markdown)
    if payload.is_open is not None:
        document.is_open = payload.is_open

    document.version += 1
    document.modify_at = operator.member_id
    document.modify_time = func.now()

    # 全文索引同步：内容或名称变化后重写该文档的索引。
    # 没有实质变化时不重建索引 —— 索引写入是额外的 SQL 往返。
    if has_content_change or has_name_change:
        search_service.index_document(db, document)
    db.commit()
    db.refresh(document)
    # 切片索引同步：只有正文变了才需要重建（改名不影响切片内容）
    if has_content_change:
        agent_index_notify.notify_document_changed([document.document_id])
    logger.info("文档更新成功 (document_id=%s, version=%s)", document.document_id, document.version)
    return document


def rename_document(
    db: Session,
    space: Space,
    document_id: int,
    document_name: str,
    operator: Member,
) -> Document:
    """重命名文档（不改内容）。

    与 ``update_document`` 的区别：**不校验乐观锁版本号**。

    原因：改名不是正文编辑，不存在「两个人同时改同一段内容」这类竞争场景，
    但如果复用 ``update_document`` 的版本校验，调用方就必须先拉取文档详情
    拿到当前 version 才能改名 —— 而改名入口在文档树上，
    树上拿到的 version 可能已过期（例如该文档正被另一个会话编辑），
    导致改名被 409 拒绝，用户完全无法改名。

    取舍：两人同时改名同一文档时，后提交者覆盖先提交者。
    改名是元数据操作，冲突后果远小于正文冲突，可接受。

    版本号仍然自增：改名会改变树的节点名，客户端缓存的 version 需要失效，
    否则该文档后续的正文保存会带着过期 version 撞 409。

    Args:
        db: 数据库会话。
        space: 所属文档库。
        document_id: 目标文档 id。
        document_name: 新名称（调用方保证已去除首尾空白且非空）。
        operator: 操作者。

    Returns:
        重命名后的文档。

    Raises:
        NotFoundError: 文档不存在。
        ValidationError: 试图给根节点改名。
    """
    document = require_document(db, space.space_id, document_id)

    if document.identify == tree_service.ROOT_DOCUMENT_IDENTIFY:
        raise ValidationError("根节点不可改名")

    if document.document_name == document_name:
        # 名称没变：不写快照、不递增版本，避免无意义的写请求
        return document

    # 改名前留快照 —— 这样「改回旧名字」也能从历史版本找回
    history_service.write_snapshot(
        db,
        document,
        operator,
        action=history_service.ACTION_MODIFY,
        action_name=history_service.ACTION_NAME_MODIFY,
    )

    document.document_name = document_name
    document.version += 1
    document.modify_at = operator.member_id
    document.modify_time = func.now()

    # 全文索引同步：文档名参与索引，改名后必须重写
    search_service.index_document(db, document)
    db.commit()
    db.refresh(document)
    logger.info(
        "文档重命名成功 (document_id=%s, name=%s, version=%s)",
        document.document_id,
        document_name,
        document.version,
    )
    return document


def delete_document(
    db: Session,
    space: Space,
    document_id: int,
    operator: Member,
) -> int:
    """删除文档及其全部后代节点。

    数据库层 ``md_documents.space_id`` 不级联，因此这里显式递归收集
    子孙节点 id 后统一删除；历史版本与附件已在表上配 ``ondelete=CASCADE``，
    随文档一并清理。

    删除后调用 ``tree_service.reorder_siblings`` 消除旧父级下的排序空洞。

    Args:
        db: 数据库会话。
        space: 所属文档库。
        document_id: 目标文档 id。
        operator: 操作者。

    Returns:
        被删除的文档节点总数（含后代）。

    Raises:
        NotFoundError: 文档不存在。
        ValidationError: 试图删除根节点。
    """
    document = require_document(db, space.space_id, document_id)

    if document.parent_id == tree_service.ROOT_PARENT_ID:
        # 顶层节点是文档库的挂载点，删除后新文档无处安放
        raise ValidationError("根节点不可删除")

    parent_id = document.parent_id
    document_ids = tree_service.collect_descendant_ids(db, space.space_id, document_id)

    # 附件记录随文档级联删除，但物理文件不会自动消失，
    # 必须在删除前取出路径，待删除完成后清理磁盘文件
    attachment_paths = attachment_service.list_attachments_by_document_ids(db, document_ids)

    db.execute(delete(Document).where(Document.document_id.in_(document_ids)))
    db.flush()
    # 批量删除绕过了 ORM 身份映射，需让已删对象从会话中失效
    db.expire_all()

    tree_service.reorder_siblings(db, space.space_id, parent_id)

    # 全文索引同步：文档已从正文表删除，索引行需一并清理
    search_service.remove_documents(db, document_ids)
    db.commit()

    # 切片索引同步：通知 agent 服务清理这些文档的切片与向量
    agent_index_notify.notify_document_deleted(document_ids)

    # 物理文件清理：附件记录已随文档级联删除，这里只清磁盘
    attachment_service.purge_files(attachment_paths)
    logger.info(
        "文档删除成功 (document_id=%s, space_id=%s, removed=%s)",
        document_id,
        space.space_id,
        len(document_ids),
    )
    return len(document_ids)


def move_document(
    db: Session,
    space: Space,
    document_id: int,
    payload: DocumentMove,
    operator: Member,
) -> Document:
    """移动节点：换父级 + 调整同级顺序。

    换父级时的排序维护复用 ``tree_service.move_document``，
    本模块不重复实现排序算法。

    Args:
        db: 数据库会话。
        space: 所属文档库。
        document_id: 被移动的节点 id。
        payload: 移动参数。
        operator: 操作者。

    Returns:
        移动后的文档。

    Raises:
        NotFoundError: 文档或目标父级不存在。
        ValidationError: 移动会形成环或目标位置越界。
    """
    target_parent_id = payload.parent_id
    if target_parent_id == tree_service.ROOT_PARENT_ID:
        # 与新建一致：顶层即「库根节点之下」
        target_parent_id = tree_service.resolve_root_parent_id(db, space.space_id)

    document = tree_service.move_document(
        db,
        space_id=space.space_id,
        document_id=document_id,
        target_parent_id=target_parent_id,
        target_order=payload.order,
    )
    document.modify_at = operator.member_id
    document.modify_time = func.now()

    db.commit()
    db.refresh(document)
    logger.info(
        "文档移动成功 (document_id=%s, parent_id=%s, order=%s)",
        document_id,
        document.parent_id,
        document.order_sort,
    )
    return document


def set_open_state(
    db: Session,
    space: Space,
    document_id: int,
    is_open: int,
    operator: Member,
) -> Document:
    """设置节点的展开状态。

    展开状态是用户偏好，必须走显式写接口变更；
    读路径不得隐式改写，否则会出现「读一次就展开」的意外行为。

    Args:
        db: 数据库会话。
        space: 所属文档库。
        document_id: 目标文档 id。
        is_open: 0 收起 / 1 展开 / 2 空目录。
        operator: 操作者。

    Returns:
        更新后的文档。

    Raises:
        NotFoundError: 文档不存在。
    """
    document = require_document(db, space.space_id, document_id)
    document.is_open = is_open
    document.modify_at = operator.member_id
    document.modify_time = func.now()
    db.commit()
    db.refresh(document)
    return document


def _resolve_identify(db: Session, space_id: int, payload: DocumentCreate) -> str:
    """确定文档的最终标识。

    优先使用用户填写的标识；未填时从名称推导，推导结果冲突则追加随机后缀。

    Raises:
        ConflictError: 用户填写的标识在该库内已被占用。
    """
    if payload.identify:
        existing = db.scalar(
            select(Document).where(
                Document.space_id == space_id,
                Document.identify == payload.identify,
            )
        )
        if existing is not None:
            raise ConflictError("该标识已被使用")
        return payload.identify

    base = suggest_identify(payload.document_name)
    candidate = base
    # 名称推导的标识可能与存量文档冲突，最多尝试 10 次
    for _ in range(10):
        existing = db.scalar(
            select(Document).where(
                Document.space_id == space_id,
                Document.identify == candidate,
            )
        )
        if existing is None:
            return candidate
        candidate = f"{base}-{generate_identify('doc').split('-')[-1]}"
    return generate_identify("doc")
