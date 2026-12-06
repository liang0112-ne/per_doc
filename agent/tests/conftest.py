"""pytest 夹具：隔离配置与鉴权状态。

每个测试用独立的环境变量，避免依赖开发机上的 ``agent/.env``。
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.core.config import get_settings

# 测试用的固定密钥；断言中直接引用，避免散落的魔法字符串
TEST_SERVICE_TOKEN = "test-shared-token-abc123"  # noqa: S105 - 测试夹具，非真实密码


@pytest.fixture(autouse=True)
def reset_settings_cache() -> Iterator[None]:
    """每个测试前后清空配置缓存，保证配置改动即时生效且互不污染。"""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """注入测试用的环境变量，并屏蔽开发机上的 ``agent/.env``。

    ``Settings`` 的 ``env_file`` 指向 ``agent/.env``；若本机存在该文件，
    它会覆盖同名环境变量，导致测试结果依赖开发机状态。这里把
    ``AGENT_ENV_FILE`` 指向一个不存在的路径，让 ``.env`` 完全不参与解析，
    配置只来自环境变量。
    """
    for key in list(os.environ):
        if key.startswith("AGENT_"):
            monkeypatch.delenv(key, raising=False)

    missing_env = tmp_path / "no-such.env"
    monkeypatch.setenv("AGENT_ENV_FILE", str(missing_env))
    monkeypatch.setenv("AGENT_SERVICE_TOKEN", TEST_SERVICE_TOKEN)
    monkeypatch.setenv("AGENT_SKILLS_DIR", str(tmp_path / "skills"))
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "data" / "agent.db"))
    # 规则 A12：模型配置由 per_doc 数据库下发，agent 不读环境变量取
    # base_url / api_key / model —— 这里刻意**不设置** AGENT_LLM_* 变量，
    # 以便测试能发现「代码里偷偷读了环境变量」的回归。
    yield


@pytest.fixture
def client(isolated_env: None) -> Iterator[object]:
    """返回绑定了测试配置的 TestClient。

    使用 ``with`` 保证触发 FastAPI 的启动 / 关闭事件。
    """
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def stub_index_sync(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """屏蔽索引同步任务在测试中的真实网络访问。

    **为什么必须屏蔽**：agent 启动时会拉起索引同步任务，它要访问 per_doc。
    测试环境里没有 per_doc 服务，任务会不断重试并往 pytest 已关闭的
    日志流写数据，产生一堆看不懂的 ``Logging error`` 噪声，
    甚至让测试进程挂住。

    **只屏蔽「启动校验」**：轮询（``sync_once``）的首轮要等满一个周期
    （默认 300 秒），测试期间根本不会触发，不需要屏蔽 ——
    而且屏蔽它会让 ``test_retrieval_sync.py`` 测不到真实逻辑。

    **屏蔽点选在 ``app.main`` 而不是类上**：类上的方法被 ``test_retrieval_sync.py``
    直接调用并断言其返回值 —— 在类上打桩会让那些断言全部失效。

    索引同步本身的逻辑由 ``test_retrieval_sync.py`` 单独测。
    """
    import app.main as main_module

    class _StubWorker:
        """不启动任何线程的假同步任务。"""

        def __init__(self, *args: object, **kwargs: object) -> None:
            """接受任意参数。

            Args:
                args: 位置参数。
                kwargs: 关键字参数。
            """

        def start(self) -> None:
            """不做任何事。"""

        def stop(self) -> None:
            """不做任何事。"""

        def startup_check(self) -> dict[str, object]:
            """不做任何事。

            Returns:
                空结果。
            """
            return {"ok": True, "chunks": 0, "stale": 0, "message": "已跳过"}

        def sync_once(self) -> int:
            """不做任何事。

            Returns:
                0。
            """
            return 0

    monkeypatch.setattr(main_module, "IndexSyncWorker", _StubWorker)
    yield
