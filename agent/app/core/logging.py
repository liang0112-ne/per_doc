"""日志配置。

统一使用 ``logging`` 模块，禁止 ``print``。应用启动时调用 ``setup_logging``。

与 per_doc 后端的日志格式保持一致（同一套工程习惯），但 logger 名带
``agent`` 前缀，便于两个服务的日志在同一个输出流里区分。
"""

from __future__ import annotations

import logging
import sys

from app.core.config import settings

LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logging() -> None:
    """配置根 logger 与 uvicorn 日志格式。"""
    level = logging.DEBUG if settings.debug else logging.INFO

    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(logging.Formatter(fmt=LOG_FORMAT, datefmt=DATE_FORMAT))

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()
    root.addHandler(handler)

    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True


def get_logger(name: str) -> logging.Logger:
    """返回带 ``agent.`` 前缀的 logger。

    前缀用于区分两个服务的同名模块（如 ``agent.app.core.config`` 与
    per_doc 的 ``app.core.config``），避免日志混淆。
    """
    if name.startswith("agent."):
        return logging.getLogger(name)
    return logging.getLogger(f"agent.{name}")
