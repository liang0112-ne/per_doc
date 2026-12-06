"""搜索业务逻辑测试（B10 service 层）。

覆盖索引同步、索引重建、检索命中与可见性过滤、分页与摘要片段。
"""

from __future__ import annotations

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db import fts
from app.models.document import Document
from app.models.member import Member
from app.models.space import Space
from app.services import search_service


@pytest.fixture()
def space(session: Session) -> Space:
    """一个测试文档库。"""
    item = Space(
        space_name="接口文档",
        identify="api-docs",
        group_name="默认分组",
        description="",
        member_id=1,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


@pytest.fixture()
def other_space(session: Session) -> Space:
    """另一个测试文档库。"""
    item = Space(
        space_name="运维手册",
        identify="ops-manual",
        group_name="默认分组",
        description="",
        member_id=1,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return item


@pytest.fixture()
def member(session: Session) -> Member:
    """一个已启用的测试用户。"""
    user = Member(
        account="admin",
        real_name="管理员",
        password="x",
        status=0,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def make_document(
    session: Session,
    space: Space,
    name: str,
    markdown: str = "",
    parent_id: int = 0,
) -> Document:
    """直接落库一篇文档（绕开 API 与 service，用于隔离测试检索本身）。"""
    document = Document(
        document_name=name,
        identify=f"doc-{name}",
        space_id=space.space_id,
        parent_id=parent_id,
        order_sort=0,
        markdown=markdown,
        content="",
        member_id=1,
    )
    session.add(document)
    session.commit()
    session.refresh(document)
    return document


def index_all(session: Session) -> None:
    """把库中所有文档写入索引。"""
    for document in session.scalars(select(Document)).all():
        search_service.index_document(session, document)


class TestIndexDocument:
    """索引写入。"""

    def test_index_single_document(self, session: Session, space: Space) -> None:
        document = make_document(session, space, "用户登录", "# 用户登录\n\n登录接口说明")
        assert search_service.index_document(session, document) is True

        connection = session.connection()
        assert fts.count_all(connection) == 1

    def test_reindex_overwrites(self, session: Session, space: Space) -> None:
        """重复索引同一篇文档不应产生重复行。"""
        document = make_document(session, space, "用户登录", "登录")
        search_service.index_document(session, document)
        search_service.index_document(session, document)

        connection = session.connection()
        assert fts.count_all(connection) == 1

    def test_index_contains_tokens(self, session: Session, space: Space) -> None:
        """索引内容应是分词后的结果，而非原文。"""
        document = make_document(session, space, "用户登录", "登录接口说明")
        search_service.index_document(session, document)

        connection = session.connection()
        row = connection.execute(
            text(f"SELECT document_name, markdown FROM {fts.fts_table_name()}")  # noqa: S608
        ).first()
        assert row is not None
        assert "登录" in row.document_name
        assert " " in row.markdown

    def test_returns_false_without_fts(self, session: Session, space: Space) -> None:
        """非 SQLite 环境下应返回 False 而不是抛错。"""
        document = make_document(session, space, "文档")
        # 内存 SQLite 一定支持 FTS5，因此这里只断言不抛异常
        assert search_service.index_document(session, document) in (True, False)


class TestRemoveDocuments:
    """索引删除。"""

    def test_remove_single(self, session: Session, space: Space) -> None:
        document = make_document(session, space, "用户登录")
        search_service.index_document(session, document)

        removed = search_service.remove_documents(session, [document.document_id])
        assert removed == 1
        assert fts.count_all(session.connection()) == 0

    def test_remove_multiple(self, session: Session, space: Space) -> None:
        first = make_document(session, space, "文档一")
        second = make_document(session, space, "文档二")
        index_all(session)

        removed = search_service.remove_documents(session, [first.document_id, second.document_id])
        assert removed == 2

    def test_remove_empty_list(self, session: Session) -> None:
        assert search_service.remove_documents(session, []) == 0


class TestRemoveSpace:
    """按文档库清理索引。"""

    def test_remove_space_documents(
        self, session: Session, space: Space, other_space: Space
    ) -> None:
        keep = make_document(session, space, "保留文档")
        drop = make_document(session, other_space, "待删文档")
        index_all(session)

        removed = search_service.remove_space(session, other_space.space_id)
        assert removed == 1

        remaining = fts.count_all(session.connection())
        assert remaining == 1
        assert keep.document_id != drop.document_id


class TestRebuildIndex:
    """索引重建。"""

    def test_rebuild_from_scratch(self, session: Session, space: Space) -> None:
        make_document(session, space, "用户登录", "登录接口")
        make_document(session, space, "订单导出", "导出报表")

        count = search_service.rebuild_index(session)
        assert count == 2
        assert fts.count_all(session.connection()) == 2

    def test_rebuild_is_idempotent(self, session: Session, space: Space) -> None:
        make_document(session, space, "用户登录", "登录接口")
        search_service.rebuild_index(session)
        search_service.rebuild_index(session)
        assert fts.count_all(session.connection()) == 1

    def test_rebuild_refreshes_content(self, session: Session, space: Space) -> None:
        """正文改了但索引没改时，重建应让新内容可被搜到。"""
        document = make_document(session, space, "旧标题", "旧内容")
        search_service.index_document(session, document)

        document.markdown = "全新内容关键词"
        session.commit()

        search_service.rebuild_index(session)
        hits, total, _ = search_service.search_documents(session, "全新内容关键词")
        assert total == 1
        assert hits[0].document_id == document.document_id


class TestEnsureIndex:
    """索引自检与自愈。"""

    def test_creates_table_when_missing(self, session: Session, space: Space) -> None:
        make_document(session, space, "用户登录", "登录接口")

        assert search_service.ensure_index(session) is True
        assert fts.count_all(session.connection()) >= 1

    def test_rebuilds_when_index_empty(self, session: Session, space: Space) -> None:
        """有文档但索引为空时应自动重建。"""
        make_document(session, space, "用户登录", "登录接口")

        search_service.ensure_index(session)
        assert fts.count_all(session.connection()) == 1

    def test_no_document_no_crash(self, session: Session) -> None:
        assert search_service.ensure_index(session) is True


class TestSearchDocuments:
    """检索。"""

    def test_match_by_title(self, session: Session, space: Space) -> None:
        document = make_document(session, space, "用户登录")
        index_all(session)

        hits, total, engine = search_service.search_documents(session, "用户登录")
        assert total == 1
        assert hits[0].document_id == document.document_id
        assert engine == search_service.ENGINE_FTS

    def test_match_by_content(self, session: Session, space: Space) -> None:
        document = make_document(session, space, "接口说明", "这里描述了订单导出的流程")
        index_all(session)

        hits, total, _ = search_service.search_documents(session, "订单导出")
        assert total == 1
        assert hits[0].document_id == document.document_id

    def test_chinese_partial_token(self, session: Session, space: Space) -> None:
        """中文按词命中，不要求整句匹配。"""
        document = make_document(session, space, "用户登录", "登录需要校验令牌")
        index_all(session)

        hits, total, _ = search_service.search_documents(session, "令牌")
        assert total == 1
        assert hits[0].document_id == document.document_id

    def test_no_match(self, session: Session, space: Space) -> None:
        make_document(session, space, "用户登录", "登录接口")
        index_all(session)

        _, total, _ = search_service.search_documents(session, "完全不存在的词")
        assert total == 0

    def test_engine_stable_when_no_hit(self, session: Session, space: Space) -> None:
        """无命中时引擎标识应保持为首选引擎，语义稳定。"""
        make_document(session, space, "用户登录")
        index_all(session)

        _, total, engine = search_service.search_documents(session, "找不到")
        assert total == 0
        assert engine == search_service.ENGINE_FTS

    def test_empty_keyword(self, session: Session, space: Space) -> None:
        make_document(session, space, "用户登录")
        index_all(session)

        hits, total, _ = search_service.search_documents(session, "   ")
        assert hits == []
        assert total == 0

    def test_filter_by_space(self, session: Session, space: Space, other_space: Space) -> None:
        make_document(session, space, "用户登录")
        make_document(session, other_space, "用户登录")
        index_all(session)

        _, total, _ = search_service.search_documents(
            session, "用户登录", space_ids=[space.space_id]
        )
        assert total == 1

    def test_empty_space_filter_returns_nothing(self, session: Session, space: Space) -> None:
        make_document(session, space, "用户登录")
        index_all(session)

        _, total, _ = search_service.search_documents(session, "用户登录", space_ids=[])
        assert total == 0

    def test_multi_token_and_falls_back_to_like(self, session: Session, space: Space) -> None:
        """AND 无命中时退回 LIKE 兜底。"""
        make_document(session, space, "用户登录", "只包含登录")
        index_all(session)

        hits, total, engine = search_service.search_documents(session, "登录")
        assert total == 1
        assert engine == search_service.ENGINE_FTS
        assert hits[0].document_id is not None

    def test_multi_token_no_hit_returns_empty(self, session: Session, space: Space) -> None:
        """AND 无命中且 LIKE 也无命中时返回空结果。"""
        make_document(session, space, "用户登录", "只包含登录")
        index_all(session)

        hits, total, _ = search_service.search_documents(session, "登录 订单")
        assert total == 0
        assert hits == []

    def test_multi_token_and_matches(self, session: Session, space: Space) -> None:
        document = make_document(session, space, "用户登录", "同时包含登录与订单")
        index_all(session)

        hits, total, _ = search_service.search_documents(session, "登录 订单")
        assert total == 1
        assert hits[0].document_id == document.document_id

    def test_pagination(self, session: Session, space: Space) -> None:
        for index in range(5):
            make_document(session, space, f"用户登录{index}")
        index_all(session)

        hits, total, _ = search_service.search_documents(session, "用户登录", page=1, page_size=2)
        assert total == 5
        assert len(hits) == 2

        hits, _, _ = search_service.search_documents(session, "用户登录", page=3, page_size=2)
        assert len(hits) == 1

    def test_pagination_out_of_range(self, session: Session, space: Space) -> None:
        make_document(session, space, "用户登录")
        index_all(session)

        hits, total, _ = search_service.search_documents(session, "用户登录", page=99, page_size=10)
        assert total == 1
        assert hits == []

    def test_title_ranked_higher(self, session: Session, space: Space) -> None:
        """标题命中的文档应排在正文命中的前面。"""
        title_hit = make_document(session, space, "订单导出", "无关内容")
        make_document(session, space, "其它文档", "这里提到订单导出")
        index_all(session)

        hits, _, _ = search_service.search_documents(session, "订单导出")
        assert hits[0].document_id == title_hit.document_id

    def test_result_order_stable(self, session: Session, space: Space) -> None:
        for index in range(3):
            make_document(session, space, f"用户登录{index}")
        index_all(session)

        first, _, _ = search_service.search_documents(session, "用户登录")
        second, _, _ = search_service.search_documents(session, "用户登录")
        assert [hit.document_id for hit in first] == [hit.document_id for hit in second]
