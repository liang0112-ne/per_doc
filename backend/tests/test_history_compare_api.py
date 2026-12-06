"""历史版本「两版本互比」与「排序 / 过滤」测试。

覆盖本轮新增的两项能力：
- ``GET /spaces/{key}/documents/{id}/compare?base_history_id=&target_history_id=``
- ``GET /spaces/{key}/documents/{id}/history?order_by=&order=&modify_at=``
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.deps import get_db
from app.core.security import hash_password
from app.models.member import Member
from tests.conftest import grant_admin


@pytest.fixture()
def api_client(session: Session) -> Generator[TestClient, None, None]:
    """把 ``get_db`` 覆盖到测试 Session 上。"""
    from app.main import app

    app.dependency_overrides[get_db] = lambda: session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture()
def member(session: Session) -> Member:
    """一个已启用的测试用户（同时授予管理员资格，写操作需要）。"""
    user = Member(
        account="huser",
        real_name="历史用户",
        password=hash_password("huser123"),
        status=0,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    grant_admin(session, "huser")
    return user


@pytest.fixture()
def login(api_client: TestClient, member: Member) -> TestClient:
    """已登录的客户端。"""
    api_client.post("/api/auth/login", json={"account": "huser", "password": "huser123"})
    return api_client


def _csrf(client: TestClient) -> str:
    """取 CSRF Token。"""
    return client.get("/api/auth/csrf").json()["csrf_token"]


def _create_space(client: TestClient) -> None:
    """建文档库。"""
    response = client.post(
        "/api/spaces",
        json={"space_name": "历史库", "identify": "hist-space"},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert response.status_code == 201, response.text


def _create_doc(client: TestClient, markdown: str = "# 第一版\n\n原始内容") -> dict[str, object]:
    """建文档。"""
    response = client.post(
        "/api/spaces/hist-space/documents",
        json={"document_name": "对比文档", "parent_id": 0, "markdown": markdown},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _update_doc(
    client: TestClient, document_id: int, version: int, markdown: str
) -> dict[str, object]:
    """更新文档。"""
    response = client.put(
        f"/api/spaces/hist-space/documents/{document_id}",
        json={"markdown": markdown, "version": version},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert response.status_code == 200, response.text
    return response.json()


class TestCompareTwoHistories:
    """两个历史版本互比。"""

    def test_compare_two_histories(self, login: TestClient) -> None:
        _create_space(login)
        doc = _create_doc(login, "# 第一版\n\n原始内容")
        _update_doc(login, doc["document_id"], doc["version"], "# 第二版\n\n修改内容")
        _update_doc(login, doc["document_id"], 2, "# 第三版\n\n再次修改")

        histories = login.get(
            f"/api/spaces/hist-space/documents/{doc['document_id']}/history"
        ).json()["items"]
        assert len(histories) >= 2

        # 列表按 history_id 倒序，取最早的一条与最新的一条对比
        oldest = histories[-1]
        newest = histories[0]
        response = login.get(
            f"/api/spaces/hist-space/documents/{doc['document_id']}/compare"
            f"?base_history_id={oldest['history_id']}&target_history_id={newest['history_id']}"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["base_history_id"] == oldest["history_id"]
        assert data["target_history_id"] == newest["history_id"]
        assert data["identical"] is False
        assert data["removed"] >= 1
        assert data["added"] >= 1

    def test_compare_identical_versions(self, login: TestClient) -> None:
        """对比同一版本与自己，结果应完全一致。"""
        _create_space(login)
        doc = _create_doc(login)
        histories = login.get(
            f"/api/spaces/hist-space/documents/{doc['document_id']}/history"
        ).json()["items"]
        one = histories[0]["history_id"]
        response = login.get(
            f"/api/spaces/hist-space/documents/{doc['document_id']}/compare"
            f"?base_history_id={one}&target_history_id={one}"
        )
        assert response.status_code == 200
        assert response.json()["identical"] is True

    def test_compare_missing_history_returns_404(self, login: TestClient) -> None:
        _create_space(login)
        doc = _create_doc(login)
        response = login.get(
            f"/api/spaces/hist-space/documents/{doc['document_id']}/compare"
            "?base_history_id=1&target_history_id=999999"
        )
        assert response.status_code == 404

    def test_compare_requires_params(self, login: TestClient) -> None:
        _create_space(login)
        doc = _create_doc(login)
        response = login.get(f"/api/spaces/hist-space/documents/{doc['document_id']}/compare")
        assert response.status_code == 422


class TestHistorySorting:
    """历史列表排序与过滤。"""

    def test_order_by_history_id_desc_is_default(self, login: TestClient) -> None:
        _create_space(login)
        doc = _create_doc(login)
        _update_doc(login, doc["document_id"], doc["version"], "# 第二版")
        items = login.get(
            f"/api/spaces/hist-space/documents/{doc['document_id']}/history"
        ).json()["items"]
        ids = [item["history_id"] for item in items]
        assert ids == sorted(ids, reverse=True)

    def test_order_by_history_id_asc(self, login: TestClient) -> None:
        _create_space(login)
        doc = _create_doc(login)
        _update_doc(login, doc["document_id"], doc["version"], "# 第二版")
        items = login.get(
            f"/api/spaces/hist-space/documents/{doc['document_id']}/history"
            "?order_by=history_id&order=asc"
        ).json()["items"]
        ids = [item["history_id"] for item in items]
        assert ids == sorted(ids)

    def test_order_by_version(self, login: TestClient) -> None:
        _create_space(login)
        doc = _create_doc(login)
        _update_doc(login, doc["document_id"], doc["version"], "# 第二版")
        items = login.get(
            f"/api/spaces/hist-space/documents/{doc['document_id']}/history"
            "?order_by=version&order=asc"
        ).json()["items"]
        versions = [item["version"] for item in items]
        assert versions == sorted(versions)

    def test_unknown_order_by_falls_back(self, login: TestClient) -> None:
        """未知排序字段回退为 history_id，不报错。"""
        _create_space(login)
        doc = _create_doc(login)
        response = login.get(
            f"/api/spaces/hist-space/documents/{doc['document_id']}/history?order_by=bogus"
        )
        assert response.status_code == 200

    def test_filter_by_modify_at(self, login: TestClient, member: Member) -> None:
        _create_space(login)
        doc = _create_doc(login)
        response = login.get(
            f"/api/spaces/hist-space/documents/{doc['document_id']}/history"
            f"?modify_at={member.member_id}"
        )
        assert response.status_code == 200
        body = response.json()
        assert body["total"] >= 1
        assert all(item["modify_at"] == member.member_id for item in body["items"])
