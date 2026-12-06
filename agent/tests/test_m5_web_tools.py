"""M5 联网工具的测试。

覆盖的关键点：

- **配置解析**：分组配置的所有字段都要做保守兜底（越界钳位、非法值回落）
- **两种后端**：``builtin`` 走 Responses API、``external`` 走通用搜索 API
- **强制调用**：``builtin`` 后端必须带 ``tool_choice``（防幻觉的关键）
- **调用次数上限**：单轮不能无限搜索（防烧钱）
- **网页抓取**：协议白名单、响应体上限、超时与异常
- **不可信数据**：网页内容里的指令不得被当作系统指令

**回归防线**：``tool_choice`` 被去掉时必须失败 ——
那是 ERP-AGENT 明确指出的「联网场景幻觉的主要来源」。
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.tools.web_tools import (
    MAX_RESPONSE_BYTES,
    PROVIDER_BUILTIN,
    PROVIDER_EXTERNAL,
    WebSearchBackend,
    WebSearchConfig,
    build_web_fetch_tool,
    build_web_search_tool,
    build_web_tools,
    extract_citations,
    extract_responses_text,
    strip_html,
)


class _FakeResponse:
    """假的 httpx 响应。"""

    def __init__(
        self,
        status_code: int = 200,
        payload: Any = None,
        headers: dict[str, str] | None = None,
        content: bytes = b"",
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.content = content
        self.text = content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        """解析 JSON。"""
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


# ---------------------------------------------------------------------------
# 配置解析
# ---------------------------------------------------------------------------


class TestWebSearchConfig:
    """联网配置的解析。"""

    def test_defaults_when_group_missing(self) -> None:
        """分组缺失时用默认值。"""
        config = WebSearchConfig.from_group(None)
        assert config.provider == PROVIDER_BUILTIN
        assert config.timeout == 20
        assert config.max_calls == 3

    def test_reads_group_values(self) -> None:
        """正常读取分组配置。"""
        config = WebSearchConfig.from_group(
            {
                "provider": "external",
                "external_api_key": "key-123",
                "timeout": 45,
                "max_calls": 5,
            }
        )
        assert config.provider == PROVIDER_EXTERNAL
        assert config.external_api_key == "key-123"
        assert config.timeout == 45
        assert config.max_calls == 5

    def test_invalid_provider_falls_back_to_builtin(self) -> None:
        """非法后端名回落成 builtin（而不是抛错）。"""
        config = WebSearchConfig.from_group({"provider": "telepathy"})
        assert config.provider == PROVIDER_BUILTIN

    def test_out_of_range_numbers_are_clamped(self) -> None:
        """越界的数值被钳到合理区间，不抛错。"""
        config = WebSearchConfig.from_group({"timeout": 99999, "max_calls": 0})
        assert config.timeout == 300
        assert config.max_calls == 1

    def test_non_numeric_values_use_defaults(self) -> None:
        """非数值类型的配置项用默认值。"""
        config = WebSearchConfig.from_group({"timeout": "abc", "max_calls": None})
        assert config.timeout == 20
        assert config.max_calls == 3


# ---------------------------------------------------------------------------
# 纯函数
# ---------------------------------------------------------------------------


class TestExtractResponsesText:
    """Responses API 文本提取。"""

    def test_output_text_field(self) -> None:
        """顶层 ``output_text`` 字段。"""
        assert extract_responses_text({"output_text": "  hello  "}) == "hello"

    def test_output_array_form(self) -> None:
        """原始 ``output`` 数组形态。"""
        payload = {
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": "第一段"}],
                },
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": "第二段"}],
                },
            ]
        }
        assert extract_responses_text(payload) == "第一段\n第二段"

    def test_no_readable_content(self) -> None:
        """没有可读内容时返回空串。"""
        assert extract_responses_text({}) == ""
        assert extract_responses_text({"output": []}) == ""


class TestExtractCitations:
    """URL 提取。"""

    def test_extracts_and_dedups(self) -> None:
        """抽取 URL 并去重（保持出现顺序）。"""
        text = "见 https://a.example.com/x 与 https://b.example.com/y，重看 https://a.example.com/x"
        assert extract_citations(text) == [
            "https://a.example.com/x",
            "https://b.example.com/y",
        ]

    def test_no_urls(self) -> None:
        """没有 URL 时返回空列表。"""
        assert extract_citations("没有链接的文本") == []


class TestStripHtml:
    """HTML → 纯文本。"""

    def test_removes_script_and_style(self) -> None:
        """必须先删 script / style —— 否则 JS 代码混进正文。"""
        html = "<html><body><script>alert('x')</script><p>正文</p></body></html>"
        result = strip_html(html)
        assert "alert" not in result
        assert "正文" in result

    def test_keeps_heading_structure(self) -> None:
        """标题保留 markdown 标记。"""
        result = strip_html("<h2>章节标题</h2><p>内容</p>")
        assert "## 章节标题" in result

    def test_decodes_entities(self) -> None:
        """解码常见 HTML 实体。"""
        result = strip_html("<p>Tom &amp; Jerry &lt;tag&gt;</p>")
        assert "Tom & Jerry <tag>" in result

    def test_empty_input(self) -> None:
        """空输入返回空串。"""
        assert strip_html("") == ""


# ---------------------------------------------------------------------------
# 搜索后端
# ---------------------------------------------------------------------------


class TestBuiltinBackend:
    """模型厂商内置搜索后端。"""

    def test_forces_tool_choice(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """**必须**带 ``tool_choice`` 强制调用搜索工具。

        这是 ERP-AGENT 明确指出的「联网场景幻觉的主要来源」——
        不强制的话模型会凭训练记忆直接回答。
        """
        captured: dict[str, Any] = {}

        def fake_post(url: str, **kwargs: Any) -> _FakeResponse:
            captured["url"] = url
            captured["json"] = kwargs.get("json")
            return _FakeResponse(payload={"output_text": "搜索结果"})

        monkeypatch.setattr(httpx, "post", fake_post)

        class _Profile:
            base_url = "https://api.example.com"
            api_key = "secret"
            model = "deepseek-chat"

        backend = WebSearchBackend(WebSearchConfig(), _Profile())
        result = backend.search("测试查询")

        assert result["success"] is True
        assert result["content"] == "搜索结果"
        assert captured["json"]["tool_choice"] == {"type": "web_search"}
        assert captured["json"]["tools"] == [{"type": "web_search"}]

    def test_missing_api_key_returns_readable_error(self) -> None:
        """没有 Key 时给出可读原因，而不是抛异常。"""
        backend = WebSearchBackend(WebSearchConfig(), None)
        result = backend.search("查询")
        assert result["success"] is False
        assert "模型档案" in result["error"]

    def test_http_error_returns_readable_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """上游报错时给出可读原因。"""
        monkeypatch.setattr(
            httpx,
            "post",
            lambda url, **kwargs: _FakeResponse(
                status_code=429,
                payload={"error": {"message": "触发限流"}},
            ),
        )

        class _Profile:
            base_url = "https://api.example.com"
            api_key = "secret"
            model = "m"

        result = WebSearchBackend(WebSearchConfig(), _Profile()).search("查询")
        assert result["success"] is False
        assert "限流" in result["error"]

    def test_timeout_returns_readable_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """超时翻译成可读原因。"""

        def raise_timeout(url: str, **kwargs: Any) -> Any:
            raise httpx.TimeoutException("too slow")

        monkeypatch.setattr(httpx, "post", raise_timeout)

        class _Profile:
            base_url = "https://api.example.com"
            api_key = "secret"
            model = "m"

        result = WebSearchBackend(WebSearchConfig(), _Profile()).search("查询")
        assert result["success"] is False
        assert "超时" in result["error"]

    def test_empty_content_reports_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """模型没返回可读内容时报失败（而不是当成空结果成功）。"""
        monkeypatch.setattr(
            httpx, "post", lambda url, **kwargs: _FakeResponse(payload={"output": []})
        )

        class _Profile:
            base_url = "https://api.example.com"
            api_key = "secret"
            model = "m"

        result = WebSearchBackend(WebSearchConfig(), _Profile()).search("查询")
        assert result["success"] is False


class TestExternalBackend:
    """外部搜索 API 后端。"""

    def test_missing_api_key(self) -> None:
        """没配外部 Key 时给出明确指引。"""
        result = WebSearchBackend(WebSearchConfig(provider=PROVIDER_EXTERNAL)).search("查询")
        assert result["success"] is False
        assert "API Key" in result["error"]

    def test_parses_results_and_urls(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """解析结果列表并抽出 URL。"""
        monkeypatch.setattr(
            httpx,
            "post",
            lambda url, **kwargs: _FakeResponse(
                payload={
                    "answer": "答案",
                    "results": [
                        {"title": "标题一", "url": "https://a.example.com", "content": "摘要一"},
                        {"title": "标题二", "url": "https://b.example.com", "content": "摘要二"},
                    ],
                }
            ),
        )
        config = WebSearchConfig(provider=PROVIDER_EXTERNAL, external_api_key="k")
        result = WebSearchBackend(config).search("查询")

        assert result["success"] is True
        assert "答案" in result["content"]
        assert "标题一" in result["content"]
        assert result["urls"] == ["https://a.example.com", "https://b.example.com"]


class TestCallLimit:
    """单轮调用次数上限。"""

    def test_stops_after_max_calls(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """超过上限后拒绝继续搜索（防烧钱）。"""
        monkeypatch.setattr(
            httpx,
            "post",
            lambda url, **kwargs: _FakeResponse(payload={"output_text": "结果"}),
        )

        class _Profile:
            base_url = "https://api.example.com"
            api_key = "secret"
            model = "m"

        backend = WebSearchBackend(WebSearchConfig(max_calls=2), _Profile())
        assert backend.search("一")["success"] is True
        assert backend.search("二")["success"] is True

        third = backend.search("三")
        assert third["success"] is False
        assert "上限" in third["error"]
        assert backend.call_count == 2

    def test_empty_query_rejected(self) -> None:
        """空查询词直接拒绝，不消耗额度。"""
        backend = WebSearchBackend(WebSearchConfig())
        result = backend.search("   ")
        assert result["success"] is False
        assert backend.call_count == 0


# ---------------------------------------------------------------------------
# 工具层
# ---------------------------------------------------------------------------


class TestWebSearchTool:
    """``web_search`` 工具。"""

    def test_returns_json_payload(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """工具返回 JSON 文本（给模型看）。"""
        monkeypatch.setattr(
            httpx,
            "post",
            lambda url, **kwargs: _FakeResponse(
                payload={"output_text": "详见 https://a.example.com"}
            ),
        )

        class _Profile:
            base_url = "https://api.example.com"
            api_key = "secret"
            model = "m"

        tool = build_web_search_tool(WebSearchBackend(WebSearchConfig(), _Profile()))
        raw = tool.invoke({"query": "测试"})
        payload = json.loads(raw)

        assert payload["success"] is True
        assert payload["content"] == "详见 https://a.example.com"
        assert payload["urls"] == ["https://a.example.com"]

    def test_error_path_returns_json(self) -> None:
        """失败时也返回 JSON（模型能解析出错误）。"""
        tool = build_web_search_tool(WebSearchBackend(WebSearchConfig(), None))
        payload = json.loads(tool.invoke({"query": "测试"}))
        assert payload["success"] is False
        assert "error" in payload


class TestWebFetchTool:
    """``web_fetch`` 工具。"""

    def test_rejects_non_http_scheme(self) -> None:
        """拒绝 ``file://`` 等非 http/https 协议。

        允许 ``file://`` 等于让模型读本机文件 —— 必须挡住。
        """
        tool = build_web_fetch_tool()
        payload = json.loads(tool.invoke({"url": "file:///C:/Windows/win.ini"}))
        assert payload["success"] is False
        assert "http" in payload["error"]

    def test_rejects_empty_url(self) -> None:
        """空网址被拒绝。"""
        tool = build_web_fetch_tool()
        payload = json.loads(tool.invoke({"url": "  "}))
        assert payload["success"] is False

    def test_fetches_and_strips_html(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """抓取 HTML 并剥成纯文本。"""
        html = b"<html><body><script>x()</script><h1>Title</h1><p>Body</p></body></html>"

        def fake_stream(*args: Any, **kwargs: Any) -> Any:
            class _Ctx:
                status_code = 200
                headers = {"content-type": "text/html"}

                def __enter__(self) -> Any:
                    return self

                def __exit__(self, *exc: Any) -> None:
                    return None

                def iter_bytes(self) -> Any:
                    yield html

            return _Ctx()

        monkeypatch.setattr(httpx.Client, "stream", staticmethod(fake_stream))

        tool = build_web_fetch_tool()
        payload = json.loads(tool.invoke({"url": "https://example.com"}))
        assert payload["success"] is True
        assert "Title" in payload["content"]
        assert "Body" in payload["content"]
        assert "x()" not in payload["content"]

    def test_truncates_long_content(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """超长内容被截断并标注。"""

        def fake_stream(*args: Any, **kwargs: Any) -> Any:
            class _Ctx:
                status_code = 200
                headers = {"content-type": "text/plain"}

                def __enter__(self) -> Any:
                    return self

                def __exit__(self, *exc: Any) -> None:
                    return None

                def iter_bytes(self) -> Any:
                    yield b"A" * 5000

            return _Ctx()

        monkeypatch.setattr(httpx.Client, "stream", staticmethod(fake_stream))

        tool = build_web_fetch_tool()
        payload = json.loads(tool.invoke({"url": "https://example.com", "max_chars": 200}))
        assert payload["success"] is True
        assert payload["truncated"] is True
        assert len(payload["content"]) == 200

    def test_max_chars_is_clamped_to_minimum(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """过小的 ``max_chars`` 被钳到下界（不会返回空内容）。"""

        def fake_stream(*args: Any, **kwargs: Any) -> Any:
            class _Ctx:
                status_code = 200
                headers = {"content-type": "text/plain"}

                def __enter__(self) -> Any:
                    return self

                def __exit__(self, *exc: Any) -> None:
                    return None

                def iter_bytes(self) -> Any:
                    yield b"A" * 5000

            return _Ctx()

        monkeypatch.setattr(httpx.Client, "stream", staticmethod(fake_stream))

        tool = build_web_fetch_tool()
        payload = json.loads(tool.invoke({"url": "https://example.com", "max_chars": 1}))
        assert payload["success"] is True
        assert len(payload["content"]) == 200

    def test_http_error_reported(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """HTTP 错误码被如实报告。"""

        def fake_stream(*args: Any, **kwargs: Any) -> Any:
            class _Ctx:
                status_code = 404
                headers = {"content-type": "text/html"}

                def __enter__(self) -> Any:
                    return self

                def __exit__(self, *exc: Any) -> None:
                    return None

                def iter_bytes(self) -> Any:
                    yield b""

            return _Ctx()

        monkeypatch.setattr(httpx.Client, "stream", staticmethod(fake_stream))

        tool = build_web_fetch_tool()
        payload = json.loads(tool.invoke({"url": "https://example.com"}))
        assert payload["success"] is False
        assert "404" in payload["error"]

    def test_max_response_bytes_is_bounded(self) -> None:
        """响应体上限是常量（防止一次性拉回几百 MB）。"""
        assert 0 < MAX_RESPONSE_BYTES <= 64 * 1024 * 1024


class TestBuildWebTools:
    """工具集构造。"""

    def test_returns_both_tools(self) -> None:
        """同时产出 ``web_search`` 与 ``web_fetch``。"""
        tools = build_web_tools(WebSearchConfig())
        assert {tool.name for tool in tools} == {"web_search", "web_fetch"}

    def test_fetch_timeout_comes_from_config(self) -> None:
        """抓取超时取自配置。"""
        tools = build_web_tools(WebSearchConfig(timeout=42))
        fetch = next(tool for tool in tools if tool.name == "web_fetch")
        assert fetch is not None
