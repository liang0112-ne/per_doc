"""检索可见性边界的测试（**安全关键**）。

**为什么这组测试最重要**：切片检索走的是**内部通道**
（只按服务密钥鉴权，不做逐用户过滤）。如果 agent 侧忘了把
「调用者可见的库」传下去，用户就能检索到不该看到的文档内容。

因此这里测三件事：

1. 可见库解析：拿不到就返回**空集**（白名单），不是「不限制」
2. ``search_chunks`` 一定带着 ``space_ids`` 过滤
3. ``get_document`` 拒绝读**不可见库**的文档
"""

from __future__ import annotations

import json
from typing import Any

from app.retrieval.visibility import resolve_visible_space_ids, resolve_visible_spaces
from app.tools.per_doc_tools import build_get_document_tool, build_search_tool


class FakeClient:
    """假 per_doc 客户端。

    Attributes:
        spaces: 可见库响应。
        calls: 记录每次调用。
    """

    def __init__(self, spaces: Any = None, *, fail: bool = False) -> None:
        """初始化假客户端。

        Args:
            spaces: ``/api/spaces`` 的响应；``None`` 表示调用失败。
            fail: 是否让调用抛错。
        """
        self.spaces = spaces if spaces is not None else {"items": []}
        self.fail = fail
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get_json(
        self,
        path: str,
        cookies: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """模拟 GET。

        Args:
            path: 请求路径。
            cookies: Cookie。
            params: 查询参数。

        Returns:
            响应。

        Raises:
            RuntimeError: 构造时指定了失败。
        """
        self.calls.append((path, dict(cookies or {})))
        if self.fail:
            raise RuntimeError("per_doc 不可达")
        if path.endswith("/spaces"):
            return self.spaces
        return {"document_id": 1, "document_name": "x", "markdown": "正文"}


def _payload(*space_ids: int) -> dict[str, Any]:
    """造一个可见库响应。

    Args:
        *space_ids: 库 id。

    Returns:
        响应字典。
    """
    return {
        "items": [
            {"space_id": space_id, "identify": f"sp{space_id}", "space_name": f"库{space_id}"}
            for space_id in space_ids
        ]
    }


class TestResolveVisibleSpaces:
    """可见库解析。"""

    def test_parses_ids(self) -> None:
        """能解析出库 id。"""
        client = FakeClient(_payload(3, 7))
        assert resolve_visible_space_ids(client) == [3, 7]

    def test_failure_returns_empty(self) -> None:
        """per_doc 不可达时返回空集（白名单，不是「不限制」）。"""
        client = FakeClient(fail=True)
        assert resolve_visible_space_ids(client) == []

    def test_malformed_returns_empty(self) -> None:
        """响应格式非法时返回空集。"""
        client = FakeClient("not-a-dict")
        assert resolve_visible_space_ids(client) == []

    def test_skips_invalid_ids(self) -> None:
        """非法 id 被跳过。"""
        client = FakeClient({"items": [{"space_id": "abc"}, {"space_id": 5}]})
        assert resolve_visible_space_ids(client) == [5]

    def test_returns_details(self) -> None:
        """详情含标识与名称。"""
        client = FakeClient(_payload(3))
        spaces = resolve_visible_spaces(client)
        assert spaces[0]["identify"] == "sp3"
        assert spaces[0]["space_name"] == "库3"

    def test_passes_cookies(self) -> None:
        """Cookie 被透传给 per_doc（身份判定靠它）。"""
        client = FakeClient(_payload(1))
        resolve_visible_space_ids(client, {"session": "abc"})
        assert client.calls[0][1] == {"session": "abc"}


class TestSearchVisibility:
    """检索的可见性过滤。"""

    def test_passes_space_ids_to_retrieval(self) -> None:
        """可见库 id 被传给检索层。"""
        captured: dict[str, Any] = {}

        class FakeRetrieval:
            """假检索服务。

            Attributes:
                captured: 捕获到的调用参数。
            """

            def search(self, query: str, **kwargs: Any) -> Any:
                """记录调用并返回空结果。

                Args:
                    query: 查询词。
                    **kwargs: 其它参数。

                Returns:
                    空结果。
                """
                captured.update(kwargs)
                captured["query"] = query
                return type(
                    "Result",
                    (),
                    {
                        "chunks": [],
                        "degraded": False,
                        "used_vector": False,
                        "used_keyword": True,
                    },
                )()

        client = FakeClient(_payload(3, 7))
        tool = build_search_tool(client, FakeRetrieval(), {"session": "x"})
        tool.invoke({"query": "超时"})

        assert captured["space_ids"] == [3, 7]

    def test_invisible_user_gets_empty_filter(self) -> None:
        """拿不到可见集合时传空列表 —— 检索不到任何东西。"""
        captured: dict[str, Any] = {}

        class FakeRetrieval:
            """假检索服务。

            Attributes:
                captured: 捕获到的调用参数。
            """

            def search(self, query: str, **kwargs: Any) -> Any:
                """记录调用并返回空结果。

                Args:
                    query: 查询词。
                    **kwargs: 其它参数。

                Returns:
                    空结果。
                """
                captured.update(kwargs)
                return type(
                    "Result",
                    (),
                    {
                        "chunks": [],
                        "degraded": False,
                        "used_vector": False,
                        "used_keyword": True,
                    },
                )()

        client = FakeClient(fail=True)
        tool = build_search_tool(client, FakeRetrieval(), {})
        tool.invoke({"query": "超时"})

        assert captured["space_ids"] == []


class TestGetDocumentVisibility:
    """取正文的可见性。"""

    def test_rejects_invisible_space(self) -> None:
        """不可见库被拒绝。"""
        client = FakeClient(_payload(3))
        tool = build_get_document_tool(client, {"session": "x"})
        payload = json.loads(tool.invoke({"space": "sp999", "document_id": 1}))
        assert payload["success"] is False
        assert "无权访问" in payload["error"]

    def test_allows_visible_space(self) -> None:
        """可见库允许读取。"""
        client = FakeClient(_payload(3))
        tool = build_get_document_tool(client, {"session": "x"})
        payload = json.loads(tool.invoke({"space": "sp3", "document_id": 1}))
        assert payload["success"] is True
        assert payload["markdown"] == "正文"

    def test_rejects_when_visibility_unavailable(self) -> None:
        """可见集合拿不到时一律拒绝（白名单）。"""
        client = FakeClient(fail=True)
        tool = build_get_document_tool(client, {})
        payload = json.loads(tool.invoke({"space": "sp3", "document_id": 1}))
        assert payload["success"] is False
