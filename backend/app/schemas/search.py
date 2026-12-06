"""搜索模块的数据契约。

- ``SearchItemOut``：单条搜索结果（不含正文全文，只带摘要片段）
- ``SearchResultOut``：分页搜索结果
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class SearchItemOut(BaseModel):
    """单条搜索结果。"""

    document_id: int = Field(description="文档 id")
    document_name: str = Field(description="文档名称")
    space_id: int = Field(description="所属文档库 id")
    space_name: str = Field(description="所属文档库名称")
    space_identify: str = Field(description="所属文档库标识")
    parent_id: int = Field(default=0, description="父节点 id")
    version: int = Field(default=1, description="文档版本号")
    snippet: str = Field(default="", description="命中位置的上下文摘要")
    score: float = Field(default=0.0, description="相关度分数，越小越相关")
    modify_time: datetime | None = Field(default=None, description="最后修改时间")


class SearchResultOut(BaseModel):
    """分页搜索结果。"""

    total: int = Field(default=0, description="命中总数")
    page: int = Field(default=1)
    page_size: int = Field(default=20)
    keyword: str = Field(default="", description="原始关键词")
    scope: str = Field(default="all", description="搜索范围：all / space")
    engine: str = Field(default="fts", description="检索引擎：fts / like")
    items: list[SearchItemOut] = Field(default_factory=list)
