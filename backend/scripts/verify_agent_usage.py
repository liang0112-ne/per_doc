"""AG9 端到端验证脚本：agent → per_doc 真实 HTTP → md_logs 真实落库。

**为什么单独写脚本而不是测试**：这条链路跨**两个独立进程**
（agent 与 per_doc 各有自己的依赖与配置），pytest 跑在各自的进程里，
无法天然串起来。

**为什么 agent 侧走子进程**：两侧的 Python 包都叫 ``app``
（``per_doc/backend/app`` 与 ``per_doc/agent/app``）——
在同一个进程里 import 会互相覆盖，模块名冲突。
**这恰恰证明了两侧是真正独立的**（规则 A1）。
用子进程跑 agent 侧，既避免冲突，也更贴近真实的部署形态。

用法（需在 backend 目录下）：
    .venv\\Scripts\\python scripts\\verify_agent_usage.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
AGENT_ROOT = REPO_ROOT / "agent"

sys.path.insert(0, str(BACKEND_ROOT))

os.environ.setdefault("PER_DOC_DB_PATH", "./data/verify_agent_usage.db")
os.environ.setdefault("PER_DOC_SECRET_KEY", "verify-only-secret-key")
os.environ.setdefault("PER_DOC_REQUIRE_LOGIN", "false")

import uvicorn  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.db.session import SessionLocal  # noqa: E402
from app.main import app as per_doc_app  # noqa: E402
from app.models.log import Log  # noqa: E402

# 内部通道密钥 —— agent 与 per_doc 必须一致
TEST_TOKEN = "verify-agent-usage-token"  # noqa: S105 - 验证脚本的临时密钥，非生产凭据

# agent 侧要上报的载荷
AGENT_PAYLOAD = {
    "conversation_id": f"conv-{uuid.uuid4().hex[:8]}",
    "agent": "kb_qa",
    "model": "mock-model",
    "provider": "openai",
    "input_tokens": 1234,
    "output_tokens": 567,
    "total_tokens": 1801,
    "estimated": False,
    "round_count": 3,
    "account": "alice",
}

# agent 侧子进程脚本 —— 只做「上报」这一件事
AGENT_REPORTER_SNIPPET = """
import sys
from app.core.config import get_settings
from app.integrations.usage_reporter import UsageReporter
from app.llm.usage import TokenUsage
from app.llm.usage_tracker import UsageContext, report_usage

payload = __import__("json").loads(sys.argv[1])
get_settings.cache_clear()

usage = TokenUsage(
    input_tokens=payload["input_tokens"],
    output_tokens=payload["output_tokens"],
    total_tokens=payload["total_tokens"],
    estimated=payload["estimated"],
    round_count=payload["round_count"],
)
context = UsageContext(
    conversation_id=payload["conversation_id"],
    agent=payload["agent"],
    account=payload["account"],
    model=payload["model"],
    provider=payload["provider"],
)
ok = report_usage(usage, context, UsageReporter())
print("REPORT_OK" if ok else "REPORT_FAILED")
sys.exit(0 if ok else 1)
"""


def main() -> int:
    """跑一次端到端验证，返回退出码。"""
    os.environ["PER_DOC_AGENT_SERVICE_TOKEN"] = TEST_TOKEN

    # 配置是 lru_cache 的，进程内改过环境变量必须清缓存才能生效
    from app.core.config import get_settings

    get_settings.cache_clear()

    # 建表：用 Alembic 迁移（与正式部署同一路径，不走 create_all）
    from alembic import command
    from alembic.config import Config

    from app.core.config import BASE_DIR

    alembic_config = Config(str(BASE_DIR / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(BASE_DIR / "app" / "migrations"))
    command.upgrade(alembic_config, "head")

    config = uvicorn.Config(per_doc_app, host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = ""
    for _ in range(100):
        if server.started and server.servers:
            port = server.servers[0].sockets[0].getsockname()[1]
            base_url = f"http://127.0.0.1:{port}"
            break
        time.sleep(0.1)
    if not base_url:
        print("FAIL: per_doc 服务未能在 10 秒内启动")
        return 1

    print(f"per_doc 已启动：{base_url}")

    try:
        # 走 agent 自己的解释器与依赖（子进程，两侧包名不冲突）
        agent_python = AGENT_ROOT / ".venv" / "Scripts" / "python.exe"
        if not agent_python.exists():
            agent_python = AGENT_ROOT / ".venv" / "bin" / "python"

        env = {
            **os.environ,
            "AGENT_SERVICE_TOKEN": TEST_TOKEN,
            "AGENT_PER_DOC_BASE_URL": base_url,
            "AGENT_LLM_BASE_URL": "http://127.0.0.1:1",
            "AGENT_LLM_MODEL": "mock",
            "AGENT_LLM_API_KEY": "mock",
        }
        result = subprocess.run(  # noqa: S603 - 命令与参数均由本脚本构造，非外部输入
            [str(agent_python), "-c", AGENT_REPORTER_SNIPPET, json.dumps(AGENT_PAYLOAD)],
            cwd=str(AGENT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        print(f"agent 侧输出：{(result.stdout or '').strip()}")
        if result.returncode != 0:
            print(f"FAIL: agent 侧上报失败\n{(result.stderr or '')[-2000:]}")
            return 1
        print("PASS: 上报请求成功")

        # 回查数据库
        db = SessionLocal()
        try:
            log = db.scalar(select(Log).where(Log.action == "agent_chat").order_by(Log.log_id.desc()))
            if log is None:
                print("FAIL: md_logs 里没有 agent_chat 记录")
                return 1
            detail = json.loads(log.detail or "{}")
            print(f"PASS: md_logs 记录 log_id={log.log_id} username={log.username}")
            print(f"      detail = {json.dumps(detail, ensure_ascii=False)}")

            if detail.get("total_tokens") != AGENT_PAYLOAD["total_tokens"]:
                print("FAIL: token 数不一致")
                return 1
            if detail.get("estimated") is not False:
                print("FAIL: estimated 标记不一致")
                return 1
            if detail.get("account") != "alice":
                print("FAIL: account 不一致")
                return 1
            if detail.get("round_count") != 3:
                print("FAIL: round_count 不一致")
                return 1

            # 鉴权负例：不带密钥必须被拒
            import httpx

            response = httpx.post(
                f"{base_url}/api/internal/agent/usage",
                json=AGENT_PAYLOAD,
                timeout=10,
            )
            if response.status_code != 401:
                print(f"FAIL: 无密钥请求应被拒，实际 {response.status_code}")
                return 1
            print("PASS: 无密钥请求被拒（401）")

            # 负例：错误密钥也必须被拒
            response = httpx.post(
                f"{base_url}/api/internal/agent/usage",
                json=AGENT_PAYLOAD,
                headers={"X-Agent-Token": "wrong"},
                timeout=10,
            )
            if response.status_code != 401:
                print(f"FAIL: 错误密钥应被拒，实际 {response.status_code}")
                return 1
            print("PASS: 错误密钥被拒（401）")
        finally:
            db.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)

    print("\n全部通过：AG9 token 用量上报链路端到端可用")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
