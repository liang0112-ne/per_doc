"""M1 模型配置中枢的 agent 侧测试。

覆盖：
- ``app.llm.profiles``：档案解析、默认档案、降级链
- ``app.config.provider``：TTL 缓存、强制刷新、内部通道鉴权头
- ``app.llm.factory``：按档案发起调用、错误翻译
- ``app.services.model_service``：按版本号缓存实例

**规则 A12 的回归防线**：本文件刻意断言「agent 侧不读环境变量取模型配置」——
配置文件里若出现 ``AGENT_LLM_API_KEY`` 之类的读取，测试会失败。
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.config.provider import CONFIG_PATH, ConfigProvider
from app.core.exceptions import ModelError
from app.llm.factory import ChatMessage, ModelClient, build_client
from app.llm.profiles import ModelProfile, ProfileSet
from app.services.model_service import ModelResolver

# 一份合法的配置快照
_CONFIG_PAYLOAD: dict[str, Any] = {
    "version": "v1",
    "model_profiles": [
        {
            "id": "deepseek-chat",
            "name": "DeepSeek Chat",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "sk-secret-1234",
            "model": "deepseek-chat",
            "provider": "openai_compat",
            "temperature": 0.3,
            "max_tokens": 4096,
            "timeout": 60,
            "supports_tools": True,
            "is_default": True,
            "is_active": True,
        }
    ],
    "retrieval": {"enable_vector": True, "chunk_size": 600},
    "agent": {"write_mode_default": "manual"},
}


class _FakeClient:
    """假的 per_doc 客户端：记录调用次数，返回固定响应。"""

    def __init__(self, payload: dict[str, Any] | None = None) -> None:
        self.payload = payload if payload is not None else _CONFIG_PAYLOAD
        self.calls: list[str] = []

    def post_json(self, path: str, **_: Any) -> Any:
        """模拟一次内部通道调用。"""
        self.calls.append(path)
        return self.payload


# --------------------------------------------------------------------------
# 档案
# --------------------------------------------------------------------------


class TestModelProfile:
    """档案的数据结构。"""

    def test_from_dict_reads_all_fields(self) -> None:
        """字段完整读入。"""
        profile = ModelProfile.from_dict(_CONFIG_PAYLOAD["model_profiles"][0])
        assert profile.id == "deepseek-chat"
        assert profile.base_url == "https://api.deepseek.com/v1"
        assert profile.model == "deepseek-chat"
        assert profile.is_default is True

    def test_from_dict_tolerates_missing_fields(self) -> None:
        """缺失字段用保守默认值 —— 配置是外部输入，不能假设它完整。"""
        profile = ModelProfile.from_dict({"id": "x"})
        assert profile.base_url == ""
        assert profile.model == ""
        assert profile.is_usable() is False

    def test_base_url_trailing_slash_stripped(self) -> None:
        """端点地址的尾部斜杠被去掉，避免拼出 ``//chat/completions``。"""
        profile = ModelProfile.from_dict(
            {"id": "x", "base_url": "https://api.example.com/v1/", "model": "m", "api_key": "k"}
        )
        assert profile.base_url == "https://api.example.com/v1"

    def test_safe_repr_hides_key(self) -> None:
        """日志用的字符串表示不含 Key（规则 A13）。"""
        profile = ModelProfile.from_dict(_CONFIG_PAYLOAD["model_profiles"][0])
        assert "sk-secret-1234" not in profile.safe_repr()

    def test_is_usable_requires_all_fields(self) -> None:
        """缺端点 / 模型名 / Key 之一即不可用。"""
        base = {"id": "x", "base_url": "u", "model": "m", "api_key": "k"}
        assert ModelProfile.from_dict(base).is_usable() is True
        assert ModelProfile.from_dict({**base, "api_key": ""}).is_usable() is False
        assert ModelProfile.from_dict({**base, "is_active": False}).is_usable() is False


class TestProfileSet:
    """档案集合：默认档案与降级链。"""

    def test_default_returns_default_profile(self) -> None:
        """默认档案即降级链的第一项。"""
        profiles = ProfileSet.from_payload(_CONFIG_PAYLOAD)
        assert profiles.default() is not None
        assert profiles.default().id == "deepseek-chat"

    def test_default_falls_back_to_first_usable(self) -> None:
        """没有标记默认时，取第一个可用档案。"""
        payload = {
            "version": "v",
            "model_profiles": [
                {"id": "a", "base_url": "u", "model": "m", "api_key": "k", "is_active": True},
                {"id": "b", "base_url": "u", "model": "m", "api_key": "k", "is_active": True},
            ],
        }
        profiles = ProfileSet.from_payload(payload)
        assert profiles.default().id == "a"

    def test_disabled_profile_is_not_usable(self) -> None:
        """停用的档案不进降级链。"""
        payload = {
            "version": "v",
            "model_profiles": [
                {
                    "id": "off",
                    "base_url": "u",
                    "model": "m",
                    "api_key": "k",
                    "is_default": True,
                    "is_active": False,
                }
            ],
        }
        profiles = ProfileSet.from_payload(payload)
        assert profiles.default() is None
        assert profiles.is_empty() is True

    def test_by_id(self) -> None:
        """按 id 查找档案。"""
        profiles = ProfileSet.from_payload(_CONFIG_PAYLOAD)
        assert profiles.by_id("deepseek-chat") is not None
        assert profiles.by_id("ghost") is None

    def test_version_preserved(self) -> None:
        """版本号被保留（用于判断是否重建实例）。"""
        assert ProfileSet.from_payload(_CONFIG_PAYLOAD).version == "v1"


# --------------------------------------------------------------------------
# 配置拉取器
# --------------------------------------------------------------------------


class TestConfigProvider:
    """内部通道配置拉取器。"""

    def test_fetch_uses_internal_path(self) -> None:
        """走内部通道的配置接口。"""
        client = _FakeClient()
        provider = ConfigProvider(client=client)  # type: ignore[arg-type]
        provider.fetch()
        assert client.calls == [CONFIG_PATH]

    def test_fetch_caches_within_ttl(self) -> None:
        """TTL 内不重复拉取。"""
        client = _FakeClient()
        provider = ConfigProvider(client=client, ttl=60)  # type: ignore[arg-type]
        provider.fetch()
        provider.fetch()
        provider.fetch()
        assert len(client.calls) == 1

    def test_fetch_refreshes_after_ttl(self) -> None:
        """TTL 过期后重新拉取（这就是「改完配置生效」的机制）。"""
        client = _FakeClient()
        provider = ConfigProvider(client=client, ttl=0)  # type: ignore[arg-type]
        provider.fetch()
        provider.fetch()
        assert len(client.calls) == 2

    def test_force_bypasses_cache(self) -> None:
        """强制刷新绕过缓存。"""
        client = _FakeClient()
        provider = ConfigProvider(client=client, ttl=600)  # type: ignore[arg-type]
        provider.fetch()
        provider.fetch(force=True)
        assert len(client.calls) == 2

    def test_invalidate_clears_cache(self) -> None:
        """清缓存后下次调用重新拉取。"""
        client = _FakeClient()
        provider = ConfigProvider(client=client, ttl=600)  # type: ignore[arg-type]
        provider.fetch()
        provider.invalidate()
        provider.fetch()
        assert len(client.calls) == 2

    def test_profiles_returns_profile_set(self) -> None:
        """档案集合来自配置快照。"""
        provider = ConfigProvider(client=_FakeClient())  # type: ignore[arg-type]
        profiles = provider.profiles()
        assert profiles.version == "v1"
        assert profiles.default().id == "deepseek-chat"

    def test_group_returns_group_values(self) -> None:
        """分组配置可单独读取。"""
        provider = ConfigProvider(client=_FakeClient())  # type: ignore[arg-type]
        assert provider.group("retrieval")["chunk_size"] == 600

    def test_group_missing_returns_empty(self) -> None:
        """分组不存在时返回空字典而不是报错。"""
        provider = ConfigProvider(client=_FakeClient())  # type: ignore[arg-type]
        assert provider.group("nope") == {}

    def test_version(self) -> None:
        """版本号可单独读取。"""
        provider = ConfigProvider(client=_FakeClient())  # type: ignore[arg-type]
        assert provider.version() == "v1"

    def test_illegal_payload_raises(self) -> None:
        """上游返回非字典时抛错。"""
        client = _FakeClient(payload=["not", "a", "dict"])
        provider = ConfigProvider(client=client)  # type: ignore[arg-type]
        with pytest.raises(Exception):
            provider.fetch()


# --------------------------------------------------------------------------
# 模型客户端
# --------------------------------------------------------------------------


class TestModelClient:
    """按档案发起 OpenAI 兼容调用。"""

    def test_chat_posts_to_profile_endpoint(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """请求发往档案里的端点，且带上档案的 Key。"""
        captured: dict[str, Any] = {}

        def _post(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
            captured["url"] = url
            captured["auth"] = kwargs.get("headers", {}).get("Authorization")
            captured["body"] = kwargs.get("json", {})
            return httpx.Response(
                200,
                json={
                    "model": "deepseek-chat",
                    "choices": [{"message": {"content": "pong"}}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                },
            )

        profile = ModelProfile.from_dict(_CONFIG_PAYLOAD["model_profiles"][0])
        client = build_client(profile)
        monkeypatch.setattr(httpx.Client, "post", _post)
        result = client.chat([ChatMessage(role="user", content="ping")])
        assert result.content == "pong"
        assert result.total_tokens == 5
        assert "api.deepseek.com" in captured["url"]
        assert captured["auth"] == "Bearer sk-secret-1234"
        assert captured["body"]["model"] == "deepseek-chat"
        assert captured["body"]["messages"] == [{"role": "user", "content": "ping"}]

    def test_missing_endpoint_raises(self) -> None:
        """档案缺端点时报错。"""
        with pytest.raises(ModelError):
            ModelClient(ModelProfile(id="x", name="x", base_url="", api_key="k", model="m"))

    def test_error_status_is_translated(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """4xx 被翻译成可读错误，不重试。"""
        attempts = {"count": 0}

        def _post(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
            attempts["count"] += 1
            return httpx.Response(401, json={"error": "invalid key"})

        monkeypatch.setattr(httpx.Client, "post", _post)
        profile = ModelProfile.from_dict(_CONFIG_PAYLOAD["model_profiles"][0])
        with pytest.raises(ModelError) as excinfo:
            build_client(profile).chat([ChatMessage(role="user", content="ping")])
        assert "鉴权" in str(excinfo.value)
        # 4xx 不重试
        assert attempts["count"] == 1

    def test_server_error_retries(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """5xx 会重试。"""
        attempts = {"count": 0}

        def _post(self: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
            attempts["count"] += 1
            return httpx.Response(503, json={"error": "busy"})

        monkeypatch.setattr(httpx.Client, "post", _post)
        profile = ModelProfile.from_dict(_CONFIG_PAYLOAD["model_profiles"][0])
        with pytest.raises(ModelError):
            build_client(profile).chat([ChatMessage(role="user", content="ping")])
        assert attempts["count"] == 3  # 首次 + 2 次重试

    def test_invalid_response_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """响应缺少 choices 时报错。"""
        monkeypatch.setattr(
            httpx.Client,
            "post",
            lambda self, url, **kwargs: httpx.Response(200, json={"choices": []}),
        )
        profile = ModelProfile.from_dict(_CONFIG_PAYLOAD["model_profiles"][0])
        with pytest.raises(ModelError):
            build_client(profile).chat([ChatMessage(role="user", content="ping")])


# --------------------------------------------------------------------------
# 模型解析器
# --------------------------------------------------------------------------


class TestModelResolver:
    """按配置版本缓存模型实例。"""

    def test_client_uses_default_profile(self) -> None:
        """默认档案被用作模型客户端。"""
        resolver = ModelResolver(provider=ConfigProvider(client=_FakeClient()))  # type: ignore[arg-type]
        client = resolver.client()
        assert client.profile.id == "deepseek-chat"

    def test_client_cached_within_version(self) -> None:
        """版本不变时复用同一个实例。"""
        resolver = ModelResolver(provider=ConfigProvider(client=_FakeClient()))  # type: ignore[arg-type]
        assert resolver.client() is resolver.client()

    def test_client_rebuilt_when_version_changes(self) -> None:
        """版本变化 → 重建实例（这就是「改完配置免重启生效」）。"""
        client = _FakeClient()
        provider = ConfigProvider(client=client, ttl=0)  # type: ignore[arg-type]
        resolver = ModelResolver(provider=provider)
        first = resolver.client()
        client.payload = {**_CONFIG_PAYLOAD, "version": "v2"}
        second = resolver.client()
        assert first is not second
        assert second.profile.id == "deepseek-chat"

    def test_client_by_profile_id(self) -> None:
        """可指定档案 id。"""
        resolver = ModelResolver(provider=ConfigProvider(client=_FakeClient()))  # type: ignore[arg-type]
        assert resolver.client(profile_id="deepseek-chat").profile.id == "deepseek-chat"

    def test_unknown_profile_id_raises(self) -> None:
        """指定不存在的档案时报错。"""
        resolver = ModelResolver(provider=ConfigProvider(client=_FakeClient()))  # type: ignore[arg-type]
        with pytest.raises(ModelError):
            resolver.client(profile_id="ghost")

    def test_no_profile_raises_with_hint(self) -> None:
        """没有可用档案时给出可操作的提示。"""
        empty = _FakeClient(payload={"version": "v", "model_profiles": []})
        resolver = ModelResolver(provider=ConfigProvider(client=empty))  # type: ignore[arg-type]
        with pytest.raises(ModelError) as excinfo:
            resolver.client()
        assert "模型档案" in str(excinfo.value)


class TestRuleA12:
    """规则 A12：agent 不得从环境变量取模型配置。"""

    def test_settings_have_no_model_env_fields(self) -> None:
        """配置里不再有 base_url / api_key / model 这类环境变量入口。"""
        from app.core.config import Settings

        fields = set(Settings.model_fields)
        for forbidden in ("llm_base_url", "llm_api_key", "llm_model"):
            assert forbidden not in fields

    def test_agent_source_does_not_read_model_env(self) -> None:
        """源码里不出现读取模型配置环境变量的写法。"""
        import pathlib

        root = pathlib.Path(__file__).resolve().parent.parent / "app"
        pattern = "AGENT_LLM_API_KEY"
        for path in root.rglob("*.py"):
            content = path.read_text(encoding="utf-8")
            assert pattern not in content, path
