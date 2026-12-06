"""AG3 测试：per_doc HTTP 客户端 + 身份透传。

覆盖：
    - Cookie 头解析
    - Cookie 白名单过滤（只透传会话与访问凭据）
    - 身份透传：Cookie 确实出现在上游请求中
    - 不跨请求共享 Cookie（防串号）
    - 上游错误的翻译
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from app.core.exceptions import UpstreamError
from app.integrations.per_doc_client import PerDocClient, parse_cookie_header

# mock per_doc 收到的请求
RECEIVED: list[dict[str, Any]] = []


class Handler(BaseHTTPRequestHandler):
    """最小 per_doc mock：回显请求信息。"""

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        RECEIVED.append(
            {
                "path": self.path,
                "headers": dict(self.headers),
            }
        )
        # 含 "missing" 的路径返回 404，用于验证上游错误翻译
        status = 404 if "missing" in self.path else 200
        body = json.dumps(
            {
                "total": 1,
                "items": [{"document_id": 7, "document_name": "示例文档"}],
            }
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        """抑制默认的 stderr 日志。"""
        return


@pytest.fixture
def mock_per_doc() -> Iterator[str]:
    """启动 mock per_doc，返回其基地址。"""
    RECEIVED.clear()
    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


class TestParseCookieHeader:
    """Cookie 头解析。"""

    def test_parses_multiple_cookies(self) -> None:
        parsed = parse_cookie_header("per_doc_session=abc; per_doc_access=xyz")
        assert parsed == {"per_doc_session": "abc", "per_doc_access": "xyz"}

    def test_handles_empty_and_none(self) -> None:
        assert parse_cookie_header(None) == {}
        assert parse_cookie_header("") == {}

    def test_ignores_malformed_parts(self) -> None:
        parsed = parse_cookie_header("valid=1; malformed; =2; also_valid=3")
        assert parsed == {"valid": "1", "also_valid": "3"}

    def test_keeps_equals_inside_value(self) -> None:
        """Base64 签名里含 ``=``，不能被截断。"""
        parsed = parse_cookie_header("per_doc_session=abc==")
        assert parsed["per_doc_session"] == "abc=="


class TestCookieFiltering:
    """只透传白名单内的 Cookie。"""

    def test_only_whitelisted_cookies_are_forwarded(self) -> None:
        filtered = PerDocClient._filter_cookies(
            {
                "per_doc_session": "s",
                "per_doc_access": "a",
                "per_doc_csrf": "csrf",
                "analytics": "x",
            }
        )
        assert filtered == {"per_doc_session": "s", "per_doc_access": "a"}

    def test_empty_cookies_yield_empty_dict(self) -> None:
        assert PerDocClient._filter_cookies(None) == {}
        assert PerDocClient._filter_cookies({}) == {}


class TestIdentityPassThrough:
    """身份透传 —— agent 没有特权，可见性由 per_doc 判定（规则 A3 / A4）。"""

    def test_cookie_is_forwarded_to_upstream(self, mock_per_doc: str) -> None:
        client = PerDocClient(base_url=mock_per_doc)
        client.get_json(
            "/api/search",
            cookies={"per_doc_session": "user-session-token", "per_doc_csrf": "csrf"},
            params={"q": "测试"},
        )

        assert len(RECEIVED) == 1
        cookie_header = RECEIVED[0]["headers"].get("Cookie", "")
        assert "per_doc_session=user-session-token" in cookie_header
        # 非白名单 Cookie 不得透传
        assert "per_doc_csrf" not in cookie_header

    def test_guest_request_sends_no_cookie(self, mock_per_doc: str) -> None:
        client = PerDocClient(base_url=mock_per_doc)
        client.get_json("/api/search", params={"q": "测试"})

        assert "Cookie" not in RECEIVED[0]["headers"]

    def test_cookies_do_not_leak_between_requests(self, mock_per_doc: str) -> None:
        """不同用户的请求不能共享 Cookie —— 否则会跨用户串号。"""
        client = PerDocClient(base_url=mock_per_doc)

        client.get_json("/api/search", cookies={"per_doc_session": "user-a"})
        client.get_json("/api/search", cookies={"per_doc_session": "user-b"})
        client.get_json("/api/search")

        headers = [item["headers"].get("Cookie", "") for item in RECEIVED]
        assert "user-a" in headers[0]
        assert "user-b" in headers[1]
        assert "user-a" not in headers[1]
        assert "user-b" not in headers[2]


class TestErrorTranslation:
    """上游异常翻译。"""

    def test_connection_failure_is_translated(self) -> None:
        """连不上下游时抛 ``UpstreamError``，不暴露原始网络异常。"""
        client = PerDocClient(base_url="http://127.0.0.1:1", timeout=2)
        with pytest.raises(UpstreamError):
            client.get_json("/api/search", params={"q": "x"})

    def test_upstream_error_status_is_translated(self, mock_per_doc: str) -> None:
        client = PerDocClient(base_url=mock_per_doc)
        with pytest.raises(UpstreamError) as excinfo:
            client.get_json("/api/missing")
        assert "404" in str(excinfo.value)
