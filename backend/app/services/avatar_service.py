"""头像业务逻辑。

职责边界：
- 校验头像文件（扩展名白名单、大小上限）
- 交由存储插件落盘（物理文件名随机化由插件负责）
- 把头像地址写入 ``md_members.avatar``

与 ``attachment_service`` 的区别：附件挂在文档库 / 文档下，
头像属于**用户**，不占用文档库的附件配额，也不需要文档库可见性判定。
因此单独成模块，不复用附件表 —— 强行复用会让「文档级附件」模型
背上「用户级资源」的语义。

物理文件落在存储插件的 ``avatars`` 命名空间下，
原始文件名只保存在 ``md_members.avatar`` 的地址里，不落盘。
"""

from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, StorageError, ValidationError
from app.models.member import Member
from app.plugins import registry

logger = logging.getLogger(__name__)

# 允许的头像扩展名（小写，含点）
AVATAR_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")

# 存储命名空间；与存储插件的命名空间字符集规则兼容
AVATAR_NAMESPACE = "avatars"

# 头像大小上限（字节）。头像只用于界面小图，超过 2MB 视为异常。
AVATAR_MAX_SIZE = 2 * 1024 * 1024


def save_avatar(db: Session, member: Member, file_name: str, data: bytes) -> str:
    """保存头像并更新用户记录。

    处理顺序（校验先于落盘，避免产生垃圾文件）：

    1. 内容非空校验
    2. 大小上限校验
    3. 扩展名白名单校验
    4. 交由存储后端落盘
    5. 写入 ``md_members.avatar``

    Args:
        db: 数据库会话。
        member: 当前用户。
        file_name: 原始文件名。
        data: 文件内容。

    Returns:
        头像的可访问地址。

    Raises:
        ValidationError: 文件为空、超过大小上限或后缀不在白名单。
        StorageError: 存储后端未就绪或落盘失败。
    """
    if not data:
        raise ValidationError("上传文件为空")
    if len(data) > AVATAR_MAX_SIZE:
        limit_mb = AVATAR_MAX_SIZE / 1024 / 1024
        raise ValidationError(f"头像大小超过限制（{limit_mb:.1f}MB）")

    extension = Path(file_name.replace("\\", "/").split("/")[-1]).suffix.lower()
    if extension not in AVATAR_EXTENSIONS:
        allowed = "、".join(item.lstrip(".") for item in AVATAR_EXTENSIONS)
        raise ValidationError(f"头像仅支持 {allowed} 格式")

    backend = registry.get_default_storage()
    if backend is None:
        raise StorageError("存储后端未就绪")

    relative = backend.save(f"{AVATAR_NAMESPACE}/{member.account}{extension}", data)

    # 地址指向带鉴权的下载接口，静态路径会绕过用户可见性判定；
    # 物理路径单独记录 —— 存储插件会随机化落盘名，无法从账号反推
    http_path = f"/api/auth/avatar/{member.member_id}"
    member.avatar = http_path
    member.avatar_path = relative
    db.commit()
    db.refresh(member)
    logger.info("头像上传成功 (member_id=%s, size=%s)", member.member_id, len(data))
    return http_path


def read_avatar(db: Session, member_id: int) -> tuple[bytes, str]:
    """读取头像内容。

    Args:
        db: 数据库会话。
        member_id: 用户 id。

    Returns:
        ``(文件内容, 扩展名)`` 二元组。

    Raises:
        NotFoundError: 用户不存在或未设置头像。
        StorageError: 存储后端未就绪或读取失败。
    """
    member = db.get(Member, member_id)
    if member is None:
        raise NotFoundError("用户不存在")
    if not member.avatar or not member.avatar_path:
        raise NotFoundError("该用户未设置头像")

    backend = registry.get_default_storage()
    if backend is None:
        raise StorageError("存储后端未就绪")
    return backend.read(member.avatar_path), _extension_of(member.avatar_path)


def delete_avatar(db: Session, member: Member) -> None:
    """清除用户头像（记录与物理文件）。

    物理文件删除失败只记日志 —— 留着文件只是浪费磁盘，
    而头像本身没有「必须删除」的语义约束。

    Args:
        db: 数据库会话。
        member: 目标用户。
    """
    path = member.avatar_path
    member.avatar = None
    member.avatar_path = None
    db.commit()

    if path:
        backend = registry.get_default_storage()
        if backend is not None:
            try:
                backend.delete(path)
            except StorageError:
                logger.exception("头像物理文件删除失败 (member_id=%s)", member.member_id)
    logger.info("头像已清除 (member_id=%s)", member.member_id)


def _extension_of(file_path: str) -> str:
    """从物理路径取扩展名；取不到时退回 png。"""
    suffix = Path(file_path).suffix.lower()
    if suffix in AVATAR_EXTENSIONS:
        return suffix
    return ".png"
