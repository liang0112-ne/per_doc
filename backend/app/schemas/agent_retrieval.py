"""检索层的内部通道契约（agent ↔ per_doc）。

**这是跨进程契约，两端各有一份实现**：
agent 侧 ``agent/app/retrieval/`` 消费，per_doc 侧本模块校验。

**为什么切片与向量要经内部通道而不是让 agent 直连数据库**（规则 A3）：
agent 服务对文档库没有自己的权限模型，直连库就等于绕过了 per_doc 的
可见性判定。而且 per_doc 侧的**分词口径**（jieba 搜索引擎模式）是权威的，
让 agent 自己分词必然对不上 —— 检索静默失效比报错更难排查。

**四条通道的分工**：

| 通道 | 方向 | 用途 |
|---|---|---|
| ``POST /internal/agent/index/document`` | agent → per_doc | 写入某篇文档的切片与向量 |
| ``POST /internal/agent/index/delete`` | agent → per_doc | 删除若干文档的切片与向量 |
| ``GET /internal/agent/index/embeddings`` | agent → per_doc | 分页拉取向量（构建内存索引） |
| ``GET /internal/agent/index/states`` | agent → per_doc | 拉取「文档 → 索引哈希」映射（新鲜度校验） |

**为什么写入走 agent → per_doc 而不反过来**：
切片与嵌入的**计算**需要模型依赖（fastembed / 嵌入 API），
per_doc 后端按规则 A2 不装模型依赖。计算只能在 agent 侧做，
算完再经内部通道落库 —— 落库的**事务边界与审计**仍在 per_doc 一侧。

**向量传输用 base64**：JSON 没有二进制的标准表示，base64 是最省事且
各语言都有内置实现的选择。字节串先在 per_doc 侧做长度上限校验，
避免异常 payload 打爆 agent 的内存。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class AgentChunkItem(BaseModel):
    """一个切片的写入载荷。

    Attributes:
        ordinal: 文档内切片序号，从 0 开始，必须与原文顺序一致。
        heading_path: 标题面包屑（如 ``"部署指南 > 环境变量"``）。
        content: 切片正文。
        token_count: token 估算值。
    """

    ordinal: int = Field(ge=0, le=100_000)
    heading_path: str = Field(default="", max_length=500)
    content: str = Field(default="", max_length=200_000)
    token_count: int = Field(default=0, ge=0, le=10_000_000)


class AgentEmbeddingItem(BaseModel):
    """一个向量的写入载荷。

    Attributes:
        ordinal: 对应的切片序号（**不是** chunk_id —— chunk_id 由 per_doc 分配）。
        provider: 嵌入提供方（``local`` / ``openai_compat``）。
        model: 嵌入模型名。
        dim: 向量维度。
        vector: float32 小端字节串的 base64 文本。
    """

    ordinal: int = Field(ge=0, le=100_000)
    provider: str = Field(default="local", min_length=1, max_length=50)
    model: str = Field(default="", max_length=100)
    dim: int = Field(ge=1, le=8192)
    vector: str = Field(min_length=1, max_length=131_072)


class AgentIndexWriteRequest(BaseModel):
    """写入某篇文档的切片与向量。

    Attributes:
        document_id: 目标文档 id。
        space_id: 所属文档库 id。
        source_hash: 正文内容的 sha256 —— 检索时用它判断索引是否过期。
        chunks: 切片列表，**按 ordinal 升序**。
        embeddings: 向量列表；``ordinal`` 对应 ``chunks`` 中的序号。
    """

    document_id: int = Field(ge=1)
    space_id: int = Field(ge=1)
    source_hash: str = Field(min_length=1, max_length=64)
    chunks: list[AgentChunkItem] = Field(default_factory=list, max_length=10_000)
    embeddings: list[AgentEmbeddingItem] = Field(default_factory=list, max_length=10_000)


class AgentIndexWriteOut(BaseModel):
    """切片写入响应。

    Attributes:
        success: 是否写入成功。
        chunk_count: 写入的切片数。
        source_hash: 实际落库的正文哈希。
    """

    success: bool = Field(description="是否写入成功")
    chunk_count: int = Field(default=0, description="写入的切片数")
    source_hash: str = Field(default="", description="落库的正文哈希")


class AgentIndexDeleteRequest(BaseModel):
    """删除若干文档的切片与向量。

    Attributes:
        document_ids: 目标文档 id 列表。
    """

    document_ids: list[int] = Field(default_factory=list, max_length=10_000)


class AgentIndexDeleteOut(BaseModel):
    """切片删除响应。

    Attributes:
        success: 是否删除成功。
        chunk_count: 删除的切片数。
    """

    success: bool = Field(description="是否删除成功")
    chunk_count: int = Field(default=0, description="删除的切片数")


class AgentEmbeddingRecord(BaseModel):
    """一条向量记录（拉取响应）。

    Attributes:
        chunk_id: 切片 id。
        space_id: 所属文档库 id。
        provider: 嵌入提供方。
        model: 嵌入模型名。
        dim: 向量维度。
        vector: float32 小端字节串的 base64 文本。
    """

    chunk_id: int = Field(description="切片 id")
    space_id: int = Field(description="文档库 id")
    provider: str = Field(default="", description="嵌入提供方")
    model: str = Field(default="", description="嵌入模型名")
    dim: int = Field(default=0, description="向量维度")
    vector: str = Field(default="", description="向量的 base64 文本")


class AgentEmbeddingPageOut(BaseModel):
    """向量分页响应。

    Attributes:
        records: 向量记录列表。
        next_after_chunk_id: 下一批的游标；为 0 表示已到末尾。
    """

    records: list[AgentEmbeddingRecord] = Field(default_factory=list)
    next_after_chunk_id: int = Field(default=0, description="下一批游标，0 表示末尾")


class AgentIndexStateOut(BaseModel):
    """索引状态响应（新鲜度校验）。

    Attributes:
        states: 文档 id 到正文哈希的映射。
        total_chunks: 切片总数。
    """

    states: dict[int, str] = Field(default_factory=dict)
    total_chunks: int = Field(default=0)


class AgentChunkHitOut(BaseModel):
    """一条切片检索命中。

    Attributes:
        chunk_id: 切片 id。
        document_id: 所属文档 id。
        space_id: 所属文档库 id。
        ordinal: 文档内切片序号。
        heading_path: 标题面包屑。
        content: 切片正文。
        token_count: token 估算值。
        bm25_score: BM25 分数（越小越相关）。
        document_name: 文档名 —— 引用溯源与前端展示都要它。
        space_identify: 文档库短标识 —— 前端拼跳转链接要用。
        space_name: 文档库名。
    """

    chunk_id: int = Field(description="切片 id")
    document_id: int = Field(description="文档 id")
    space_id: int = Field(description="文档库 id")
    ordinal: int = Field(default=0, description="文档内切片序号")
    heading_path: str = Field(default="", description="标题面包屑")
    content: str = Field(default="", description="切片正文")
    token_count: int = Field(default=0, description="token 估算值")
    bm25_score: float = Field(default=0.0, description="BM25 分数")
    document_name: str = Field(default="", description="文档名")
    space_identify: str = Field(default="", description="文档库短标识")
    space_name: str = Field(default="", description="文档库名")


class AgentStaleOut(BaseModel):
    """过期文档列表响应。

    Attributes:
        document_ids: 索引已过期的文档 id 列表。
        total: 数量。
    """

    document_ids: list[int] = Field(default_factory=list)
    total: int = Field(default=0)


class AgentChunkSearchOut(BaseModel):
    """切片检索响应。

    Attributes:
        chunks: 命中列表（已按相关度排序）。
        total: 命中条数。
    """

    chunks: list[AgentChunkHitOut] = Field(default_factory=list)
    total: int = Field(default=0)


class AgentChunkDetailItem(BaseModel):
    """一条切片的完整详情（含文档名与文档库标识）。

    **为什么要带文档名与库标识**：引用溯源要呈现「文档名 + 章节路径」，
    前端还要能拼出跳转链接 —— 这些都需要文档名与库的短标识，
    而切片表里只有 ``document_id`` 与 ``space_id``。

    Attributes:
        chunk_id: 切片 id。
        document_id: 文档 id。
        space_id: 文档库 id。
        ordinal: 文档内切片序号。
        heading_path: 标题面包屑。
        content: 切片正文。
        token_count: token 估算值。
        document_name: 文档名。
        space_identify: 文档库短标识（用于拼跳转链接）。
        space_name: 文档库名。
    """

    chunk_id: int = Field(description="切片 id")
    document_id: int = Field(description="文档 id")
    space_id: int = Field(description="文档库 id")
    ordinal: int = Field(default=0, description="文档内切片序号")
    heading_path: str = Field(default="", description="标题面包屑")
    content: str = Field(default="", description="切片正文")
    token_count: int = Field(default=0, description="token 估算值")
    document_name: str = Field(default="", description="文档名")
    space_identify: str = Field(default="", description="文档库短标识")
    space_name: str = Field(default="", description="文档库名")


class AgentChunkDetailOut(BaseModel):
    """切片详情响应（含正文与文档名）。

    Attributes:
        chunks: 切片详情列表。
        total: 条数。
    """

    chunks: list[AgentChunkDetailItem] = Field(default_factory=list)
    total: int = Field(default=0, description="切片条数")


class AgentChunkNeighborsOut(BaseModel):
    """切片邻读响应。

    Attributes:
        chunks: 邻接切片列表（按 ordinal 升序，含锚点自身）。
        anchor_ordinal: 锚点切片的序号。
        total: 条数。
    """

    chunks: list[AgentChunkHitOut] = Field(default_factory=list)
    anchor_ordinal: int = Field(default=0, description="锚点切片的文档内序号")
    total: int = Field(default=0, description="邻接切片条数")


class AgentDocumentContentOut(BaseModel):
    """文档正文响应。

    Attributes:
        document_id: 文档 id。
        space_id: 所属文档库 id。
        document_name: 文档名称。
        markdown: 文档正文。
        source_hash: 正文的 sha256 —— agent 侧用它算切片、比对新鲜度。
    """

    document_id: int = Field(description="文档 id")
    space_id: int = Field(description="文档库 id")
    document_name: str = Field(default="", description="文档名称")
    markdown: str = Field(default="", description="文档正文")
    source_hash: str = Field(default="", description="正文 sha256")


__all__ = [
    "AgentChunkDetailItem",
    "AgentChunkDetailOut",
    "AgentChunkHitOut",
    "AgentChunkItem",
    "AgentChunkNeighborsOut",
    "AgentChunkSearchOut",
    "AgentDocumentContentOut",
    "AgentEmbeddingItem",
    "AgentEmbeddingPageOut",
    "AgentEmbeddingRecord",
    "AgentIndexDeleteOut",
    "AgentIndexDeleteRequest",
    "AgentIndexStateOut",
    "AgentIndexWriteOut",
    "AgentIndexWriteRequest",
    "AgentStaleOut",
]
