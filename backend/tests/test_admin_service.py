"""系统配置与后台管理 service 层测试（B13）。

覆盖：配置读写与类型校验、管理员白名单、统计概览、用户管理、
后台删除文档库、日志写入与查询。
"""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.security import hash_password
from app.models.document import Document
from app.models.member import Member
from app.models.option import Option
from app.models.space import Space
from app.services import admin_service, log_service, option_service


@pytest.fixture()
def member(session: Session) -> Member:
    """一个已启用的测试用户。"""
    user = Member(
        account="admin",
        real_name="管理员",
        password=hash_password("admin123"),
        status=0,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@pytest.fixture()
def admin_accounts(session: Session) -> None:
    """把 admin 加入管理员白名单。"""
    session.add(Option(option_key="admin_accounts", option_value="admin"))
    session.commit()


class TestOptionService:
    """系统配置。"""

    def test_default_value_falls_back_to_settings(self, session: Session) -> None:
        """未配置时回落到 settings 提供的默认值。"""
        assert option_service.get_value(session, "site_name") != ""
        assert option_service.get_bool(session, "allow_register") is True

    def test_read_stored_value(self, session: Session) -> None:
        """已配置的值优先于默认值。"""
        session.add(Option(option_key="site_name", option_value="我的站点"))
        session.commit()
        assert option_service.get_value(session, "site_name") == "我的站点"

    def test_get_bool_accepts_multiple_forms(self, session: Session) -> None:
        """布尔值接受 true/1/yes/on 等书写形式。"""
        for raw, expected in [("true", True), ("1", True), ("yes", True), ("false", False)]:
            session.query(Option).delete()
            session.add(Option(option_key="allow_register", option_value=raw))
            session.commit()
            assert option_service.get_bool(session, "allow_register") is expected

    def test_get_int_falls_back_on_invalid(self, session: Session) -> None:
        """非法整数回落默认值，不抛异常。"""
        session.add(Option(option_key="max_upload_size", option_value="abc"))
        session.commit()
        assert option_service.get_int(session, "max_upload_size") > 0

    def test_get_list_splits_csv(self, session: Session) -> None:
        """列表型配置按逗号切分并去空白。"""
        session.add(Option(option_key="upload_extensions", option_value="pdf, png ,jpg"))
        session.commit()
        assert option_service.get_list(session, "upload_extensions") == ["pdf", "png", "jpg"]

    def test_update_options_writes_values(self, session: Session) -> None:
        """更新配置会写入数据库。"""
        option_service.update_options(session, {"site_name": "新站点"})
        assert option_service.get_value(session, "site_name") == "新站点"

    def test_update_options_rejects_unknown_key(self, session: Session) -> None:
        """未知配置键被拒绝，避免污染配置表。"""
        with pytest.raises(ValidationError):
            option_service.update_options(session, {"evil_key": "x"})

    def test_update_options_rejects_invalid_bool(self, session: Session) -> None:
        """布尔型配置只接受 true / false。"""
        with pytest.raises(ValidationError):
            option_service.update_options(session, {"allow_register": "maybe"})

    def test_update_options_rejects_negative_int(self, session: Session) -> None:
        """整型配置不接受负数。"""
        with pytest.raises(ValidationError):
            option_service.update_options(session, {"max_upload_size": "-1"})

    def test_update_options_rejects_invalid_int(self, session: Session) -> None:
        """整型配置不接受非数字。"""
        with pytest.raises(ValidationError):
            option_service.update_options(session, {"max_upload_size": "abc"})

    def test_update_options_normalizes_bool(self, session: Session) -> None:
        """布尔值统一归一化为 true / false。"""
        option_service.update_options(session, {"allow_register": "YES"})
        assert option_service.get_value(session, "allow_register") == "true"

    def test_update_options_creates_missing_row(self, session: Session) -> None:
        """配置项不存在时新建记录。"""
        option_service.update_options(session, {"site_description": "公告"})
        assert option_service.get_value(session, "site_description") == "公告"

    def test_public_options_excludes_internal(self, session: Session) -> None:
        """公开配置不含管理员白名单与上传限制。"""
        values = option_service.public_options(session)
        assert "site_name" in values
        assert "admin_accounts" not in values
        assert "upload_extensions" not in values

    def test_list_option_values_marks_unknown_key_uneditable(self, session: Session) -> None:
        """存量遗留的未知键可见但不可编辑。"""
        session.add(Option(option_key="legacy_key", option_value="x"))
        session.commit()
        items = option_service.list_option_values(session)
        legacy = next(item for item in items if item["option_key"] == "legacy_key")
        assert legacy["editable"] is False

    def test_ensure_default_options_does_not_overwrite(self, session: Session) -> None:
        """补齐默认项不会覆盖已有配置。"""
        session.add(Option(option_key="site_name", option_value="保留我"))
        session.commit()
        option_service.ensure_default_options(session)
        assert option_service.get_value(session, "site_name") == "保留我"

    def test_is_admin_account(self, session: Session) -> None:
        """管理员白名单判定。"""
        session.add(Option(option_key="admin_accounts", option_value="admin,boss"))
        session.commit()
        assert option_service.is_admin_account(session, "admin") is True
        assert option_service.is_admin_account(session, "ADMIN") is True
        assert option_service.is_admin_account(session, "other") is False
        assert option_service.is_admin_account(session, "") is False

    def test_is_register_allowed_follows_option(self, session: Session) -> None:
        """注册开关跟随配置项变化。"""
        assert option_service.is_register_allowed(session) is True
        option_service.update_options(session, {"allow_register": "false"})
        assert option_service.is_register_allowed(session) is False


class TestAdminService:
    """后台业务逻辑。"""

    def test_collect_stats(self, session: Session, member: Member) -> None:
        """统计概览返回各实体计数。"""
        session.add(Space(space_name="库", identify="lib", member_id=member.member_id))
        session.commit()
        stats = admin_service.collect_stats(session)
        assert stats["user_count"] == 1
        assert stats["active_user_count"] == 1
        assert stats["space_count"] == 1
        assert stats["document_count"] == 0
        assert stats["index_count"] >= 0

    def test_list_users_filters_by_keyword(self, session: Session, member: Member) -> None:
        """用户列表支持关键字过滤。"""
        session.add(
            Member(account="zhangsan", real_name="张三", password=hash_password("pass1234"))
        )
        session.commit()
        users, total = admin_service.list_users(session, keyword="zhang")
        assert total == 1
        assert users[0].account == "zhangsan"

    def test_list_users_paginates(self, session: Session, member: Member) -> None:
        """用户列表分页。"""
        for index in range(5):
            session.add(
                Member(
                    account=f"user{index}",
                    real_name=f"用户{index}",
                    password=hash_password("pass1234"),
                )
            )
        session.commit()
        users, total = admin_service.list_users(session, page=1, page_size=2)
        assert total == 6
        assert len(users) == 2

    def test_create_member(self, session: Session) -> None:
        """后台新建用户。"""
        created = admin_service.create_member(
            session, account="newbie", password="pass1234", email="newbie@example.com"
        )
        assert created.account == "newbie"
        assert created.status == 0

    def test_create_member_rejects_duplicate_account(
        self, session: Session, member: Member
    ) -> None:
        """账号重复被拒绝。"""
        with pytest.raises(ConflictError):
            admin_service.create_member(session, account="admin", password="pass1234")

    def test_create_member_rejects_invalid_account(self, session: Session) -> None:
        """账号格式非法被拒绝。"""
        with pytest.raises(ValidationError):
            admin_service.create_member(session, account="a", password="pass1234")

    def test_create_member_rejects_weak_password(self, session: Session) -> None:
        """密码强度不足被拒绝。"""
        with pytest.raises(ValidationError):
            admin_service.create_member(session, account="newbie", password="abcdefgh")

    def test_update_member_status(self, session: Session, member: Member) -> None:
        """禁用用户。"""
        other = Member(account="other", real_name="其它", password=hash_password("pass1234"))
        session.add(other)
        session.commit()
        session.refresh(other)
        updated = admin_service.update_member_status(session, other.member_id, 1, member)
        assert updated.status == 1

    def test_update_member_status_rejects_self_disable(
        self, session: Session, member: Member
    ) -> None:
        """不能禁用自己的账号。"""
        with pytest.raises(ValidationError):
            admin_service.update_member_status(session, member.member_id, 1, member)

    def test_update_member_status_rejects_invalid_value(
        self, session: Session, member: Member
    ) -> None:
        """状态值只能是 0 或 1。"""
        with pytest.raises(ValidationError):
            admin_service.update_member_status(session, member.member_id, 5, member)

    def test_update_member_status_missing_user(self, session: Session, member: Member) -> None:
        """用户不存在抛 NotFoundError。"""
        with pytest.raises(NotFoundError):
            admin_service.update_member_status(session, 99999, 1, member)

    def test_reset_member_password(self, session: Session, member: Member) -> None:
        """重置密码后新密码可校验通过。"""
        from app.core.security import verify_password

        updated = admin_service.reset_member_password(
            session, member.member_id, "newpass123", member
        )
        assert verify_password(updated.password, "newpass123") is True

    def test_reset_member_password_rejects_weak(self, session: Session, member: Member) -> None:
        """重置的密码仍需满足强度要求。"""
        with pytest.raises(ValidationError):
            admin_service.reset_member_password(session, member.member_id, "short", member)

    def test_list_admin_spaces_sees_all(self, session: Session, member: Member) -> None:
        """后台文档库列表可见全部库（含他人创建的）。"""
        session.add(
            Space(
                space_name="他人库",
                identify="other-space",
                member_id=member.member_id + 999,
                is_private=1,
            )
        )
        session.commit()
        spaces, total = admin_service.list_admin_spaces(session)
        assert total == 1
        assert spaces[0].identify == "other-space"

    def test_delete_admin_space_removes_documents(self, session: Session, member: Member) -> None:
        """后台删除文档库会连带清理文档。"""
        space = Space(space_name="库", identify="lib", member_id=member.member_id)
        session.add(space)
        session.commit()
        session.refresh(space)
        session.add(
            Document(
                document_name="文档",
                identify="doc",
                space_id=space.space_id,
                parent_id=0,
                markdown="",
                content="",
                member_id=member.member_id,
                modify_at=member.member_id,
            )
        )
        session.commit()

        admin_service.delete_admin_space(session, space.space_id, member)
        assert session.get(Space, space.space_id) is None
        assert session.query(Document).filter(Document.space_id == space.space_id).count() == 0

    def test_delete_admin_space_missing(self, session: Session, member: Member) -> None:
        """文档库不存在抛 NotFoundError。"""
        with pytest.raises(NotFoundError):
            admin_service.delete_admin_space(session, 99999, member)


class TestLogService:
    """操作日志。"""

    def test_write_log(self, session: Session, member: Member) -> None:
        """写入一条日志。"""
        log = log_service.write_log(
            session, user_id=member.member_id, action="创建文档", detail="/api/spaces"
        )
        assert log is not None
        assert log.action == "创建文档"
        assert log.username == "admin"

    def test_write_log_resolves_username(self, session: Session, member: Member) -> None:
        """未指定账号时按 id 反查。"""
        log = log_service.write_log(session, user_id=member.member_id, action="操作")
        assert log is not None
        assert log.username == "admin"

    def test_write_log_with_unknown_user(self, session: Session) -> None:
        """用户已删除时账号为 None，不抛异常。"""
        log = log_service.write_log(session, user_id=88888, action="操作")
        assert log is not None
        assert log.username is None

    def test_list_logs_paginates(self, session: Session, member: Member) -> None:
        """日志列表分页，按时间倒序。"""
        for index in range(5):
            log_service.write_log(session, user_id=member.member_id, action=f"操作{index}")
        logs, total = log_service.list_logs(session, page=1, page_size=2)
        assert total == 5
        assert len(logs) == 2

    def test_list_logs_filters_by_user(self, session: Session, member: Member) -> None:
        """日志列表按操作者过滤。"""
        log_service.write_log(session, user_id=member.member_id, action="A")
        log_service.write_log(session, user_id=member.member_id + 1, action="B")
        logs, total = log_service.list_logs(session, user_id=member.member_id)
        assert total == 1
        assert logs[0].action == "A"

    def test_list_logs_filters_by_action(self, session: Session, member: Member) -> None:
        """日志列表按操作名模糊匹配。"""
        log_service.write_log(session, user_id=member.member_id, action="创建文档")
        log_service.write_log(session, user_id=member.member_id, action="删除文档")
        logs, total = log_service.list_logs(session, action="创建")
        assert total == 1
        assert logs[0].action == "创建文档"

    def test_count_logs(self, session: Session, member: Member) -> None:
        """日志计数。"""
        log_service.write_log(session, user_id=member.member_id, action="A")
        assert log_service.count_logs(session) == 1
