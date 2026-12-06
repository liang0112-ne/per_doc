"""一次性配置脚本：把 SiliconFlow 写入智能体配置（模型档案 + 检索分组）。

**为什么需要这个脚本**：模型配置的权威源是数据库（规则 A12），
而数据库里的值只能通过 service 层写入（带校验、脱敏、加密）。
脚本直接调 service —— 与后台「智能体管理」页走的是同一条路径，
所以「脚本配出来的」与「页面上配出来的」完全等价。

用法::

    cd backend
    python -m scripts.setup_siliconflow --key sk-xxx

    # 或从环境变量读（推荐，避免 Key 落进 shell 历史）
    SILICONFLOW_API_KEY=sk-xxx python -m scripts.setup_siliconflow
"""

from __future__ import annotations

import argparse
import os
import sys

from sqlalchemy.orm import Session

from app.db.session import session_scope
from app.services import agent_settings_service

# SiliconFlow 的端点与默认模型
SILICONFLOW_BASE_URL = "https://api.siliconflow.cn/v1"
SILICONFLOW_CHAT_MODEL = "deepseek-ai/DeepSeek-V4-Flash"
SILICONFLOW_EMBEDDING_MODEL = "BAAI/bge-m3"

# 档案标识（固定，便于脚本重复执行时更新而非新增）
PROFILE_ID = "siliconflow-deepseek-v4-flash"
# 档案展示名
PROFILE_NAME = "SiliconFlow DeepSeek-V4-Flash"


def _resolve_profile_id(db: Session) -> str:
    """确定要写入的档案标识。

    **为什么不能直接用固定 id 新增**：service 层禁止「用不存在的 id 新建」
    （避免拼错的 id 静默变成新增一条档案）。因此这里先查一次：
    已有同 id 的档案就更新它，没有则让 service 按名称生成一个新 id。

    Args:
        db: 数据库会话。

    Returns:
        要写入的档案标识。
    """
    profiles = agent_settings_service.list_profiles(db)
    for item in profiles:
        if item.get("id") == PROFILE_ID:
            return PROFILE_ID
    for item in profiles:
        if item.get("name") == PROFILE_NAME:
            return str(item.get("id"))
    return PROFILE_ID


def _build_parser() -> argparse.ArgumentParser:
    """构造命令行参数解析器。"""
    parser = argparse.ArgumentParser(description="配置 SiliconFlow 模型档案与检索嵌入")
    parser.add_argument(
        "--key",
        default=os.environ.get("SILICONFLOW_API_KEY", ""),
        help="SiliconFlow API Key（默认取环境变量 SILICONFLOW_API_KEY）",
    )
    parser.add_argument("--base-url", default=SILICONFLOW_BASE_URL, help="端点基地址")
    parser.add_argument("--model", default=SILICONFLOW_CHAT_MODEL, help="对话模型名")
    parser.add_argument("--embedding-model", default=SILICONFLOW_EMBEDDING_MODEL, help="嵌入模型名")
    parser.add_argument(
        "--no-embedding",
        action="store_true",
        help="只配模型档案，不改检索分组",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """执行配置。

    Args:
        argv: 命令行参数；``None`` 时取 ``sys.argv[1:]``。

    Returns:
        进程退出码。
    """
    args = _build_parser().parse_args(argv)
    api_key = args.key.strip()
    if not api_key:
        print("缺少 API Key：请用 --key 传入或设置 SILICONFLOW_API_KEY 环境变量", file=sys.stderr)
        return 2

    with session_scope() as db:
        profile_id = _resolve_profile_id(db)
        payload: dict[str, object] = {
            "name": PROFILE_NAME,
            "base_url": args.base_url.rstrip("/"),
            "api_key": api_key,
            "model": args.model,
            "provider": "openai_compat",
            "temperature": 0.3,
            "max_tokens": 4096,
            "timeout": 120,
            "supports_tools": True,
            "is_default": True,
            "is_active": True,
        }
        # 已存在的档案才带 id（service 层禁止用不存在的 id 新建）
        if profile_id in {str(item.get("id")) for item in agent_settings_service.list_profiles(db)}:
            payload["id"] = profile_id
        result = agent_settings_service.upsert_profile(db, payload)
        print(f"模型档案已保存：{result['name']}（id={result['id']}，Key={result['api_key_masked']}）")

        if not args.no_embedding:
            agent_settings_service.update_group_values(
                db,
                agent_settings_service.GROUP_RETRIEVAL,
                {
                    "enable_vector": True,
                    "embedding_provider": "openai_compat",
                    "embedding_model": args.embedding_model,
                    "embedding_base_url": args.base_url.rstrip("/"),
                    "embedding_api_key": api_key,
                    "chunk_size": 600,
                    "chunk_overlap": 100,
                    "top_k": 8,
                },
            )
            print(f"检索分组已配置：嵌入走 {args.embedding_model}（Key 已加密存储）")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
