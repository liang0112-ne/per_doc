"""AG3 集成验证脚本：对真实 per_doc 后端验证身份透传。

    python -m scripts.check_per_doc --account agenttest --password 'xxx'

流程：登录拿 session Cookie → 用该 Cookie 调 per_doc API → 验证可见性。
脚本**不打印 Cookie 内容**。
"""

from __future__ import annotations

import argparse
import sys

import httpx

from app.core.config import settings
from app.integrations.per_doc_client import PerDocClient, parse_cookie_header


def parse_args() -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description="per_doc 身份透传自检")
    parser.add_argument("--account", required=True, help="测试账号")
    parser.add_argument("--password", required=True, help="测试密码")
    parser.add_argument("--keyword", default="文档", help="检索关键词")
    return parser.parse_args()


def main() -> int:
    """执行自检，返回进程退出码。"""
    args = parse_args()
    base_url = settings.per_doc_base_url
    print("=" * 60)
    print("per_doc 身份透传自检")
    print("=" * 60)
    print(f"上游地址 : {base_url}")
    print(f"账号     : {args.account}")
    print("-" * 60)

    # 1. 登录取 Cookie
    try:
        login = httpx.post(
            f"{base_url.rstrip('/')}/api/auth/login",
            json={"account": args.account, "password": args.password},
            timeout=10,
        )
    except httpx.HTTPError as exc:
        print(f"✗ 无法连接 per_doc：{type(exc).__name__}")
        return 1

    if login.status_code != 200:
        print(f"✗ 登录失败（HTTP {login.status_code}）")
        return 1

    cookie_header = login.headers.get("set-cookie", "")
    cookies = parse_cookie_header(cookie_header.split(";", 1)[0])
    if "per_doc_session" not in cookies:
        print("✗ 登录成功但未拿到会话 Cookie")
        return 1
    print("✓ 登录成功，已获取会话 Cookie")

    # 2. 带 Cookie 调 per_doc API，验证可见性透传
    client = PerDocClient(base_url=base_url)
    try:
        result = client.get_json(
            "/api/search",
            cookies=cookies,
            params={"q": args.keyword, "page_size": 3},
        )
    except Exception as exc:  # noqa: BLE001 - 自检脚本，兜底打印
        print(f"✗ 检索调用失败：{type(exc).__name__}")
        return 1

    total = result.get("total", 0) if isinstance(result, dict) else 0
    items = result.get("items", []) if isinstance(result, dict) else []
    print(f"✓ 检索成功：命中 {total} 条，返回 {len(items)} 条")
    for item in items[:3]:
        print(f"    - {item.get('document_name')}（库：{item.get('space_name')}）")

    # 3. 不带 Cookie 应被拒绝 —— 证明 agent 没有特权
    try:
        client.get_json("/api/search", params={"q": args.keyword})
        print("✗ 游客请求竟然成功了 —— 可见性判定失效")
        return 1
    except Exception:
        print("✓ 游客请求被拒绝 —— agent 没有特权，可见性由 per_doc 判定")

    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
