"""附件业务逻辑。

职责边界：
- 上传校验（扩展名白名单、文件大小上限）
- 落盘与落库（物理文件由 ``plugins.registry`` 提供的存储后端写入）
- 附件的查询、列表与删除（删除时同步清理物理文件）
- 事务边界（``commit`` / ``rollback``）统一在本模块

本模块**不感知 HTTP**（不抛 ``HTTPException``、不 import ``Depends``），
也不产出响应 schema —— 响应组装由 ``app.api.attachments`` 完成。

存储后端通过 ``app.plugins.registry`` 获取，**不 import 具体插件实现**，
因此后续换成对象存储只需注册新插件，本模块零改动。
"""

from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, StorageError, ValidationError
from app.models.attachment import Attachment
from app.models.document import Document
from app.models.member import Member
from app.models.space import Space
from app.plugins import registry
from app.services import option_service

logger = logging.getLogger(__name__)

# 允许上传的扩展名通配符：``*`` 表示不限制后缀
WILDCARD_EXTENSION = "*"


def get_attachment(db: Session, attachment_id: int) -> Attachment | None:
    """按主键查询附件；不存在返回 ``None``。"""
    return db.get(Attachment, attachment_id)


def require_attachment(db: Session, attachment_id: int) -> Attachment:
    """按主键取附件，不存在则抛 ``NotFoundError``。"""
    attachment = get_attachment(db, attachment_id)
    if attachment is None:
        raise NotFoundError("附件不存在")
    return attachment


def list_attachments(
    db: Session,
    space_id: int,
    document_id: int | None = None,
) -> list[Attachment]:
    """列出附件。

    Args:
        db: 数据库会话。
        space_id: 文档库 id。
        document_id: 按文档过滤；``None`` 表示列出该库的全部附件。

    Returns:
        按 ``attachment_id`` 倒序排列的附件列表。
    """
    stmt = select(Attachment).where(Attachment.space_id == space_id)
    if document_id is not None:
        stmt = stmt.where(Attachment.document_id == document_id)
    stmt = stmt.order_by(Attachment.attachment_id.desc())
    return list(db.scalars(stmt).all())


def count_attachments(db: Session, space_id: int, document_id: int | None = None) -> int:
    """统计附件数量。"""
    stmt = select(func.count()).select_from(Attachment).where(Attachment.space_id == space_id)
    if document_id is not None:
        stmt = stmt.where(Attachment.document_id == document_id)
    return int(db.scalar(stmt) or 0)


def create_attachment(
    db: Session,
    space: Space,
    file_name: str,
    data: bytes,
    operator: Member,
    document_id: int | None = None,
) -> Attachment:
    """保存上传的附件。

    处理顺序（校验先于落盘，避免产生垃圾文件）：

    1. 文件名与内容合法性校验
    2. 扩展名白名单校验
    3. 文件大小上限校验
    4. 归属文档校验（文档必须属于该文档库）
    5. 交由存储后端落盘
    6. 写入附件记录

    Args:
        db: 数据库会话。
        space: 所属文档库。
        file_name: 原始文件名。
        data: 文件内容。
        operator: 上传人。
        document_id: 归属文档 id；``None`` 表示库级附件。

    Returns:
        新建的附件记录。

    Raises:
        ValidationError: 文件名非法、后缀不在白名单或超过大小上限。
        NotFoundError: 归属文档不存在或不属于该库。
        StorageError: 落盘失败。
    """
    safe_name = _validate_file_name(file_name)
    extension = _extract_extension(safe_name)
    _check_extension_allowed(db, extension)
    _check_size_limit(db, len(data))

    if document_id is not None:
        document = db.get(Document, document_id)
        if document is None or document.space_id != space.space_id:
            raise NotFoundError("归属文档不存在")

    backend = registry.get_default_storage()
    if backend is None:
        # 存储插件未注册说明部署不完整，属于服务端配置错误
        raise StorageError("存储后端未就绪")

    relative_path = backend.save(f"{space.identify}/{safe_name}", data)

    attachment = Attachment(
        space_id=space.space_id,
        document_id=document_id,
        file_name=safe_name,
        file_path=relative_path,
        file_size=float(len(data)),
        file_ext=extension,
        create_at=operator.member_id,
    )
    db.add(attachment)
    db.flush()
    # 下载入口走带权限校验的接口，静态路径会绕过可见性判定
    attachment.http_path = f"/api/attachments/{attachment.attachment_id}/download"

    db.commit()
    db.refresh(attachment)
    logger.info(
        "附件上传成功 (attachment_id=%s, space_id=%s, document_id=%s, size=%s)",
        attachment.attachment_id,
        space.space_id,
        document_id,
        len(data),
    )
    return attachment


def read_attachment_content(db: Session, attachment: Attachment) -> bytes:
    """读取附件的物理内容。

    Args:
        db: 数据库会话。
        attachment: 附件记录。

    Returns:
        文件内容字节。

    Raises:
        StorageError: 存储后端未就绪或读取失败。
    """
    backend = registry.get_default_storage()
    if backend is None:
        raise StorageError("存储后端未就绪")
    return backend.read(attachment.file_path)


def delete_attachment(db: Session, attachment: Attachment) -> None:
    """删除附件记录与物理文件。

    物理文件删除失败不回滚数据库记录：文件已不在磁盘上时保留记录
    只会造成一条永远下载失败的脏数据，删除它更符合「用户意图」。

    Args:
        db: 数据库会话。
        attachment: 目标附件。
    """
    delete_attachments(db, [attachment])


def delete_attachments(db: Session, attachments: list[Attachment]) -> None:
    """批量删除附件记录与物理文件。

    Args:
        db: 数据库会话。
        attachments: 目标附件列表。
    """
    if not attachments:
        return

    backend = registry.get_default_storage()
    paths = [item.file_path for item in attachments]

    for attachment in attachments:
        db.delete(attachment)
    db.commit()

    if backend is not None:
        for path in paths:
            try:
                backend.delete(path)
            except StorageError:
                logger.exception("附件物理文件删除失败 (file_path=%s)", path)
    logger.info("附件批量删除成功 (count=%s)", len(paths))


def purge_files(file_paths: list[str]) -> None:
    """批量清理附件的物理文件。

    只接受路径字符串而非 ORM 对象：文档删除会触发 ``expire_all()``，
    此后再访问已级联删除的 ORM 对象属性会抛 ``ObjectDeletedError``。

    清理失败只记日志，不影响删除流程的成败（记录已不存在，留着文件只是浪费磁盘）。

    Args:
        file_paths: 待清理的相对存储路径列表。
    """
    if not file_paths:
        return

    backend = registry.get_default_storage()
    if backend is None:
        return

    for path in file_paths:
        try:
            backend.delete(path)
        except StorageError:
            logger.exception("附件物理文件删除失败 (file_path=%s)", path)


def list_attachments_by_document_ids(db: Session, document_ids: list[int]) -> list[str]:
    """按文档 id 批量取附件的相对存储路径（用于文档删除时清理物理文件）。

    只返回路径字符串而非 ORM 对象：文档删除会触发 ``expire_all()``，
    此后再访问已级联删除的 ORM 对象属性会抛 ``ObjectDeletedError``。

    Args:
        db: 数据库会话。
        document_ids: 文档 id 列表。

    Returns:
        附件的相对存储路径列表。
    """
    if not document_ids:
        return []
    stmt = select(Attachment.file_path).where(Attachment.document_id.in_(document_ids))
    return list(db.scalars(stmt).all())


def list_attachment_paths_by_space_id(db: Session, space_id: int) -> list[str]:
    """按文档库 id 取全部附件的相对存储路径（用于文档库删除时清理物理文件）。

    Args:
        db: 数据库会话。
        space_id: 文档库 id。

    Returns:
        附件的相对存储路径列表。
    """
    stmt = select(Attachment.file_path).where(Attachment.space_id == space_id)
    return list(db.scalars(stmt).all())


def _validate_file_name(file_name: str) -> str:
    """校验并归一化原始文件名。

    只保留末段（去掉客户端可能携带的路径），去掉控制字符，
    并限制长度，避免超长名撑爆数据库列。

    Raises:
        ValidationError: 文件名为空。
    """
    base = file_name.replace("\\", "/").split("/")[-1].strip()
    if not base:
        raise ValidationError("文件名不能为空")
    # 控制字符在部分文件系统与响应头中会造成异常行为，直接剔除
    cleaned = "".join(char for char in base if char.isprintable())
    if not cleaned:
        raise ValidationError("文件名非法")
    return cleaned[:255]


def _extract_extension(file_name: str) -> str:
    """取小写扩展名（含点）；无扩展名时返回空串。"""
    return Path(file_name).suffix.lower()


def _check_extension_allowed(db: Session, extension: str) -> None:
    """校验扩展名是否在白名单内。

    白名单来自配置项 ``upload_extensions``（后台可改，``settings`` 提供默认值）；
    出现 ``*`` 表示不限制后缀。

    Raises:
        ValidationError: 后缀不在白名单内。
    """
    allowed = {
        item.lower().lstrip(".") for item in option_service.get_list(db, "upload_extensions")
    }
    if WILDCARD_EXTENSION in allowed:
        return
    if not extension:
        raise ValidationError("文件必须带扩展名")
    if extension.lstrip(".") not in allowed:
        raise ValidationError(f"不允许上传 {extension} 类型的文件")


def _check_size_limit(db: Session, size: int) -> None:
    """校验文件大小是否超过配置上限。

    上限来自配置项 ``max_upload_size``（后台可改，``settings`` 提供默认值）。

    Raises:
        ValidationError: 超过大小上限。
    """
    limit = option_service.get_int(db, "max_upload_size")
    if limit > 0 and size > limit:
        limit_mb = limit / 1024 / 1024
        raise ValidationError(f"文件大小超过限制（{limit_mb:.1f}MB）")
