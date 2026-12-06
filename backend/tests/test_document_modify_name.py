"""文档「最后编辑人」字段测试（F10/F13 遗留补齐）。

``DocumentOut.modify_name`` 由 ORM 的 ``modifier`` 关系派生，
本文件验证其在各种情况下的取值：昵称 / 账号回退 / 用户已删除 / 未修改过。
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.document import Document
from app.models.member import Member
from app.models.space import Space
from tests.conftest import grant_admin


@pytest.fixture()
def api_client(session: Session) -> Generator[TestClient, None, None]:
    """把 ``get_db`` 覆盖到测试 Session 上。"""
    from app.core.deps import get_db
    from app.main import app

    app.dependency_overrides[get_db] = lambda: session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture()
def space(session: Session) -> Space:
    """一个公开文档库。"""
    item = Space(
        space_name="测试库",
        identify="test-space",
        description="",
        member_id=0,
        is_private=0,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


def _make_member(session: Session, account: str, real_name: str) -> Member:
    """建一个测试用户。

    同时授予管理员资格 —— 本文件要写文档，而写操作要求管理员。
    """
    user = Member(
        account=account,
        real_name=real_name,
        password=hash_password("pass123456"),
        status=0,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    grant_admin(session, account)
    return user


def _make_document(
    session: Session, space: Space, member_id: int, modify_at: int
) -> Document:
    """建一个文档。"""
    doc = Document(
        document_name="测试文档",
        identify="test-doc",
        space_id=space.space_id,
        parent_id=0,
        order_sort=0,
        markdown="正文",
        content="<p>正文</p>",
        version=1,
        is_open=0,
        member_id=member_id,
        modify_at=modify_at,
    )
    session.add(doc)
    session.commit()
    session.refresh(doc)
    return doc


def _login(api_client: TestClient, account: str) -> None:
    """登录指定账号（默认配置下读取文档需要登录态）。"""
    response = api_client.post(
        "/api/auth/login", json={"account": account, "password": "pass123456"}
    )
    assert response.status_code == 200, response.text


class TestModifyName:
    """最后编辑人。"""

    def test_modify_name_uses_real_name(
        self, api_client: TestClient, session: Session, space: Space
    ) -> None:
        user = _make_member(session, "editor", "编辑者昵称")
        doc = _make_document(session, space, user.member_id, user.member_id)
        _login(api_client, "editor")
        response = api_client.get(f"/api/spaces/{space.identify}/documents/{doc.document_id}")
        assert response.status_code == 200
        assert response.json()["modify_name"] == "编辑者昵称"

    def test_modify_name_falls_back_to_account(
        self, api_client: TestClient, session: Session, space: Space
    ) -> None:
        """昵称为空时退回账号。"""
        user = _make_member(session, "editor2", "")
        doc = _make_document(session, space, user.member_id, user.member_id)
        _login(api_client, "editor2")
        response = api_client.get(f"/api/spaces/{space.identify}/documents/{doc.document_id}")
        assert response.status_code == 200
        assert response.json()["modify_name"] == "editor2"

    def test_modify_name_is_none_when_user_missing(
        self, api_client: TestClient, session: Session, space: Space
    ) -> None:
        """修改人对应的用户已删除时返回 None，而非「未知用户」。"""
        _make_member(session, "editor3", "查看者")
        doc = _make_document(session, space, 999, 999)
        _login(api_client, "editor3")
        response = api_client.get(f"/api/spaces/{space.identify}/documents/{doc.document_id}")
        assert response.status_code == 200
        assert response.json()["modify_name"] is None

    def test_modify_name_updates_after_edit(
        self, api_client: TestClient, session: Session, space: Space
    ) -> None:
        """保存文档后 modify_name 应指向新的修改人。"""
        first = _make_member(session, "first", "甲")
        _make_member(session, "second", "乙")
        doc = _make_document(session, space, first.member_id, first.member_id)

        login = api_client.post(
            "/api/auth/login", json={"account": "second", "password": "pass123456"}
        )
        csrf = login.json()["csrf_token"]
        response = api_client.put(
            f"/api/spaces/{space.identify}/documents/{doc.document_id}",
            json={"markdown": "新正文", "version": 1},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 200
        assert response.json()["modify_name"] == "乙"
