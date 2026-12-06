"""文档库编辑与文档改名的接口测试。

覆盖两组新增能力：

1. **文档库编辑**：管理员可改任意文档库（不再要求「创建者本人」），
   与删除口径对齐；普通用户仍被 ``require_writer`` 拦下。
2. **文档改名**：``PATCH .../rename`` 不校验乐观锁版本号，
   但版本号仍自增（客户端缓存的 version 需要失效）。
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.deps import get_db
from app.core.security import hash_password
from app.models.document import Document
from app.models.member import Member
from app.models.space import Space
from tests.conftest import grant_admin


@pytest.fixture()
def api_client(session: Session) -> Generator[TestClient, None, None]:
    """把 ``get_db`` 覆盖到测试 Session 上。"""
    from app.main import app

    app.dependency_overrides[get_db] = lambda: session
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def _make_member(session: Session, account: str, *, is_admin: bool) -> Member:
    """建一个测试用户。"""
    user = Member(
        account=account,
        real_name=account,
        password=hash_password("pass123456"),
        status=0,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    if is_admin:
        grant_admin(session, account)
    return user


def _login(api_client: TestClient, account: str) -> str:
    """登录并返回 CSRF Token。"""
    response = api_client.post(
        "/api/auth/login", json={"account": account, "password": "pass123456"}
    )
    assert response.status_code == 200, response.text
    return api_client.get("/api/auth/csrf").json()["csrf_token"]


def _make_space(session: Session, owner_id: int, identify: str = "shared-space") -> Space:
    """建一个文档库。"""
    space = Space(
        space_name="共享库",
        identify=identify,
        description="原始描述",
        group_name="默认分组",
        member_id=owner_id,
        is_private=0,
    )
    session.add(space)
    session.commit()
    session.refresh(space)
    return space


def _make_document(session: Session, space: Space, member_id: int) -> Document:
    """建一篇普通文档（identify 不是 root，因此可改名）。"""
    doc = Document(
        document_name="旧名字",
        identify="old-doc",
        space_id=space.space_id,
        parent_id=0,
        order_sort=0,
        markdown="正文",
        content="<p>正文</p>",
        version=1,
        is_open=0,
        member_id=member_id,
        modify_at=member_id,
    )
    session.add(doc)
    session.commit()
    session.refresh(doc)
    return doc


class TestUpdateSpacePermission:
    """文档库更新的权限口径。"""

    def test_admin_can_update_space_created_by_others(
        self, api_client: TestClient, session: Session
    ) -> None:
        """管理员可改别人建的库。

        早期实现要求「必须是创建者」，导致管理员能删掉别人的库却改不了它的名字，
        与「管理员读写全部内容」的两级身份模型矛盾。
        """
        owner = _make_member(session, "owner", is_admin=False)
        _make_member(session, "boss", is_admin=True)
        space = _make_space(session, owner.member_id)

        token = _login(api_client, "boss")
        response = api_client.put(
            f"/api/spaces/{space.identify}",
            json={"space_name": "管理员改过的名字"},
            headers={"X-CSRF-Token": token},
        )
        assert response.status_code == 200, response.text
        assert response.json()["space_name"] == "管理员改过的名字"

    def test_normal_user_cannot_update_space(
        self, api_client: TestClient, session: Session
    ) -> None:
        """普通用户只读，改库被拒（403）。"""
        owner = _make_member(session, "owner2", is_admin=False)
        _make_member(session, "plain", is_admin=False)
        space = _make_space(session, owner.member_id, identify="plain-space")

        token = _login(api_client, "plain")
        response = api_client.put(
            f"/api/spaces/{space.identify}",
            json={"space_name": "普通用户改的名字"},
            headers={"X-CSRF-Token": token},
        )
        assert response.status_code == 403

    def test_update_requires_login(self, api_client: TestClient) -> None:
        """未登录改库被拒（401）。"""
        response = api_client.put(
            "/api/spaces/any-space",
            json={"space_name": "新名称"},
        )
        assert response.status_code == 401


class TestRenameDocument:
    """文档改名（PATCH .../rename）。"""

    def test_rename_success(self, api_client: TestClient, session: Session) -> None:
        admin = _make_member(session, "boss2", is_admin=True)
        space = _make_space(session, admin.member_id, identify="rename-space")
        doc = _make_document(session, space, admin.member_id)

        token = _login(api_client, "boss2")
        response = api_client.patch(
            f"/api/spaces/{space.identify}/documents/{doc.document_id}/rename",
            json={"document_name": "新名字"},
            headers={"X-CSRF-Token": token},
        )
        assert response.status_code == 200, response.text
        assert response.json()["document_name"] == "新名字"

    def test_rename_increments_version(self, api_client: TestClient, session: Session) -> None:
        """改名后版本号自增。

        客户端缓存的 version 必须失效，否则该文档后续的正文保存
        会带着过期 version 撞 409。
        """
        admin = _make_member(session, "boss3", is_admin=True)
        space = _make_space(session, admin.member_id, identify="rename-space-2")
        doc = _make_document(session, space, admin.member_id)
        # 先记下改名前的版本号：请求会就地改写同一个 ORM 对象，
        # 事后再读 doc.version 拿到的是改后的值
        version_before = doc.version

        token = _login(api_client, "boss3")
        response = api_client.patch(
            f"/api/spaces/{space.identify}/documents/{doc.document_id}/rename",
            json={"document_name": "新名字"},
            headers={"X-CSRF-Token": token},
        )
        assert response.status_code == 200
        assert response.json()["version"] == version_before + 1

    def test_rename_does_not_require_version(
        self, api_client: TestClient, session: Session
    ) -> None:
        """改名不需要提交 version。

        改名入口在文档树上，树上的 version 可能已过期（例如该文档正在别处编辑），
        强制校验 version 会让用户「只想改个名字」却被 409 拒绝。
        """
        admin = _make_member(session, "boss4", is_admin=True)
        space = _make_space(session, admin.member_id, identify="rename-space-3")
        doc = _make_document(session, space, admin.member_id)

        # 人为把服务端版本推高，模拟「客户端手上的 version 已过期」
        doc.version = 99
        session.commit()

        token = _login(api_client, "boss4")
        response = api_client.patch(
            f"/api/spaces/{space.identify}/documents/{doc.document_id}/rename",
            json={"document_name": "新名字"},
            headers={"X-CSRF-Token": token},
        )
        assert response.status_code == 200, response.text
        assert response.json()["document_name"] == "新名字"

    def test_rename_rejects_empty_name(self, api_client: TestClient, session: Session) -> None:
        """空名称（含纯空白）被拒（422）。"""
        admin = _make_member(session, "boss5", is_admin=True)
        space = _make_space(session, admin.member_id, identify="rename-space-4")
        doc = _make_document(session, space, admin.member_id)

        token = _login(api_client, "boss5")
        response = api_client.patch(
            f"/api/spaces/{space.identify}/documents/{doc.document_id}/rename",
            json={"document_name": "   "},
            headers={"X-CSRF-Token": token},
        )
        assert response.status_code == 422

    def test_rename_rejects_root_node(self, api_client: TestClient, session: Session) -> None:
        """根节点不可改名。

        根节点是文档库的挂载点，前端按 identify 识别并隐藏它，
        改名后它会被当成普通文档展示出来。
        """
        admin = _make_member(session, "boss6", is_admin=True)
        space = _make_space(session, admin.member_id, identify="rename-space-5")
        root = Document(
            document_name="root",
            identify="root",
            space_id=space.space_id,
            parent_id=0,
            order_sort=0,
            markdown="",
            content="",
            version=1,
            is_open=1,
            member_id=admin.member_id,
            modify_at=admin.member_id,
        )
        session.add(root)
        session.commit()
        session.refresh(root)

        token = _login(api_client, "boss6")
        response = api_client.patch(
            f"/api/spaces/{space.identify}/documents/{root.document_id}/rename",
            json={"document_name": "改掉根节点"},
            headers={"X-CSRF-Token": token},
        )
        assert response.status_code == 400

    def test_rename_requires_login(self, api_client: TestClient, session: Session) -> None:
        """未登录改名被拒（401）。"""
        admin = _make_member(session, "boss7", is_admin=True)
        space = _make_space(session, admin.member_id, identify="rename-space-6")
        doc = _make_document(session, space, admin.member_id)

        response = api_client.patch(
            f"/api/spaces/{space.identify}/documents/{doc.document_id}/rename",
            json={"document_name": "新名字"},
        )
        assert response.status_code == 401

    def test_rename_requires_admin(self, api_client: TestClient, session: Session) -> None:
        """普通用户改名被拒（403）。"""
        user = _make_member(session, "reader", is_admin=False)
        space = _make_space(session, user.member_id, identify="rename-space-7")
        doc = _make_document(session, space, user.member_id)

        token = _login(api_client, "reader")
        response = api_client.patch(
            f"/api/spaces/{space.identify}/documents/{doc.document_id}/rename",
            json={"document_name": "新名字"},
            headers={"X-CSRF-Token": token},
        )
        assert response.status_code == 403

    def test_rename_not_found(self, api_client: TestClient, session: Session) -> None:
        """文档不存在时返回 404。"""
        admin = _make_member(session, "boss8", is_admin=True)
        space = _make_space(session, admin.member_id, identify="rename-space-8")

        token = _login(api_client, "boss8")
        response = api_client.patch(
            f"/api/spaces/{space.identify}/documents/999999/rename",
            json={"document_name": "新名字"},
            headers={"X-CSRF-Token": token},
        )
        assert response.status_code == 404
