"""操作日志中间件的路径 → 操作名映射测试。

只测纯函数 ``resolve_action``，不依赖数据库与 HTTP。
"""

from __future__ import annotations

import pytest

from app.core.audit import resolve_action


class TestResolveAction:
    """操作名解析。"""

    @pytest.mark.parametrize(
        ("method", "path", "expected"),
        [
            ("POST", "/api/spaces", "文档库操作"),
            ("POST", "/api/spaces/demo/documents", "文档"),
            ("PUT", "/api/spaces/demo/documents/1", "更新·文档"),
            ("DELETE", "/api/spaces/demo/documents/1", "删除·文档"),
            ("POST", "/api/spaces/demo/documents/1/move", "移动文档"),
            ("POST", "/api/spaces/demo/documents/1/publish", "发布文档"),
            ("POST", "/api/spaces/demo/documents/1/open", "设置展开状态"),
            ("POST", "/api/spaces/demo/documents/1/history/2/restore", "恢复历史版本"),
            ("DELETE", "/api/spaces/demo/documents/1/history/2", "删除·历史版本"),
            ("POST", "/api/spaces/demo/attachments", "附件"),
            ("PUT", "/api/auth/password", "更新·修改密码"),
            ("POST", "/api/auth/register", "注册账号"),
            ("POST", "/api/admin/users", "管理用户"),
            ("PUT", "/api/admin/users/1/status", "更新·管理用户"),
            ("POST", "/api/admin/users/1/password/reset", "重置用户密码"),
            ("PUT", "/api/admin/options", "更新·修改配置"),
            ("DELETE", "/api/admin/spaces/3", "删除·管理文档库"),
            ("POST", "/api/admin/search-index/rebuild", "重建索引"),
            ("POST", "/api/attachments", "附件"),
            ("POST", "/api/render/preview", "渲染预览"),
        ],
    )
    def test_resolve_action(self, method: str, path: str, expected: str) -> None:
        """各类路径解析出预期操作名。"""
        assert resolve_action(method, path) == expected

    def test_fallback_for_unknown_path(self) -> None:
        """未知路径回落到通用操作名。"""
        assert resolve_action("POST", "/api/whatever") == "写入数据"
