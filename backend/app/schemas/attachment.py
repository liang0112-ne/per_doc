"""附件模块的数据契约。

- ``AttachmentOut``：附件元信息
- ``AttachmentListOut``：文档下的附件列表
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AttachmentOut(BaseModel):
    """附件元信息响应。"""

    model_config = ConfigDict(from_attributes=True)

    attachment_id: int
    space_id: int
    document_id: int | None = Field(default=None, description="所属文档 id，为空表示库级附件")
    file_name: str = Field(description="原始文件名")
    file_size: float = Field(default=0.0, description="文件大小（字节）")
    file_ext: str | None = Field(default=None, description="文件扩展名（含点）")
    http_path: str | None = Field(default=None, description="可访问的相对 URL")
    create_time: datetime | None = None
    create_at: int = Field(default=0, description="上传人 id")


class AttachmentListOut(BaseModel):
    """附件列表响应。"""

    total: int = Field(default=0, description="附件总数")
    items: list[AttachmentOut] = Field(default_factory=list)
