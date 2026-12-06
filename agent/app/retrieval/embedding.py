"""嵌入向量提供方。

**两种实现**：

| provider | 实现 | 依赖 | 适用 |
|---|---|---|---|
| ``local`` | fastembed（本地 ONNX 模型） | ``fastembed``（可选依赖） | 默认 —— 本地免费离线，无需 Key |
| ``openai_compat`` | OpenAI 兼容 ``/embeddings`` 端点 | ``httpx`` | 硅基流动 / DashScope / OpenAI / Ollama |

**为什么本地优先**：个人与小团队场景下，「装了就能用、不用申请 Key、
数据不出内网」比嵌入质量的一点点提升更重要。本地跑 bge-small-zh-v1.5
在万级切片规模上是毫秒级的。

**fastembed 是可选依赖**：不装它时 ``local`` 提供方直接不可用，
检索自动退回纯 BM25 关键词路 —— 默认安装路径不受影响。

**配置来源**：``retrieval`` 分组（经 ``app.config.provider`` 拉取）。
**规则 A12**：嵌入的 base_url / api_key 同样以数据库为唯一权威源，
不读环境变量。
"""

from __future__ import annotations

import base64
import logging
import struct
from typing import Any, Protocol

import httpx

logger = logging.getLogger(__name__)

# 本地模型默认名（与 ERP-AGENT 同一模型，认知成本为零）
DEFAULT_LOCAL_MODEL = "BAAI/bge-small-zh-v1.5"

# 向量维度上限：超过就是异常数据，不该进内存索引
MAX_DIM = 8192


class EmbeddingProvider(Protocol):
    """嵌入提供方。

    实现类必须提供 ``name`` 属性与 ``embed`` 方法。
    """

    name: str

    def embed(self, texts: list[str]) -> list[list[float]]:
        """把一批文本转成向量。

        Args:
            texts: 待嵌入的文本列表。

        Returns:
            与 ``texts`` 等长的向量列表；失败时返回空列表。
        """
        ...


class LocalEmbeddingProvider:
    """本地嵌入提供方（fastembed）。

    **模型只加载一次**：fastembed 的模型加载要几百毫秒，
    每次调用都重载会让索引重建慢到不可用。

    Attributes:
        name: 提供方标识。
    """

    name = "local"

    def __init__(self, model_name: str = DEFAULT_LOCAL_MODEL) -> None:
        """初始化提供方。

        Args:
            model_name: fastembed 模型名。
        """
        self._model_name = model_name or DEFAULT_LOCAL_MODEL
        self._model: Any | None = None

    @property
    def model_name(self) -> str:
        """当前模型名。"""
        return self._model_name

    def embed(self, texts: list[str]) -> list[list[float]]:
        """把文本转成向量。

        Args:
            texts: 待嵌入的文本列表。

        Returns:
            向量列表；模型不可用时返回空列表。
        """
        if not texts:
            return []
        model = self._load()
        if model is None:
            return []
        try:
            vectors = model.embed(texts)
        except Exception:  # noqa: BLE001 - 嵌入失败降级为「无向量」，不该中断索引
            logger.exception("本地嵌入计算失败")
            return []
        return [[float(value) for value in vector] for vector in vectors]

    def _load(self) -> Any | None:
        """加载模型（只加载一次）。

        Returns:
            fastembed 模型实例；不可用时返回 ``None``。
        """
        if self._model is not None:
            return self._model
        try:
            from fastembed import TextEmbedding  # noqa: PLC0415 - 延迟导入，可选依赖
        except ImportError:
            logger.warning("未安装 fastembed，本地嵌入不可用（检索退回纯关键词路）")
            return None
        try:
            self._model = TextEmbedding(model_name=self._model_name)
        except Exception:  # noqa: BLE001 - 模型下载失败等
            logger.exception("加载本地嵌入模型失败：%s", self._model_name)
            return None
        logger.info("本地嵌入模型已加载：%s", self._model_name)
        return self._model


class OpenAICompatEmbeddingProvider:
    """OpenAI 兼容嵌入提供方。

    **兼容的是协议不是模型**：硅基流动、DashScope、OpenAI、Ollama
    都提供 ``POST {base_url}/embeddings``，请求体 ``{"model": ..., "input": [...]}``，
    响应体 ``{"data": [{"embedding": [...]}, ...]}``。

    Attributes:
        name: 提供方标识。
    """

    name = "openai_compat"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout: int = 60,
        batch_size: int = 16,
    ) -> None:
        """初始化提供方。

        Args:
            base_url: 嵌入 API 基地址。
            api_key: API Key（只在内存中短暂持有，规则 A13）。
            model: 模型名。
            timeout: 单次请求超时（秒）。
            batch_size: 单次请求的最大文本条数。
        """
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._timeout = timeout
        self._batch_size = max(1, batch_size)

    def embed(self, texts: list[str]) -> list[list[float]]:
        """把文本转成向量。

        **分批请求**：一次发几百条会被服务端限流，且失败时要重试的量太大。

        Args:
            texts: 待嵌入的文本列表。

        Returns:
            向量列表；任一批失败则返回空列表（整体降级，不留半截数据）。
        """
        if not texts:
            return []
        result: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start : start + self._batch_size]
            vectors = self._embed_batch(batch)
            if not vectors:
                logger.warning("嵌入请求失败，整批降级为无向量")
                return []
            result.extend(vectors)
        return result

    def _embed_batch(self, batch: list[str]) -> list[list[float]]:
        """发一批嵌入请求。

        Args:
            batch: 文本列表。

        Returns:
            向量列表；失败时返回空列表。
        """
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        payload = {"model": self._model, "input": batch}
        try:
            with httpx.Client(timeout=self._timeout) as client:
                response = client.post(
                    f"{self._base_url}/embeddings",
                    json=payload,
                    headers=headers,
                )
                response.raise_for_status()
                data = response.json()
        except (httpx.HTTPError, ValueError):
            logger.exception("嵌入 API 请求失败")
            return []

        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list):
            logger.warning("嵌入 API 响应格式异常")
            return []

        vectors: list[list[float]] = []
        for item in items:
            if not isinstance(item, dict):
                return []
            raw = item.get("embedding")
            if not isinstance(raw, list) or not raw:
                return []
            if len(raw) > MAX_DIM:
                logger.warning("嵌入维度 %s 超过上限，忽略", len(raw))
                return []
            vectors.append([float(value) for value in raw])
        return vectors


def build_provider(config: dict[str, Any]) -> EmbeddingProvider | None:
    """按 ``retrieval`` 分组配置构造嵌入提供方。

    Args:
        config: 检索配置字典。识别的键：

            - ``embedding_provider``：``local`` 或 ``openai_compat``；
            - ``embedding_model``：模型名；
            - ``embedding_base_url``：嵌入 API 地址（``openai_compat`` 用）；
            - ``embedding_api_key``：嵌入 API Key（``openai_compat`` 用）。

    Returns:
        提供方实例；配置不足时返回 ``None``（检索退回纯关键词路）。
    """
    provider = str(config.get("embedding_provider") or "local").strip().lower()
    model = str(config.get("embedding_model") or DEFAULT_LOCAL_MODEL)

    if provider == "openai_compat":
        base_url = str(config.get("embedding_base_url") or "").strip()
        api_key = str(config.get("embedding_api_key") or "").strip()
        if not base_url or not model:
            logger.warning("嵌入配置缺少 base_url 或 model，退回本地提供方")
            provider = "local"
        else:
            return OpenAICompatEmbeddingProvider(
                base_url=base_url,
                api_key=api_key,
                model=model,
            )

    if provider != "local":
        logger.warning("未知的嵌入提供方 %s，退回 local", provider)

    return LocalEmbeddingProvider(model_name=model)


def vector_to_bytes(vector: list[float]) -> bytes:
    """把浮点列表编码成 float32 小端字节串。

    Args:
        vector: 浮点列表。

    Returns:
        字节串。
    """
    return struct.pack(f"<{len(vector)}f", *vector)


def vector_to_base64(vector: list[float]) -> str:
    """把浮点列表编码成 base64 文本（用于内部通道传输）。

    Args:
        vector: 浮点列表。

    Returns:
        base64 文本。
    """
    return base64.b64encode(vector_to_bytes(vector)).decode("ascii")


def vector_to_bytes_from_base64(raw: str) -> bytes:
    """把 base64 文本解码回字节串。

    Args:
        raw: base64 文本。

    Returns:
        字节串；解码失败时返回空字节串。
    """
    try:
        return base64.b64decode(raw, validate=True)
    except (ValueError, TypeError):
        return b""


__all__ = [
    "DEFAULT_LOCAL_MODEL",
    "EmbeddingProvider",
    "LocalEmbeddingProvider",
    "MAX_DIM",
    "OpenAICompatEmbeddingProvider",
    "build_provider",
    "vector_to_base64",
    "vector_to_bytes",
    "vector_to_bytes_from_base64",
]
