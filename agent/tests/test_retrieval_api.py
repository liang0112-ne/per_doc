"""索引重建接口测试（per_doc → agent）。

**鉴权是重点**：这个接口能让 agent 侧按 id 重建索引，
必须是「只有持有共享密钥的人能调」。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import TEST_SERVICE_TOKEN


class TestIndexChanged:
    """索引变更通知。"""

    def test_rejects_missing_token(self, client: TestClient) -> None:
        """缺密钥拒绝（fail-closed）。"""
        response = client.post("/agent/index/changed", json={"document_ids": [1]})

        assert response.status_code == 401

    def test_rejects_wrong_token(self, client: TestClient) -> None:
        """错密钥拒绝。"""
        response = client.post(
            "/agent/index/changed",
            json={"document_ids": [1]},
            headers={"X-Agent-Token": "wrong"},
        )

        assert response.status_code == 401

    def test_accepts_empty_list(self, client: TestClient) -> None:
        """空列表被受理（无操作）。"""
        response = client.post(
            "/agent/index/changed",
            json={"document_ids": []},
            headers={"X-Agent-Token": TEST_SERVICE_TOKEN},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["success"] is True
        assert payload["accepted"] == 0

    def test_accepts_document_ids(self, client: TestClient) -> None:
        """受理文档 id 列表并立即返回。

        **必须立即返回** —— per_doc 的保存操作在等这个响应，
        agent 侧的重建工作放到后台线程做。
        """
        response = client.post(
            "/agent/index/changed",
            json={"document_ids": [10, 20]},
            headers={"X-Agent-Token": TEST_SERVICE_TOKEN},
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["accepted"] == 2
        assert payload["message"] == "已受理"

    def test_rejects_oversized_list(self, client: TestClient) -> None:
        """超长列表被拒（防 payload 打爆）。"""
        response = client.post(
            "/agent/index/changed",
            json={"document_ids": list(range(20_000))},
            headers={"X-Agent-Token": TEST_SERVICE_TOKEN},
        )

        assert response.status_code == 422

    def test_rejects_wrong_payload_shape(self, client: TestClient) -> None:
        """参数类型错误被拒。"""
        response = client.post(
            "/agent/index/changed",
            json={"document_ids": "not-a-list"},
            headers={"X-Agent-Token": TEST_SERVICE_TOKEN},
        )

        assert response.status_code == 422


class TestIndexStats:
    """索引统计。"""

    def test_rejects_missing_token(self, client: TestClient) -> None:
        """缺密钥拒绝。"""
        response = client.get("/agent/index/stats")

        assert response.status_code == 401

    def test_returns_stats(self, client: TestClient) -> None:
        """返回统计结构。"""
        response = client.get(
            "/agent/index/stats",
            headers={"X-Agent-Token": TEST_SERVICE_TOKEN},
        )

        assert response.status_code == 200
        payload = response.json()
        assert "vector_count" in payload
        assert "stale_documents" in payload
