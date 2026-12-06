"""端到端验收脚本：文档录入 → 切片入库 → 检索 → 两个智能体问答。

**这不是单元测试**，而是一次真实的「全链路走查」：
每个环节都打真实的 HTTP 接口，验证跨进程协作（per_doc ↔ agent）
与外部依赖（SiliconFlow）是否真的通了。

用法::

    cd backend
    python -m scripts.e2e_check --admin admin --password admin123

    # 只跑部分环节
    python -m scripts.e2e_check --only ingest,search
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any

import httpx

# 服务地址
BASE_URL = "http://127.0.0.1:8281"
AGENT_URL = "http://127.0.0.1:8382"

# 验收用的示例文档
SAMPLE_DOC = {
    "title": "per_doc 验收示例文档",
    "content": """# per_doc 智能体验收

## 概述
per_doc 是一个轻量级文件管理系统，包含文档管理后端与智能体服务两大部分。
后端负责文档录入、切片、检索索引；智能体服务负责基于检索结果的问答与写操作。

## 切片策略
默认切片长度为 600 字符，重叠 100 字符。切片按标题结构优先切分，
没有标题结构时退回到固定长度切分。

## 检索
检索采用混合召回：FTS5 关键词召回与向量语义召回分别取 top_k 条，
再用 RRF（Reciprocal Rank Fusion）融合排序，RRF 常数取 60。

## 智能体
kb_qa 智能体只读，负责基于检索结果回答问题并给出引用。
doc_curation 智能体可写，负责新建、追加、更新文档，默认走人工审批。

## 部署
统一使用 per_doc/.venv 虚拟环境与 per_doc/.env 环境配置，
start.sh 一键拉起后端、智能体与前端三个服务。
""",
}

# 检索测试用的查询
SEARCH_QUERY = "per_doc 的切片策略和 RRF 常数分别是什么"

# 问答测试用的问题
KB_QA_QUESTION = "根据文档，per_doc 的检索是怎么做的？切片长度和 RRF 常数分别是多少？"
CURATION_QUESTION = "请在验收文档库中新建一篇名为《智能体验收补充说明》的文档，内容写明：本轮验收覆盖文档录入、切片入库、检索与两个智能体问答四个环节。"


# --------------------------------------------------------------------------
# 结果收集
# --------------------------------------------------------------------------
class Report:
    """验收结果收集器。"""

    def __init__(self) -> None:
        self.checks: list[tuple[bool, str, str]] = []

    def check(self, ok: bool, name: str, detail: str = "") -> bool:
        """记录一条检查结果。

        Args:
            ok: 是否通过。
            name: 检查项名称。
            detail: 补充说明。

        Returns:
            ``ok`` 原样返回，方便链式使用。
        """
        self.checks.append((ok, name, detail))
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] {name}" + (f" — {detail}" if detail else ""))
        return ok

    @property
    def failed(self) -> list[tuple[bool, str, str]]:
        """返回失败的检查项。"""
        return [item for item in self.checks if not item[0]]

    def summary(self) -> int:
        """打印汇总并返回失败数。"""
        total = len(self.checks)
        failed = len(self.failed)
        print()
        print("=" * 66)
        if failed == 0:
            print(f" 全部通过：{total}/{total}")
        else:
            print(f" 通过 {total - failed}/{total}，失败 {failed} 项：")
            for _, name, detail in self.failed:
                print(f"   - {name}" + (f"（{detail}）" if detail else ""))
        print("=" * 66)
        return failed


# --------------------------------------------------------------------------
# 会话工具
# --------------------------------------------------------------------------
class Session:
    """带 Cookie 与 CSRF 的 HTTP 会话封装。"""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self.client = httpx.Client(base_url=base_url, timeout=60.0)
        self.csrf: str = ""

    def refresh_csrf(self) -> str:
        """取一次 CSRF Token。"""
        resp = self.client.get("/api/auth/csrf")
        resp.raise_for_status()
        self.csrf = str(resp.json().get("csrf_token", ""))
        return self.csrf

    def post(self, path: str, payload: dict[str, Any] | None = None, **kw: Any) -> httpx.Response:
        """发起 POST（自动带上 CSRF 头）。"""
        headers = kw.pop("headers", {})
        headers.setdefault("X-CSRF-Token", self.csrf)
        return self.client.post(path, json=payload, headers=headers, **kw)

    def put(self, path: str, payload: dict[str, Any] | None = None, **kw: Any) -> httpx.Response:
        """发起 PUT（自动带上 CSRF 头）。"""
        headers = kw.pop("headers", {})
        headers.setdefault("X-CSRF-Token", self.csrf)
        return self.client.put(path, json=payload, headers=headers, **kw)


def sse_events(text: str) -> list[dict[str, Any]]:
    """解析 SSE 文本，返回事件字典列表。

    Args:
        text: SSE 响应原文。

    Returns:
        事件列表；每项含 ``event`` 与 ``data``。
    """
    events: list[dict[str, Any]] = []
    event_name = "message"
    data_lines: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
        elif line == "":
            if data_lines:
                raw_data = "\n".join(data_lines)
                try:
                    payload: Any = json.loads(raw_data)
                except json.JSONDecodeError:
                    payload = raw_data
                events.append({"event": event_name, "data": payload})
            event_name = "message"
            data_lines = []
    if data_lines:
        raw_data = "\n".join(data_lines)
        try:
            payload = json.loads(raw_data)
        except json.JSONDecodeError:
            payload = raw_data
        events.append({"event": event_name, "data": payload})
    return events


# --------------------------------------------------------------------------
# 环节 1：文档录入
# --------------------------------------------------------------------------
def step_login(session: Session, account: str, password: str, report: Report) -> bool:
    """登录并取 CSRF Token。

    Args:
        session: 会话对象。
        account: 账号。
        password: 密码。
        report: 结果收集器。

    Returns:
        是否登录成功。
    """
    print("\n[1/6] 登录与鉴权")
    session.refresh_csrf()
    resp = session.post("/api/auth/login", {"account": account, "password": password})
    if not report.check(
        resp.status_code == 200,
        "登录成功",
        f"HTTP {resp.status_code} {resp.text[:120]}",
    ):
        return False
    me = session.client.get("/api/auth/me")
    report.check(me.status_code == 200, "会话可用（/api/auth/me）")
    session.refresh_csrf()
    return True


def step_ingest(session: Session, report: Report) -> str | None:
    """录入文档并返回文档库标识。

    Args:
        session: 会话对象。
        report: 结果收集器。

    Returns:
        文档库标识；失败时返回 ``None``。
    """
    print("\n[2/6] 文档录入（文档库 + 文档）")
    key = "e2e-acceptance"
    resp = session.post(
        "/api/spaces",
        {
            "space_name": "智能体验收库",
            "identify": key,
            "description": "端到端验收用文档库",
            "is_private": 0,
        },
    )
    if resp.status_code not in (200, 201) and resp.status_code != 409:
        report.check(False, "创建文档库", f"HTTP {resp.status_code} {resp.text[:160]}")
        return None
    report.check(True, "创建文档库", f"key={key}")

    resp = session.post(
        f"/api/spaces/{key}/documents",
        {
            "document_name": SAMPLE_DOC["title"],
            "markdown": SAMPLE_DOC["content"],
            "parent_id": 0,
        },
    )
    if resp.status_code not in (200, 201):
        report.check(False, "创建文档", f"HTTP {resp.status_code} {resp.text[:200]}")
        return None
    data = resp.json()
    document_id = str(data.get("document_id") or data.get("id") or "")
    report.check(bool(document_id), "创建文档", f"document_id={document_id}")
    return key


# --------------------------------------------------------------------------
# 环节 2：切片入库
# --------------------------------------------------------------------------
def step_index(key: str, report: Report, wait_seconds: int = 45) -> None:
    """等待切片入库并核对切片与向量。

    Args:
        key: 文档库标识。
        report: 结果收集器。
        wait_seconds: 最长等待秒数。
    """
    print("\n[3/6] 切片入库（md_agent_chunks / md_agent_embeddings）")
    import sqlite3
    from pathlib import Path

    db_file = Path(__file__).resolve().parents[2] / "data" / "per_doc.db"
    deadline = time.time() + wait_seconds
    chunk_count = 0
    embed_count = 0
    while time.time() < deadline:
        conn = sqlite3.connect(f"file:{db_file.as_posix()}?mode=ro", uri=True)
        try:
            chunk_count = conn.execute("select count(*) from md_agent_chunks").fetchone()[0]
            embed_count = conn.execute("select count(*) from md_agent_embeddings").fetchone()[0]
        finally:
            conn.close()
        if chunk_count > 0 and embed_count > 0:
            break
        time.sleep(3)

    report.check(chunk_count > 0, "切片已入库", f"md_agent_chunks={chunk_count}")
    report.check(embed_count > 0, "向量已入库", f"md_agent_embeddings={embed_count}")
    if chunk_count > 0:
        conn = sqlite3.connect(f"file:{db_file.as_posix()}?mode=ro", uri=True)
        try:
            rows = conn.execute(
                "select chunk_id, length(content), embedding_id from md_agent_chunks order by chunk_id limit 5"
            ).fetchall()
        except sqlite3.Error:
            rows = []
        finally:
            conn.close()
        for chunk_id, length, embedding_id in rows:
            print(f"      chunk #{chunk_id}: {length} 字, embedding={embedding_id}")
    _ = key


# --------------------------------------------------------------------------
# 环节 3：检索
# --------------------------------------------------------------------------
def step_search(session: Session, key: str, report: Report) -> None:
    """测试关键词检索。

    Args:
        session: 会话对象。
        key: 文档库标识。
        report: 结果收集器。
    """
    print("\n[4/6] 检索测试")
    resp = session.client.get("/api/search", params={"q": SEARCH_QUERY, "space": key})
    if not report.check(
        resp.status_code == 200,
        "关键词检索接口可用",
        f"HTTP {resp.status_code} {resp.text[:160]}",
    ):
        return
    payload = resp.json()
    items = payload.get("items", []) if isinstance(payload, dict) else []
    report.check(len(items) > 0, "检索命中结果", f"命中 {len(items)} 条 / 共 {payload.get('total')}")
    for item in items[:3]:
        print(f"      · {item.get('document_name')}（库：{item.get('space_name')}）score={item.get('score')}")


# --------------------------------------------------------------------------
# 环节 4/5：两个智能体问答
# --------------------------------------------------------------------------
def step_list_agents(session: Session, report: Report) -> list[str]:
    """列出可用智能体。

    Args:
        session: 会话对象。
        report: 结果收集器。

    Returns:
        智能体名列表。
    """
    print("\n[5/6] 智能体清单")
    resp = session.client.get("/api/agent/agents")
    if not report.check(
        resp.status_code == 200,
        "智能体清单可用",
        f"HTTP {resp.status_code} {resp.text[:160]}",
    ):
        return []
    payload = resp.json()
    agents = payload if isinstance(payload, list) else payload.get("agents", [])
    names = [str(item.get("name")) for item in agents if isinstance(item, dict)]
    for item in agents:
        if isinstance(item, dict):
            print(f"      · {item.get('name')} — {item.get('description', '')}（能力 {item.get('capabilities')}）")
    report.check("kb_qa" in names, "kb_qa 已注册")
    report.check("doc_curation" in names, "doc_curation 已注册")
    return names


def _run_chat(
    session: Session,
    *,
    agent: str,
    message: str,
    space: str,
    report: Report,
    timeout: float = 180.0,
) -> list[dict[str, Any]]:
    """发起一次 SSE 对话并收集事件。

    Args:
        session: 会话对象。
        agent: 智能体名。
        message: 用户消息。
        space: 限定的文档库。
        report: 结果收集器。
        timeout: 超时秒数。

    Returns:
        SSE 事件列表。
    """
    conversation_id = f"e2e-{agent}-{int(time.time())}"
    started = time.time()
    with session.client.stream(
        "POST",
        "/api/agent/chat",
        json={
            "conversation_id": conversation_id,
            "message": message,
            "agent": agent,
            "space": space,
        },
        timeout=timeout,
    ) as resp:
        if resp.status_code != 200:
            report.check(False, f"{agent} 对话接口可用", f"HTTP {resp.status_code}")
            body = resp.read().decode("utf-8", "replace")
            print(f"      {body[:300]}")
            return []
        text = "".join(resp.iter_text())
    elapsed = int((time.time() - started) * 1000)
    events = sse_events(text)
    report.check(True, f"{agent} 对话返回 SSE", f"{len(events)} 个事件，耗时 {elapsed} ms")
    return events


def _summarize_events(events: list[dict[str, Any]], limit: int = 5) -> None:
    """打印事件摘要。

    Args:
        events: 事件列表。
        limit: 最多打印几条。
    """
    for item in events[:limit]:
        data = item.get("data")
        text = json.dumps(data, ensure_ascii=False) if not isinstance(data, str) else data
        print(f"      [{item.get('event')}] {text[:220]}")


def step_kb_qa(session: Session, key: str, report: Report) -> None:
    """kb_qa 智能体问答测试。

    Args:
        session: 会话对象。
        key: 文档库标识。
        report: 结果收集器。
    """
    print("\n[6/6] kb_qa 智能体问答")
    events = _run_chat(
        session,
        agent="kb_qa",
        message=KB_QA_QUESTION,
        space=key,
        report=report,
    )
    if not events:
        return
    kinds = [str(item.get("event")) for item in events]
    report.check(
        any(k in ("token", "message", "delta") for k in kinds),
        "收到文本增量事件",
        f"事件类型：{sorted(set(kinds))}",
    )
    report.check(
        any(k in ("citation", "citations", "sources") for k in kinds),
        "收到引用事件",
        f"事件类型：{sorted(set(kinds))}",
    )
    report.check(not any(k == "error" for k in kinds), "无错误事件")
    _summarize_events(events, limit=8)


def step_doc_curation(session: Session, key: str, report: Report) -> None:
    """doc_curation 智能体问答测试（含审批生命周期）。

    Args:
        session: 会话对象。
        key: 文档库标识。
        report: 结果收集器。
    """
    print("\n[附加] doc_curation 智能体问答（写操作 + 审批）")
    events = _run_chat(
        session,
        agent="doc_curation",
        message=CURATION_QUESTION,
        space=key,
        report=report,
    )
    if not events:
        return
    kinds = [str(item.get("event")) for item in events]
    report.check(not any(k == "error" for k in kinds), "无错误事件", f"事件类型：{sorted(set(kinds))}")
    has_approval = any(k == "approval_required" for k in kinds)
    report.check(has_approval, "触发了审批挂起", f"事件类型：{sorted(set(kinds))}")
    _summarize_events(events, limit=8)

    # 审批列表 + 批准
    resp = session.client.get("/api/agent/approvals")
    if resp.status_code == 200:
        pending = resp.json()
        print(f"      待审批数量：{len(pending)}")
        if pending:
            first = pending[0]
            request_id = str(first.get("request_id", ""))
            conversation_id = str(first.get("conversation_id") or "")
            print(
                f"      审批单 {request_id}：{first.get('tool')} —— "
                f"{first.get('preview') or first.get('description', '')}"
            )
            report.check(
                bool(conversation_id),
                "审批单带会话标识",
                f"conversation_id={conversation_id}",
            )
            decision = session.post(
                "/api/agent/approvals",
                {
                    "conversation_id": conversation_id,
                    "decisions": [{"request_id": request_id, "decision": "approve", "message": "验收批准"}],
                },
            )
            report.check(
                decision.status_code == 200,
                "审批提交成功",
                f"HTTP {decision.status_code} {decision.text[:200]}",
            )
            if decision.status_code == 200:
                _summarize_events(
                    [
                        {"event": "approval_result", "data": item}
                        for item in decision.json()
                    ],
                    limit=3,
                )
    else:
        report.check(False, "审批列表可用", f"HTTP {resp.status_code}")


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    """执行验收。

    Args:
        argv: 命令行参数。

    Returns:
        进程退出码（0 表示全部通过）。
    """
    parser = argparse.ArgumentParser(description="per_doc 端到端验收")
    parser.add_argument("--admin", default="admin", help="管理员账号")
    parser.add_argument("--password", default="admin123", help="管理员密码")
    parser.add_argument(
        "--only",
        default="",
        help="只跑指定环节（逗号分隔）：ingest,index,search,kbqa,curation",
    )
    args = parser.parse_args(argv)
    wanted = {item.strip() for item in args.only.split(",") if item.strip()}

    def want(name: str) -> bool:
        return not wanted or name in wanted

    print("=" * 66)
    print(" per_doc 端到端验收")
    print("=" * 66)

    # 服务探活
    try:
        httpx.get(f"{BASE_URL}/api/health", timeout=5).raise_for_status()
        httpx.get(f"{AGENT_URL}/health", timeout=5).raise_for_status()
    except httpx.HTTPError as exc:
        print(f"服务未就绪：{exc}")
        return 1

    report = Report()
    session = Session(BASE_URL)

    if not step_login(session, args.admin, args.password, report):
        return report.summary() or 1

    key = "e2e-acceptance"
    if want("ingest"):
        created = step_ingest(session, report)
        if created is None:
            return report.summary() or 1
        key = created

    if want("index"):
        step_index(key, report)

    if want("search"):
        step_search(session, key, report)

    if want("kbqa"):
        step_list_agents(session, report)
        step_kb_qa(session, key, report)

    if want("curation"):
        step_doc_curation(session, key, report)

    return report.summary()


if __name__ == "__main__":
    raise SystemExit(main())
