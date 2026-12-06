"""LangChain ChatModel 工厂：把模型档案变成可用的 ChatModel。

**规则 A12**：模型配置的唯一权威源是 per_doc 数据库。
本模块**不读环境变量**取 ``base_url`` / ``api_key`` / ``model`` ——
档案由 ``app.config`` 从 per_doc 拉取后注入。

**为什么用 ``ChatOpenAI`` 而不是自研 HTTP 客户端**：
M1 的 ``ModelClient`` 是「极简 OpenAI 兼容调用器」，
它能对话但**不会工具调用** —— 而工具调用是智能体的核心能力。
LangChain 的 ``ChatOpenAI`` 实现了完整的 OpenAI 兼容协议
（含 ``tools`` / ``tool_choice``），是接入任意兼容端点的最短路径。

**降级链**：默认档案不可用时，依次尝试档案集合里的下一个。
这让「主模型挂了」不至于让整个智能体不可用。

**Key 的处理**：明文 Key 只在内存中短暂持有（规则 A13）——
构造 ``ChatOpenAI`` 时传入，不落盘、不进日志。
``safe_repr`` 之外不打印档案内容。
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.language_models import BaseChatModel

from app.core.exceptions import ModelError
from app.llm.profiles import ModelProfile, ProfileSet

logger = logging.getLogger(__name__)


def build_chat_model(profile: ModelProfile) -> BaseChatModel:
    """按档案构造 ChatModel。

    **为什么不设全局环境变量**：LangChain 的 ``ChatOpenAI`` 默认会读
    ``OPENAI_API_KEY`` / ``OPENAI_BASE_URL`` 环境变量。
    显式传全部参数能确保「只用档案里的值」——
    否则开发机上恰好设了环境变量，行为就会与配置不一致（规则 A12 的回归风险）。

    Args:
        profile: 模型档案。

    Returns:
        ChatModel 实例。

    Raises:
        ModelError: 档案不可用或构造失败。
    """
    if not profile.base_url or not profile.model:
        raise ModelError("模型档案缺少端点地址或模型名")
    if not profile.api_key:
        raise ModelError("模型档案尚未配置 API Key")

    try:
        from langchain_openai import ChatOpenAI
    except ImportError as exc:  # pragma: no cover - 依赖缺失时的明确提示
        raise ModelError(
            "缺少 langchain-openai 依赖，请执行 pip install -e \".[agent]\""
        ) from exc

    try:
        return ChatOpenAI(
            model=profile.model,
            base_url=profile.base_url,
            api_key=profile.api_key,
            temperature=profile.temperature,
            max_tokens=profile.max_tokens,
            timeout=profile.timeout,
        )
    except Exception as exc:  # noqa: BLE001 - 统一翻译成业务异常
        logger.warning("构造模型实例失败：%s", type(exc).__name__)
        raise ModelError(f"模型实例构造失败：{type(exc).__name__}") from exc


def build_with_fallback(profiles: ProfileSet) -> BaseChatModel:
    """按降级链构造模型实例。

    **降级是「构造期」而非「调用期」**：档案的可用性由配置决定
    （端点、模型名、Key 齐备且启用），不需要试调用就能判断。
    真正的「端点挂了」发生在调用期，由调用方决定是否重试。

    Args:
        profiles: 档案集合。

    Returns:
        ChatModel 实例。

    Raises:
        ModelError: 没有可用档案。
    """
    for profile in profiles.usable():
        try:
            return build_chat_model(profile)
        except ModelError:
            logger.warning("档案 %s 不可用，尝试下一个", profile.id)
            continue
    raise ModelError(
        "尚未配置可用的模型档案：请在后台「智能体管理 → 模型档案」中添加并启用"
    )


def model_settings(profile: ModelProfile) -> dict[str, Any]:
    """取模型的调用参数。

    **为什么不直接把参数硬编码进 ``ChatOpenAI``**：部分端点不认某些参数
    （如 ``max_tokens`` 在某些兼容实现里会报错）。这里把它抽出来，
    便于按端点能力调整。

    Args:
        profile: 模型档案。

    Returns:
        参数字典。
    """
    settings: dict[str, Any] = {"temperature": profile.temperature}
    if profile.max_tokens > 0:
        settings["max_tokens"] = profile.max_tokens
    return settings


__all__ = ["build_chat_model", "build_with_fallback", "model_settings"]
