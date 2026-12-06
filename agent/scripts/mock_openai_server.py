"""OpenAI 兼容协议的 mock 端点（手工联调用）。

    python -m scripts.mock_openai_server 8999

测试套件有自带的 mock 实现（``tests/test_llm_integration.py``），
本脚本用于需要手动用 curl / 浏览器验证协议时的场景。

**支持流式**：请求带 ``stream: true`` 时返回 SSE 格式的增量响应 ——
图执行走的是 ``graph.stream``，底层一定要求流式，
只支持非流式的 mock 会让联调永远失败在这一步。
"""

from __future__ import annotations

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

# 模拟回复（逐字吐出，便于观察流式渲染效果）
MOCK_REPLY = "这是 mock 回复：我在检索文档库后找到了相关片段。"

# 每个增量的延迟（秒）—— 调小可加速联调
CHUNK_DELAY_SECONDS = 0.02


class Handler(BaseHTTPRequestHandler):
    """最小 OpenAI 兼容实现：只支持 ``/chat/completions``。"""

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        wants_stream = bool(payload.get("stream"))
        print(
            f"[mock] {self.path} model={payload.get('model')} stream={wants_stream}",
            flush=True,
        )

        if wants_stream:
            self._respond_stream()
        else:
            self._respond_once(payload)

    def _respond_once(self, payload: dict[str, Any]) -> None:
        """返回一次性完整响应。"""
        response: dict[str, Any] = {
            "id": "chatcmpl-mock-1",
            "object": "chat.completion",
            "created": 1700000000,
            "model": payload.get("model", "mock-model"),
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": MOCK_REPLY},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
        }
        body = json.dumps(response).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _respond_stream(self) -> None:
        """返回 SSE 格式的增量响应。

        协议要点：
        - ``data:`` 行承载 JSON chunk
        - 结尾发一个 ``finish_reason: "stop"`` 的 chunk
        - 再发 ``data: [DONE]`` 收尾
        """
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        for index, char in enumerate(MOCK_REPLY):
            chunk: dict[str, Any] = {
                "id": "chatcmpl-mock-1",
                "object": "chat.completion.chunk",
                "created": 1700000000,
                "model": "mock-model",
                "choices": [
                    {
                        "index": 0,
                        "delta": {"content": char},
                        "finish_reason": None,
                    }
                ],
            }
            self._write_sse(chunk)
            time.sleep(CHUNK_DELAY_SECONDS)
            if index > 100:
                break

        self._write_sse(
            {
                "id": "chatcmpl-mock-1",
                "object": "chat.completion.chunk",
                "created": 1700000000,
                "model": "mock-model",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
            }
        )
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def _write_sse(self, chunk: dict[str, Any]) -> None:
        """写出一帧 SSE。"""
        body = json.dumps(chunk, ensure_ascii=False).encode("utf-8")
        self.wfile.write(b"data: " + body + b"\n\n")
        self.wfile.flush()

    def log_message(self, format: str, *args: Any) -> None:
        """抑制默认的 stderr 日志。"""
        return


def main() -> int:
    """启动 mock 服务。"""
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8999
    print(f"mock OpenAI 端点已启动：http://127.0.0.1:{port}/v1")
    print(f"用法：AGENT_LLM_BASE_URL=http://127.0.0.1:{port}/v1 python -m scripts.check_llm")
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
