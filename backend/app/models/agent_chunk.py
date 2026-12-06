"""智能体检索层的数据表：切片与向量。

**为什么切片与向量落在 per_doc 库**（规则 B4）：
配置、切片、向量三类数据必须**永远**在 per_doc 库 —— 它们要随文档库一起备份、
一起被后台管理页管理，不随 agent 的可插拔 Store 后端切换而搬家。

**表是派生数据**：``md_agent_chunks`` 与 ``md_agent_embeddings`` 都可以从
``md_documents.markdown`` 重新算出来。丢了必须能自愈 —— 这是索引同步链路
（规则 B7）的设计前提。

**为什么不在后端算 embedding**（规则 A2）：
per_doc 后端不装模型依赖。切片与嵌入的计算在 agent 服务侧完成，
后端只负责**存取**与**检索排序**（见 ``app.services.agent_index_service``）。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, table_name


class AgentChunk(Base):
    """文档切片（检索单元）。

    Attributes:
        chunk_id: 自增主键；同时作为 FTS5 虚表的 rowid。
        document_id: 所属文档 id。
        space_id: 所属文档库 id（冗余一份，避免检索时每次都 join 文档表）。
        ordinal: 文档内切片序号，从 0 开始，与原文顺序一致。
        heading_path: 标题面包屑（如 ``"部署指南 > 环境变量"``），
            命中时能让模型知道「这段话在文档的哪一节」。
        content: 切片正文。
        token_count: token 估算值。
        source_hash: **正文内容的 sha256** —— 检索时用它判断索引是否过期
            （规则 B7：内容哈希比时间戳精确，改了又改回原样时索引依然有效）。
        create_time: 创建时间。
        modify_time: 最后修改时间。
    """

    __tablename__ = table_name("agent_chunks")
    __table_args__ = (
        UniqueConstraint("document_id", "ordinal", name="uq_agent_chunk_document_ordinal"),
    )

    chunk_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey(f"{table_name('documents')}.document_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    space_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    heading_path: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    create_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    modify_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class AgentEmbedding(Base):
    """切片向量。

    Attributes:
        chunk_id: 所属切片 id（主键，同时是外键）。
        provider: 嵌入提供方（``local`` / ``openai_compat``）。
        model: 嵌入模型名。
        dim: 向量维度。
        vector: float32 小端数组的字节串。
        create_time: 创建时间。
    """

    __tablename__ = table_name("agent_embeddings")

    chunk_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey(f"{table_name('agent_chunks')}.chunk_id", ondelete="CASCADE"),
        primary_key=True,
    )
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    dim: Mapped[int] = mapped_column(Integer, nullable=False)
    vector: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    create_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


__all__ = ["AgentChunk", "AgentEmbedding"]
