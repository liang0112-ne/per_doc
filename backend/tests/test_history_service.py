"""历史版本模块单元测试（B9 service 层）。

覆盖：
- 快照写入（创建 / 修改 / 恢复三种操作）
- 历史版本列表与详情
- 历史版本删除
- 历史版本恢复（恢复前先留快照）
- 版本对比（行级 diff）
- 历史版本裁剪（``md_spaces.history_count``）
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.core.security import hash_password
from app.models.document import Document
from app.models.history import DocumentHistory
from app.models.member import Member
from app.models.space import Space
from app.services import history_service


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
    """一个文档库。"""
    item = Space(
        space_name="接口文档",
        identify="api-docs",
        group_name="默认分组",
        description="",
        member_id=operator.member_id,
        history_count=0,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


@pytest.fixture()
def document(session: Session, space: Space, operator: Member) -> Document:
    """一篇带 Markdown 的文档。"""
    doc = Document(
        document_name="用户登录",
        identify="user-login",
        space_id=space.space_id,
        parent_id=0,
        order_sort=1,
        markdown="# 用户登录\n\n原始正文",
        content="<h1>用户登录</h1>",
        member_id=operator.member_id,
    )
    session.add(doc)
    session.commit()
    session.refresh(doc)
    return doc


def count_histories(session: Session, document_id: int) -> int:
    """统计某文档的历史版本数。"""
    return len(
        list(
            session.scalars(
                select(DocumentHistory).where(DocumentHistory.document_id == document_id)
            ).all()
        )
    )


class TestWriteSnapshot:
    """写入快照。"""

    def test_write_snapshot(self, session: Session, document: Document, operator: Member) -> None:
        snapshot = history_service.write_snapshot(session, document, operator)
        session.commit()

        assert snapshot.history_id > 0
        assert snapshot.document_id == document.document_id
        assert snapshot.markdown == document.markdown
        assert snapshot.action == history_service.ACTION_MODIFY

    def test_write_snapshot_custom_action(
        self, session: Session, document: Document, operator: Member
    ) -> None:
        snapshot = history_service.write_snapshot(
            session,
            document,
            operator,
            action=history_service.ACTION_CREATE,
            action_name=history_service.ACTION_NAME_CREATE,
        )
        session.commit()
        assert snapshot.action == "create"
        assert snapshot.action_name == "创建文档"

    def test_snapshot_keeps_author_and_operator(
        self, session: Session, document: Document, operator: Member
    ) -> None:
        """member_id 记录文档作者，modify_at 记录本次快照的操作者。"""
        other = Member(
            account="other",
            real_name="另一个人",
            password=hash_password("other123"),
            status=0,
        )
        session.add(other)
        session.commit()

        snapshot = history_service.write_snapshot(session, document, other)
        session.commit()

        assert snapshot.member_id == document.member_id
        assert snapshot.modify_at == other.member_id


class TestListHistories:
    """列出历史版本。"""

    def test_list_empty(self, session: Session, document: Document) -> None:
        histories, total = history_service.list_histories(session, document.document_id)
        assert histories == []
        assert total == 0

    def test_list_newest_first(
        self, session: Session, document: Document, operator: Member
    ) -> None:
        for _ in range(3):
            history_service.write_snapshot(session, document, operator)
            session.commit()

        histories, total = history_service.list_histories(session, document.document_id)
        assert total == 3
        assert [item.history_id for item in histories] == sorted(
            [item.history_id for item in histories], reverse=True
        )

    def test_list_pagination(self, session: Session, document: Document, operator: Member) -> None:
        for _ in range(5):
            history_service.write_snapshot(session, document, operator)
            session.commit()

        histories, total = history_service.list_histories(
            session, document.document_id, page=2, page_size=2
        )
        assert total == 5
        assert len(histories) == 2

    def test_list_isolated_by_document(
        self, session: Session, document: Document, operator: Member
    ) -> None:
        """历史版本按文档隔离，不串号。"""
        history_service.write_snapshot(session, document, operator)
        session.commit()

        histories, total = history_service.list_histories(session, document.document_id + 999)
        assert total == 0
        assert histories == []


class TestGetHistory:
    """读取历史版本。"""

    def test_get(self, session: Session, document: Document, operator: Member) -> None:
        snapshot = history_service.write_snapshot(session, document, operator)
        session.commit()

        found = history_service.get_history(session, document.document_id, snapshot.history_id)
        assert found.history_id == snapshot.history_id

    def test_get_not_found(self, session: Session, document: Document) -> None:
        with pytest.raises(NotFoundError):
            history_service.get_history(session, document.document_id, 99999)

    def test_get_other_document_rejected(
        self, session: Session, document: Document, operator: Member
    ) -> None:
        """快照必须属于该文档，否则按不存在处理。"""
        snapshot = history_service.write_snapshot(session, document, operator)
        session.commit()

        with pytest.raises(NotFoundError):
            history_service.get_history(session, document.document_id + 999, snapshot.history_id)


class TestDeleteHistory:
    """删除历史版本。"""

    def test_delete(self, session: Session, document: Document, operator: Member) -> None:
        snapshot = history_service.write_snapshot(session, document, operator)
        session.commit()

        history_service.delete_history(session, document.document_id, snapshot.history_id)
        assert count_histories(session, document.document_id) == 0

    def test_delete_not_found(self, session: Session, document: Document) -> None:
        with pytest.raises(NotFoundError):
            history_service.delete_history(session, document.document_id, 99999)


class TestRestoreHistory:
    """恢复历史版本。"""

    def test_restore_content(
        self, session: Session, space: Space, document: Document, operator: Member
    ) -> None:
        snapshot = history_service.write_snapshot(session, document, operator)
        session.commit()

        document.markdown = "# 用户登录\n\n改过的正文"
        document.content = "<p>改过的正文</p>"
        session.commit()

        restored = history_service.restore_history(
            session, space, document, snapshot.history_id, operator
        )

        assert restored.markdown == "# 用户登录\n\n原始正文"
        # 恢复时重新渲染，内容与当前渲染规则一致
        assert "<h1" in (restored.content or "")

    def test_restore_increments_version(
        self, session: Session, space: Space, document: Document, operator: Member
    ) -> None:
        """恢复是内容变更，版本号必须递增，否则前端乐观锁失效。"""
        snapshot = history_service.write_snapshot(session, document, operator)
        session.commit()

        before = document.version
        restored = history_service.restore_history(
            session, space, document, snapshot.history_id, operator
        )
        assert restored.version == before + 1

    def test_restore_writes_snapshot_of_current(
        self, session: Session, space: Space, document: Document, operator: Member
    ) -> None:
        """恢复前先给当前内容留快照，保证恢复动作本身可回退。"""
        snapshot = history_service.write_snapshot(session, document, operator)
        session.commit()

        document.markdown = "当前内容"
        session.commit()

        history_service.restore_history(session, space, document, snapshot.history_id, operator)

        histories, _ = history_service.list_histories(session, document.document_id)
        restore_snapshots = [
            item for item in histories if item.action == history_service.ACTION_RESTORE
        ]
        assert len(restore_snapshots) == 1
        assert restore_snapshots[0].markdown == "当前内容"

    def test_restore_not_found(
        self, session: Session, space: Space, document: Document, operator: Member
    ) -> None:
        with pytest.raises(NotFoundError):
            history_service.restore_history(session, space, document, 99999, operator)


class TestCompareHistory:
    """版本对比。"""

    def test_compare_detects_changes(
        self, session: Session, document: Document, operator: Member
    ) -> None:
        snapshot = history_service.write_snapshot(session, document, operator)
        session.commit()

        document.markdown = "# 用户登录\n\n改过的正文\n\n新增一行"
        session.commit()

        _, result = history_service.compare_history(session, document, snapshot.history_id)
        # 旧文本 3 行，新文本 5 行；共同部分为标题与空行，
        # 「原始正文」被替换（删 1 增 1），末尾多出空行与「新增一行」（增 2）
        assert result.added == 3
        assert result.removed == 1
        assert result.is_identical is False

    def test_compare_identical(
        self, session: Session, document: Document, operator: Member
    ) -> None:
        snapshot = history_service.write_snapshot(session, document, operator)
        session.commit()

        _, result = history_service.compare_history(session, document, snapshot.history_id)
        assert result.is_identical is True
        assert result.added == 0
        assert result.removed == 0

    def test_compare_not_found(self, session: Session, document: Document) -> None:
        with pytest.raises(NotFoundError):
            history_service.compare_history(session, document, 99999)


class TestPruneHistories:
    """历史版本裁剪。"""

    def test_prune_disabled_when_unlimited(
        self, session: Session, space: Space, document: Document, operator: Member
    ) -> None:
        """history_count 为 0 表示不限，不做裁剪。"""
        for _ in range(5):
            history_service.write_snapshot(session, document, operator)
            session.commit()

        assert count_histories(session, document.document_id) == 5

    def test_prune_keeps_latest(
        self, session: Session, space: Space, document: Document, operator: Member
    ) -> None:
        space.history_count = 2
        session.commit()

        for _ in range(5):
            history_service.write_snapshot(session, document, operator)
            session.commit()

        assert count_histories(session, document.document_id) == 2

    def test_prune_removes_oldest(
        self, session: Session, space: Space, document: Document, operator: Member
    ) -> None:
        """裁剪掉的应是最旧的记录。"""
        space.history_count = 1
        session.commit()

        history_service.write_snapshot(session, document, operator)
        session.commit()
        oldest = history_service.list_histories(session, document.document_id)[0][0]

        document.markdown = "新内容"
        session.commit()
        history_service.write_snapshot(session, document, operator)
        session.commit()

        remaining, total = history_service.list_histories(session, document.document_id)
        assert total == 1
        assert remaining[0].history_id != oldest.history_id


class TestResolveModifyName:
    """解析快照操作者账号。"""

    def test_resolve(self, session: Session, document: Document, operator: Member) -> None:
        snapshot = history_service.write_snapshot(session, document, operator)
        session.commit()
        assert history_service.resolve_modify_name(session, snapshot) == "operator"

    def test_resolve_when_member_removed(
        self, session: Session, document: Document, operator: Member
    ) -> None:
        """用户被删除后返回 None，不报错。"""
        snapshot = history_service.write_snapshot(session, document, operator)
        session.commit()

        session.delete(operator)
        session.commit()

        assert history_service.resolve_modify_name(session, snapshot) is None

    def test_resolve_without_operator(
        self, session: Session, document: Document, operator: Member
    ) -> None:
        snapshot = history_service.write_snapshot(session, document, operator)
        snapshot.modify_at = 0
        session.commit()
        assert history_service.resolve_modify_name(session, snapshot) is None
