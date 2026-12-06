"""历史版本（DocumentHistory）模块的数据契约。

- ``HistoryBriefOut``：历史版本列表项（不含正文，避免列表接口传输大文本）
- ``HistoryOut``：历史版本详情（含 Markdown 与渲染 HTML）
- ``HistoryListOut``：分页列表响应
- ``DiffLineOut`` / ``DiffOut``：版本对比结果
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class HistoryBriefOut(BaseModel):
    """历史版本列表项。"""

    model_config = {"from_attributes": True}

    history_id: int
    document_id: int
    document_name: str | None = None
    action: str = Field(description="操作类型：create / modify / restore")
    action_name: str | None = Field(default=None, description="操作名称")
    member_id: int = Field(description="快照创建者 id")
    modify_at: int = Field(default=0, description="最后修改人 id")
    modify_name: str | None = Field(default=None, description="最后修改人账号")
    version: int = Field(description="快照对应的文档版本号")
    modify_time: datetime | None = None


class HistoryOut(HistoryBriefOut):
    """历史版本详情。"""

    parent_id: int = 0
    markdown: str | None = None
    content: str | None = None
    is_open: int = 0


class HistoryListOut(BaseModel):
    """历史版本分页列表响应。"""

    total: int = Field(description="历史版本总数")
    page: int = Field(default=1)
    page_size: int = Field(default=20)
    items: list[HistoryBriefOut] = Field(default_factory=list)


class DiffLineOut(BaseModel):
    """一行差异。"""

    kind: str = Field(description="差异类型：equal / delete / insert")
    content: str = Field(description="该行文本")
    old_line: int | None = Field(default=None, description="旧文本行号，从 1 开始")
    new_line: int | None = Field(default=None, description="新文本行号，从 1 开始")


class DiffOut(BaseModel):
    """版本对比结果。"""

    history_id: int = Field(description="参与对比的历史版本 id")
    document_id: int
    added: int = Field(default=0, description="新增行数")
    removed: int = Field(default=0, description="删除行数")
    identical: bool = Field(default=False, description="两侧内容是否完全一致")
    lines: list[DiffLineOut] = Field(default_factory=list)


class DiffCompareOut(BaseModel):
    """两个历史版本互比的对比结果。

    与 ``DiffOut`` 的差别：多了两端的历史版本 id 与名称，
    前端据此在差异面板标题上标明「A → B」。

    方向语义与 ``DiffOut`` 一致：``base`` 是旧内容，``target`` 是新内容，
    删除行在前、新增行在后。
    """

    base_history_id: int = Field(description="基准（旧）版本 id")
    target_history_id: int = Field(description="目标（新）版本 id")
    base_version: int = Field(default=0, description="基准版本的文档版本号")
    target_version: int = Field(default=0, description="目标版本的文档版本号")
    document_id: int
    added: int = Field(default=0, description="新增行数")
    removed: int = Field(default=0, description="删除行数")
    identical: bool = Field(default=False, description="两侧内容是否完全一致")
    lines: list[DiffLineOut] = Field(default_factory=list)
