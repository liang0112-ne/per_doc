"""文档模块单元测试（B7 service 层）。

覆盖：
- 新建文档（标识推导与冲突、父节点校验、排序值分配）
- 更新文档（乐观锁版本比对、字段更新、版本自增）
- 删除文档（递归清理子节点、排序空洞消除、根节点保护）
- 移动文档（复用 tree_service 的排序维护）
- 展开状态设置
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.security import hash_password
from app.models.document import Document
from app.models.member import Member
from app.models.space import Space
from app.schemas.document import DocumentCreate, DocumentMove, DocumentUpdate
from app.services import document_service


@pytest.fixture()
def operator(session: Session) -> Member:
    """操作者。"""
    member = Member(
        account="operator",
        real_name="操作者",
        password=hash_password("operator123"),
        status=0,
    )
    session.add(member)
    session.commit()
    session.refresh(member)
    return member


@pytest.fixture()
def space(session: Session, operator: Member) -> Space:
    """一个已建好根节点的文档库。"""
    item = Space(
        space_name="接口文档",
        identify="api-docs",
        group_name="默认分组",
        description="",
        member_id=operator.member_id,
    )
    session.add(item)
    session.flush()
    root = Document(
        document_name="root",
        identify="root",
        space_id=item.space_id,
        parent_id=0,
        order_sort=0,
        markdown="",
        content="",
        member_id=operator.member_id,
        is_open=1,
    )
    session.add(root)
    session.commit()
    session.refresh(item)
    return item


@pytest.fixture()
def root(space: Space, session: Session) -> Document:
    """文档库的根节点。"""
    node = session.scalar(
        select(Document).where(Document.space_id == space.space_id, Document.identify == "root")
    )
    assert node is not None
    return node


def make_document(
    session: Session,
    space: Space,
    operator: Member,
    name: str,
    parent_id: int | None = None,
    markdown: str = "",
    identify: str | None = None,
    order_sort: int = 1,
) -> Document:
    """直接插入一个测试文档节点。

    ``parent_id`` 省略时挂到库根节点下，与真实使用一致。
    """
    if parent_id is None:
        parent_id = _root_id(session, space.space_id)
    document = Document(
        document_name=name,
        identify=identify or f"doc-{abs(hash(name)) % 100000}",
        space_id=space.space_id,
        parent_id=parent_id,
        order_sort=order_sort,
        markdown=markdown,
        content="",
        member_id=operator.member_id,
    )
    session.add(document)
    session.commit()
    session.refresh(document)
    return document


def _root_id(session: Session, space_id: int) -> int:
    """取库根节点 id。"""
    root_id = session.scalar(
        select(Document.document_id).where(
            Document.space_id == space_id,
            Document.identify == "root",
        )
    )
    assert root_id is not None
    return int(root_id)


class TestCreateDocument:
    """新建文档。"""

    def test_create_basic(self, session: Session, space: Space, operator: Member) -> None:
        payload = DocumentCreate(document_name="用户登录", markdown="# 登录")
        document = document_service.create_document(session, space, payload, operator)

        assert document.document_id > 0
        assert document.document_name == "用户登录"
        assert document.markdown == "# 登录"
        assert document.version == 1
        # 顶层文档挂在库根节点之下
        assert document.parent_id == _root_id(session, space.space_id)
        # B8 渲染模块落地后，创建时即渲染出 HTML
        assert document.content == '<h1 id="登录">登录</h1>\n'

    def test_create_with_parent(self, session: Session, space: Space, operator: Member) -> None:
        root = session.scalar(select(Document).where(Document.space_id == space.space_id))
        assert root is not None
        payload = DocumentCreate(document_name="子文档", parent_id=root.document_id)
        document = document_service.create_document(session, space, payload, operator)
        assert document.parent_id == root.document_id

    def test_order_sort_is_max_plus_one(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        first = document_service.create_document(
            session, space, DocumentCreate(document_name="A"), operator
        )
        second = document_service.create_document(
            session, space, DocumentCreate(document_name="B"), operator
        )
        assert second.order_sort > first.order_sort

    def test_identify_generated_from_name(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        payload = DocumentCreate(document_name="User Login")
        document = document_service.create_document(session, space, payload, operator)
        assert document.identify == "user-login"

    def test_identify_conflict(self, session: Session, space: Space, operator: Member) -> None:
        make_document(session, space, operator, "已存在", identify="doc-exists")
        payload = DocumentCreate(document_name="新文档", identify="doc-exists")
        with pytest.raises(ConflictError):
            document_service.create_document(session, space, payload, operator)

    def test_parent_not_found(self, session: Session, space: Space, operator: Member) -> None:
        payload = DocumentCreate(document_name="孤儿", parent_id=99999)
        with pytest.raises(NotFoundError):
            document_service.create_document(session, space, payload, operator)

    def test_parent_from_other_space(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        other_space = Space(
            space_name="别的库",
            identify="other-space",
            member_id=operator.member_id,
        )
        session.add(other_space)
        session.flush()
        foreign = Document(
            document_name="外部节点",
            identify="foreign",
            space_id=other_space.space_id,
            parent_id=0,
            order_sort=1,
            markdown="",
            content="",
            member_id=operator.member_id,
        )
        session.add(foreign)
        session.commit()
        session.refresh(foreign)

        payload = DocumentCreate(document_name="非法挂载", parent_id=foreign.document_id)
        with pytest.raises(NotFoundError):
            document_service.create_document(session, space, payload, operator)


class TestUpdateDocument:
    """更新文档与乐观锁。"""

    def test_update_markdown_increments_version(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        document = make_document(session, space, operator, "文档", markdown="旧内容")
        before = document.version
        payload = DocumentUpdate(markdown="新内容", version=before)
        updated = document_service.update_document(
            session, space, document.document_id, payload, operator
        )

        assert updated.markdown == "新内容"
        assert updated.version == before + 1
        # Markdown 变更后同步重渲染，旧的 HTML 即失效
        assert updated.content == "<p>新内容</p>\n"

    def test_update_name_only(self, session: Session, space: Space, operator: Member) -> None:
        document = make_document(session, space, operator, "旧名")
        before = document.version
        payload = DocumentUpdate(document_name="新名", version=before)
        updated = document_service.update_document(
            session, space, document.document_id, payload, operator
        )
        assert updated.document_name == "新名"
        assert updated.version == before + 1

    def test_version_conflict(self, session: Session, space: Space, operator: Member) -> None:
        document = make_document(session, space, operator, "文档", markdown="原始")
        payload = DocumentUpdate(markdown="并发写入", version=document.version + 5)
        with pytest.raises(ConflictError):
            document_service.update_document(
                session, space, document.document_id, payload, operator
            )

    def test_update_is_open(self, session: Session, space: Space, operator: Member) -> None:
        document = make_document(session, space, operator, "文档")
        payload = DocumentUpdate(is_open=1, version=document.version)
        updated = document_service.update_document(
            session, space, document.document_id, payload, operator
        )
        assert updated.is_open == 1

    def test_update_not_found(self, session: Session, space: Space, operator: Member) -> None:
        payload = DocumentUpdate(markdown="x", version=1)
        with pytest.raises(NotFoundError):
            document_service.update_document(session, space, 99999, payload, operator)

    def test_update_same_markdown_keeps_rendered_content(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        """内容没变时不重渲染（编辑性能）。

        保存路径上的重渲染是重活（markdown-it 解析 + pygments 高亮）。
        正文没变却重渲染纯属浪费，还会拉长保存响应时间，
        进而拉长「保存请求在途」的窗口 —— 那正是用户输入被回滚的诱因。
        """
        document = make_document(session, space, operator, "文档", markdown="原内容")
        rendered_before = document.content
        version_before = document.version

        payload = DocumentUpdate(markdown="原内容", version=version_before)
        updated = document_service.update_document(
            session, space, document.document_id, payload, operator
        )

        assert updated.markdown == "原内容"
        # 渲染结果保持不变（没有被重新渲染过的痕迹）
        assert updated.content == rendered_before
        # 版本号仍然递增 —— 乐观锁语义不变
        assert updated.version == version_before + 1

    def test_update_different_markdown_rerenders(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        """内容变了必须重渲染，否则读到的 HTML 是过期的。"""
        document = make_document(session, space, operator, "文档", markdown="原内容")
        payload = DocumentUpdate(markdown="换了内容", version=document.version)
        updated = document_service.update_document(
            session, space, document.document_id, payload, operator
        )
        assert updated.content == "<p>换了内容</p>\n"

    def test_rename_root_rejected(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        """根节点不可改名（§5.4 A-4）。

        根节点是文档库的挂载点，前端按 ``identify == "root"`` 识别并隐藏它；
        一旦改名，该节点会被当成普通文档展示出来。
        """
        root = session.scalar(
            select(Document).where(
                Document.space_id == space.space_id,
                Document.identify == "root",
            )
        )
        assert root is not None
        payload = DocumentUpdate(document_name="我改名了", version=root.version)
        with pytest.raises(ValidationError):
            document_service.update_document(
                session, space, root.document_id, payload, operator
            )
        session.refresh(root)
        assert root.document_name == "root"

    def test_update_root_content_allowed(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        """根节点改内容是允许的 —— 只拦改名，不拦正文。"""
        root = session.scalar(
            select(Document).where(
                Document.space_id == space.space_id,
                Document.identify == "root",
            )
        )
        assert root is not None
        payload = DocumentUpdate(markdown="根节点正文", version=root.version)
        updated = document_service.update_document(
            session, space, root.document_id, payload, operator
        )
        assert updated.markdown == "根节点正文"

    def test_document_from_other_space_rejected(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        other_space = Space(
            space_name="别的库",
            identify="other-space",
            member_id=operator.member_id,
        )
        session.add(other_space)
        session.flush()
        foreign = Document(
            document_name="外部",
            identify="foreign",
            space_id=other_space.space_id,
            parent_id=0,
            order_sort=1,
            markdown="",
            content="",
            member_id=operator.member_id,
        )
        session.add(foreign)
        session.commit()
        session.refresh(foreign)

        payload = DocumentUpdate(markdown="x", version=1)
        with pytest.raises(NotFoundError):
            document_service.update_document(session, space, foreign.document_id, payload, operator)


class TestDeleteDocument:
    """删除文档。"""

    def test_delete_removes_descendants(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        parent = make_document(session, space, operator, "父")
        child = make_document(session, space, operator, "子", parent_id=parent.document_id)
        grandchild = make_document(session, space, operator, "孙", parent_id=child.document_id)

        removed = document_service.delete_document(session, space, parent.document_id, operator)
        assert removed == 3

        remaining = session.scalars(
            select(Document).where(
                Document.document_id.in_(
                    [parent.document_id, child.document_id, grandchild.document_id]
                )
            )
        ).all()
        assert remaining == []

    def test_delete_reorders_old_siblings(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        first = make_document(session, space, operator, "一", order_sort=1)
        second = make_document(session, space, operator, "二", order_sort=2)
        third = make_document(session, space, operator, "三", order_sort=3)

        document_service.delete_document(session, space, second.document_id, operator)

        session.refresh(first)
        session.refresh(third)
        assert first.order_sort == 1
        assert third.order_sort == 2

    def test_delete_root_rejected(self, session: Session, space: Space, operator: Member) -> None:
        root = session.scalar(select(Document).where(Document.space_id == space.space_id))
        assert root is not None
        with pytest.raises(ValidationError):
            document_service.delete_document(session, space, root.document_id, operator)

    def test_delete_not_found(self, session: Session, space: Space, operator: Member) -> None:
        with pytest.raises(NotFoundError):
            document_service.delete_document(session, space, 99999, operator)


class TestMoveDocument:
    """移动文档。"""

    def test_move_to_new_parent(self, session: Session, space: Space, operator: Member) -> None:
        target = make_document(session, space, operator, "目标目录")
        moving = make_document(session, space, operator, "待移动")
        payload = DocumentMove(parent_id=target.document_id)
        moved = document_service.move_document(
            session, space, moving.document_id, payload, operator
        )
        assert moved.parent_id == target.document_id

    def test_move_to_top_level(self, session: Session, space: Space, operator: Member) -> None:
        parent = make_document(session, space, operator, "父")
        child = make_document(session, space, operator, "子", parent_id=parent.document_id)
        payload = DocumentMove(parent_id=0)
        moved = document_service.move_document(session, space, child.document_id, payload, operator)
        # 顶层即「库根节点之下」
        assert moved.parent_id == _root_id(session, space.space_id)

    def test_move_into_self_rejected(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        parent = make_document(session, space, operator, "父")
        make_document(session, space, operator, "子", parent_id=parent.document_id)
        payload = DocumentMove(parent_id=parent.document_id)
        with pytest.raises(ValidationError):
            document_service.move_document(session, space, parent.document_id, payload, operator)

    def test_move_order_out_of_range(
        self, session: Session, space: Space, operator: Member
    ) -> None:
        moving = make_document(session, space, operator, "待移动")
        payload = DocumentMove(parent_id=0, order=99)
        with pytest.raises(ValidationError):
            document_service.move_document(session, space, moving.document_id, payload, operator)


class TestOpenState:
    """展开状态。"""

    def test_set_open(self, session: Session, space: Space, operator: Member) -> None:
        document = make_document(session, space, operator, "文档")
        updated = document_service.set_open_state(session, space, document.document_id, 1, operator)
        assert updated.is_open == 1

    def test_set_open_not_found(self, session: Session, space: Space, operator: Member) -> None:
        with pytest.raises(NotFoundError):
            document_service.set_open_state(session, space, 99999, 1, operator)


class TestListDocuments:
    """文档列表。"""

    def test_list_all(self, session: Session, space: Space, operator: Member) -> None:
        make_document(session, space, operator, "一")
        make_document(session, space, operator, "二")
        documents = document_service.list_documents(session, space.space_id)
        assert len(documents) == 3  # 根节点 + 两篇文档

    def test_list_by_parent(self, session: Session, space: Space, operator: Member) -> None:
        parent = make_document(session, space, operator, "父")
        make_document(session, space, operator, "子", parent_id=parent.document_id)
        documents = document_service.list_documents(session, space.space_id, parent.document_id)
        assert len(documents) == 1
        assert documents[0].document_name == "子"
