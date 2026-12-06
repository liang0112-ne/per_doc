"""pytest 全局夹具。

测试使用独立的 SQLite 临时库，绝不触碰开发数据。
"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import create_all_for_test, reset_engine


@pytest.fixture(autouse=True)
def registered_plugins() -> Generator[None, None, None]:
    """确保每个用例开始前插件已注册。

    插件注册在应用启动时执行（``app.main``），但 service 层单测不经过
    FastAPI 启动流程，因此在此显式调用唯一注册入口 ``register_all()``。
    """
    from app.plugins import register_all

    register_all()
    yield


@pytest.fixture(autouse=True)
def isolated_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[object, None, None]:
    """把配置指向临时目录，并重置配置与 engine 缓存。

    该夹具为 autouse，保证任何测试都不会写到开发库。
    """
    monkeypatch.setenv("PER_DOC_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("PER_DOC_DB_URL", "")
    monkeypatch.setenv("PER_DOC_UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("PER_DOC_SECRET_KEY", "test-secret-key")
    # 导出功能默认关闭（属于可选增值能力），测试中显式开启
    monkeypatch.setenv("PER_DOC_ENABLE_EXPORT", "true")
    # 默认开启强制登录（与生产默认值一致），游客相关用例显式关闭
    monkeypatch.setenv("PER_DOC_REQUIRE_LOGIN", "true")
    get_settings.cache_clear()
    reset_engine()
    yield get_settings()
    reset_engine()
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def stub_index_notify(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    """每个用例里把后台索引通知打桩。

    **为什么必须有**：``agent_index_notify`` 用**守护线程**异步通知 agent
    重建索引。守护线程可能在**测试会话结束之后**才结束，那时 pytest 的
    日志捕获流已经关闭 —— 线程里的 ``logger.warning`` 会抛
    ``ValueError: I/O operation on closed file``，
    pytest 把它当成测试失败报出来。

    **表现**：每次运行失败的用例都**不一样**（实测分别在
    ``test_search_api`` / ``test_export_api`` / ``test_admin_api``），
    与被测功能毫无关系 —— 极难定位。

    **为什么打桩而不是「等线程收尾」**：等（``flush``）会让每个用例
    多花最多 5 秒 —— 整个后端套件从 140 秒涨到 480 秒。
    而通知本身**不产出可观测状态**（agent 侧的索引不在本进程里），
    打桩它对被测行为零影响。

    **通知逻辑本身有独立测试**（``test_agent_retrieval.py`` 覆盖内部通道），
    这里要解决的是**线程生命周期**问题，不是通知行为问题。
    """
    from app.services import agent_index_notify

    monkeypatch.setattr(
        agent_index_notify,
        "notify_document_changed",
        lambda document_ids: None,
    )
    monkeypatch.setattr(
        agent_index_notify,
        "notify_document_deleted",
        lambda document_ids: None,
    )
    yield


@pytest.fixture()
def allow_guest_read(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    """允许游客浏览公开内容。

    默认配置下站点要求登录（``PER_DOC_REQUIRE_LOGIN=true``），游客一律被拒。
    需要验证「游客可读公开库」这一历史行为的用例，显式申请本夹具关闭该开关。

    注意：开关只影响**读取类**接口的准入判定，文档库本身的公开 / 私有
    可见性逻辑（``space_service``）保持不变。
    """
    monkeypatch.setenv("PER_DOC_REQUIRE_LOGIN", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def grant_admin(session: Session, account: str) -> None:
    """把账号加入管理员白名单。

    per_doc 的身份模型是两级：**管理员**（可写全部内容）与**普通用户**（只读）。
    管理员资格存在 ``md_options.admin_accounts`` 里，不是用户表的一列，
    因此需要在测试里显式写入该配置项 —— 只建 ``Member`` 记录是不够的。

    Args:
        session: 数据库会话。
        account: 要授予管理员资格的账号名。
    """
    from app.models.option import Option

    option = session.scalar(
        select(Option).where(Option.option_key == "admin_accounts")
    )
    if option is None:
        option = Option(option_key="admin_accounts", option_value="")
        session.add(option)
    accounts = [item for item in (option.option_value or "").split(",") if item]
    if account not in accounts:
        accounts.append(account)
        option.option_value = ",".join(accounts)
    session.commit()


@pytest.fixture()
def engine() -> Generator[object, None, None]:
    """内存 SQLite engine，带外键约束。"""
    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(test_engine, "connect")
    def _enable_foreign_keys(dbapi_connection: object, _record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    # 走受保护的建表入口：非测试库会直接拒绝，避免误伤生产数据
    create_all_for_test(test_engine)
    yield test_engine
    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()


@pytest.fixture()
def session(engine: object) -> Generator[Session, None, None]:
    """与内存 engine 绑定的 Session。"""
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = factory()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture()
def client() -> Generator[TestClient, None, None]:
    """FastAPI 测试客户端（仅依赖健康检查与异常处理）。"""
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
