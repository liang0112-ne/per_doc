"""Cookie 透传链路的测试（**安全关键**）。

**为什么这组测试重要**：agent 侧要调 per_doc 的 ``/api/spaces`` 判定
「这个用户能看到哪些文档库」，而那个接口靠 **Cookie** 识别身份。
如果 Cookie 断在链路上，agent 侧的可见库白名单恒为空 ——
表现是「检索永远查不到东西」，而且很难定位。

链路：浏览器 → per_doc API → AgentClient → agent 服务 → PerDocClient → per_doc
"""

from __future__ import annotations

import asyncio
from typing import Any

from app.clients.agent_client import _cookie_header


class TestCookieHeader:
    """Cookie 头拼接。"""

    def test_joins_pairs(self) -> None:
        """多对 Cookie 用 ``; `` 连接。"""
        assert _cookie_header({"a": "1", "b": "2"}) == "a=1; b=2"

    def test_empty_returns_empty(self) -> None:
        """空字典返回空串。"""
        assert _cookie_header({}) == ""

    def test_skips_empty_values(self) -> None:
        """空值被跳过。"""
        assert _cookie_header({"a": "", "b": "2"}) == "b=2"

    def test_rejects_semicolon_injection(self) -> None:
        """值里的分号会被拒绝（防止注入额外的 Cookie）。"""
        result = _cookie_header({"a": "1; injected=2"})
        assert result == ""

    def test_rejects_newline_injection(self) -> None:
        """值里的换行会被拒绝（防止拆断请求头）。"""
        assert _cookie_header({"a": "1\r\nX-Evil: 1"}) == ""

    def test_rejects_comma_injection(self) -> None:
        """值里的逗号会被拒绝。"""
        assert _cookie_header({"a": "1, b=2"}) == ""

    def test_keeps_valid_cookies(self) -> None:
        """合法 Cookie 保留。"""
        result = _cookie_header({"per_doc_session": "abc123", "per_doc_access": "xyz"})
        assert "per_doc_session=abc123" in result
        assert "per_doc_access=xyz" in result


class TestAgentClientForwardsCookies:
    """AgentClient 转发 Cookie。"""

    def test_stream_chat_sends_cookie_header(self, monkeypatch: Any) -> None:
        """``stream_chat`` 把 Cookie 放进请求头。"""
        import httpx

        from app.clients.agent_client import AgentClient

        captured: dict[str, Any] = {}

        class FakeStream:
            """假的响应流。"""

            status_code = 200

            async def aiter_bytes(self) -> Any:
                """产出空流。"""
                if False:
                    yield b""

            async def aread(self) -> bytes:
                """返回空体。"""
                return b""

        class FakeAsyncClient:
            """假的 httpx 客户端。"""

            def __init__(self, **kwargs: Any) -> None:
                """记录构造参数。

                Args:
                    **kwargs: httpx 构造参数。
                """
                captured["init"] = kwargs

            async def __aenter__(self) -> FakeAsyncClient:
                """进入上下文。

                Returns:
                    自身。
                """
                return self

            async def __aexit__(self, *args: Any) -> None:
                """退出上下文。"""
                return None

            def stream(self, method: str, url: str, **kwargs: Any) -> FakeStream:
                """记录流式请求参数。

                Args:
                    method: HTTP 方法。
                    url: 地址。
                    **kwargs: 其它参数。

                Returns:
                    假响应。
                """
                captured["method"] = method
                captured["url"] = url
                captured["headers"] = kwargs.get("headers", {})
                captured["json"] = kwargs.get("json", {})
                return FakeStreamContext(FakeStream())

        class FakeStreamContext:
            """``client.stream(...)`` 的上下文管理器。

            Attributes:
                stream: 假响应流。
            """

            def __init__(self, stream: FakeStream) -> None:
                """初始化。

                Args:
                    stream: 假响应流。
                """
                self.stream = stream

            async def __aenter__(self) -> FakeStream:
                """进入上下文。

                Returns:
                    假响应流。
                """
                return self.stream

            async def __aexit__(self, *args: Any) -> None:
                """退出上下文。"""
                return None

        monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

        client = AgentClient(base_url="http://agent.test", token="secret")

        async def run() -> list[bytes]:
            """跑一次流式对话。

            Returns:
                收到的字节块。
            """
            return [
                chunk
                async for chunk in client.stream_chat(
                    conversation_id="c1",
                    message="你好",
                    account="alice",
                    cookies={"per_doc_session": "sess", "per_doc_access": "acc"},
                )
            ]

        chunks = asyncio.run(run())
        assert chunks == []
        headers = captured["headers"]
        assert "per_doc_session=sess" in headers["Cookie"]
        assert "per_doc_access=acc" in headers["Cookie"]
        # 共享密钥也要在
        assert "secret" in " ".join(str(v) for v in headers.values())

    def test_stream_chat_without_cookies(self, monkeypatch: Any) -> None:
        """没有 Cookie 时不设置 Cookie 头。"""
        import httpx

        from app.clients.agent_client import AgentClient

        captured: dict[str, Any] = {}

        class FakeStream:
            """假的响应流。"""

            status_code = 200

            async def aiter_bytes(self) -> Any:
                """产出空流。"""
                if False:
                    yield b""

            async def aread(self) -> bytes:
                """返回空体。"""
                return b""

        class FakeStreamContext:
            """``client.stream(...)`` 的上下文管理器。

            Attributes:
                stream: 假响应流。
            """

            def __init__(self, stream: FakeStream) -> None:
                """初始化。

                Args:
                    stream: 假响应流。
                """
                self.stream = stream

            async def __aenter__(self) -> FakeStream:
                """进入上下文。

                Returns:
                    假响应流。
                """
                return self.stream

            async def __aexit__(self, *args: Any) -> None:
                """退出上下文。"""
                return None

        class FakeAsyncClient:
            """假的 httpx 客户端。"""

            def __init__(self, **kwargs: Any) -> None:
                """记录构造参数。

                Args:
                    **kwargs: httpx 构造参数。
                """
                captured["init"] = kwargs

            async def __aenter__(self) -> FakeAsyncClient:
                """进入上下文。

                Returns:
                    自身。
                """
                return self

            async def __aexit__(self, *args: Any) -> None:
                """退出上下文。"""
                return None

            def stream(self, method: str, url: str, **kwargs: Any) -> Any:
                """记录流式请求参数。

                Args:
                    method: HTTP 方法。
                    url: 地址。
                    **kwargs: 其它参数。

                Returns:
                    上下文管理器。
                """
                captured["headers"] = kwargs.get("headers", {})
                return FakeStreamContext(FakeStream())

        monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

        client = AgentClient(base_url="http://agent.test", token="secret")

        async def run() -> None:
            """跑一次流式对话。"""
            async for _ in client.stream_chat(
                conversation_id="c1",
                message="你好",
                account="guest",
            ):
                pass

        asyncio.run(run())
        assert "Cookie" not in captured["headers"]
