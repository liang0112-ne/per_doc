"""agent 侧的契约测试：内部通道路径与 per_doc 侧的约定一致。

**为什么两侧各写一份断言**：规则 A1 —— agent 不 import per_doc 的包，
per_doc 也不 import agent 的包。两边**各自**对着同一份字面量契约断言，
中间没有代码耦合，但契约一旦漂移就会有一侧变红。

**契约的字面量定义**在两侧各写一份（有意重复）：
重复是刻意的 —— 一旦有人把它抽成共享常量，
两侧就又耦合了，漂移检查也就失效了。
"""

from __future__ import annotations

from pathlib import Path


class TestInternalPathContract:
    """内部通道路径契约。"""

    #: 与 per_doc 侧约定的路径字面量（有意重复，不抽成共享常量）
    CONTRACT_PATHS = (
        "/api/internal/agent/index/document",
        "/api/internal/agent/index/delete",
        "/api/internal/agent/index/embeddings",
        "/api/internal/agent/index/states",
        "/api/internal/agent/index/stale",
        "/api/internal/agent/index/chunks",
        "/api/internal/agent/index/document/{document_id}",
    )

    def test_service_constants_match_contract(self) -> None:
        """服务里的路径常量与契约一致。"""
        from app.retrieval.service import (
            INDEX_DELETE_PATH,
            INDEX_DOCUMENT_PATH,
            INDEX_EMBEDDINGS_PATH,
            INDEX_SEARCH_PATH,
            INDEX_STALE_PATH,
            INDEX_STATES_PATH,
            INDEX_WRITE_PATH,
        )

        assert INDEX_WRITE_PATH == "/api/internal/agent/index/document"
        assert INDEX_DELETE_PATH == "/api/internal/agent/index/delete"
        assert INDEX_EMBEDDINGS_PATH == "/api/internal/agent/index/embeddings"
        assert INDEX_STATES_PATH == "/api/internal/agent/index/states"
        assert INDEX_STALE_PATH == "/api/internal/agent/index/stale"
        assert INDEX_SEARCH_PATH == "/api/internal/agent/index/chunks"
        assert (
            INDEX_DOCUMENT_PATH == "/api/internal/agent/index/document/{document_id}"
        )

    def test_contract_paths_are_all_used(self) -> None:
        """契约里的每条路径都被服务用到了。"""
        from app.retrieval.service import (
            INDEX_DELETE_PATH,
            INDEX_DOCUMENT_PATH,
            INDEX_EMBEDDINGS_PATH,
            INDEX_SEARCH_PATH,
            INDEX_STALE_PATH,
            INDEX_STATES_PATH,
            INDEX_WRITE_PATH,
        )

        used = {
            INDEX_WRITE_PATH,
            INDEX_DELETE_PATH,
            INDEX_EMBEDDINGS_PATH,
            INDEX_STATES_PATH,
            INDEX_STALE_PATH,
            INDEX_SEARCH_PATH,
            INDEX_DOCUMENT_PATH,
        }
        assert used == set(self.CONTRACT_PATHS)


class TestNotificationPathContract:
    """索引重建通知的路径契约。"""

    def test_per_doc_client_targets_notify_route(self) -> None:
        """per_doc 侧的通知客户端指向 agent 的通知路由。

        **这里读的是 per_doc 的源码**（跨仓库读文件，不是 import）——
        规则 A1 禁止的是「import per_doc 的包」，读一个路径字面量
        不产生运行时耦合。
        """
        source = (
            Path(__file__).resolve().parents[2]
            / "backend"
            / "app"
            / "clients"
            / "agent_client.py"
        ).read_text(encoding="utf-8")

        assert '"/agent/index/changed"' in source

    def test_agent_exposes_notify_route(self, client: object) -> None:
        """agent 侧确实有这个路由。"""
        response = client.post(  # type: ignore[attr-defined]
            "/agent/index/changed",
            json={"document_ids": []},
            headers={"X-Agent-Token": "test-shared-token-abc123"},
        )

        assert response.status_code == 200


class TestHashContract:
    """哈希口径契约（与 per_doc 侧同义）。

    **这是索引自愈的正确性前提**：口径不一致 →
    永远判定为过期 → 无限重建。
    """

    def test_content_hash_is_sha256_of_utf8(self) -> None:
        """正文哈希是 utf-8 编码后的 sha256。"""
        import hashlib

        from app.retrieval.service import content_hash

        # 显式写 utf-8：这条断言验的就是「用 utf-8 编码」这个契约本身
        expected = hashlib.sha256("环境变量 配置".encode("utf-8")).hexdigest()  # noqa: UP012
        assert content_hash("环境变量 配置") == expected

    def test_empty_content_has_empty_hash(self) -> None:
        """空正文的哈希是空串。"""
        from app.retrieval.service import content_hash

        assert content_hash("") == ""
        assert content_hash(None) == ""


class TestConfigContract:
    """配置来源契约（规则 A12）。"""

    def test_retrieval_config_comes_from_database(self) -> None:
        """检索配置来自 ``retrieval`` 分组，不读环境变量。"""
        import inspect

        from app.retrieval.service import RetrievalService

        source = inspect.getsource(RetrievalService.retrieval_config)
        assert "self._config.group" in source
        assert "os.environ" not in source
        assert "getenv" not in source

    def test_config_provider_targets_internal_channel(self) -> None:
        """配置拉取走内部通道。"""
        from app.config.provider import CONFIG_PATH

        assert CONFIG_PATH == "/api/internal/agent/config"
