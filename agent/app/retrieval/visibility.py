"""可见文档库的解析：把「调用者能看到哪些库」算出来。

**为什么这是 agent 侧的必需品**（而不是 per_doc 侧的事）：
M2 的检索走的是**内部通道** ``/api/internal/agent/index/chunks`` ——
那条通道只按服务密钥鉴权，不做逐用户过滤（它是给 agent 服务的
「高效索引查询」，不是给终端用户的接口）。

因此「用户看不到的文档会不会被检索出来」这个问题，
**必须由 agent 侧回答**。做法就是：**先算出调用者可见的库 id 集合，
再把它作为过滤条件传给检索层**。

**为什么不在 agent 侧重写一遍权限判定**：那会变成第二套权限口径，
且必然与 per_doc 侧漂移。正确做法是**复用 per_doc 侧的判定** ——
调用 ``GET /api/spaces``（用户接口，按 Cookie 过滤），
拿到的就是权威的可见集合。

**安全默认**：拿不到可见集合时**返回空集**（检索无结果），
而不是「不限制」。这是「白名单」而不是「黑名单」：
拿不到权限信息时应当**什么都看不到**。
"""

from __future__ import annotations

import logging
from typing import Any

from app.integrations.per_doc_client import PerDocClient

logger = logging.getLogger(__name__)

# per_doc 侧的用户接口（按 Cookie 过滤可见性）
SPACES_PATH = "/api/spaces"

# 可见库缓存的条数上限（防止一次拉回几千个库）
MAX_SPACES = 500


def resolve_visible_space_ids(
    client: PerDocClient,
    cookies: dict[str, str] | None = None,
) -> list[int]:
    """解析调用者可见的文档库 id 列表。

    **为什么永远不返回 ``None``**：本函数是「可见性收口」的入口，
    它的语义是**白名单** —— 拿不到权限信息就当什么都看不到（空列表）。
    如果允许返回 ``None``（「不限制」），调用方一个疏忽就会变成
    「不限制」—— 那是黑名单语义，与安全默认相反。

    真的需要「不限制」时（内部自愈任务等无用户上下文的场景），
    应当**显式**调用 per_doc 的其它接口，而不是给这个函数加特例。

    Args:
        client: per_doc 客户端。
        cookies: 调用者 Cookie。

    Returns:
        可见库 id 列表；拿不到时返回空列表（安全默认）。
    """
    try:
        payload = client.get_json(SPACES_PATH, cookies=cookies)
    except Exception:  # noqa: BLE001 - 拿不到权限信息就当什么都看不到
        logger.warning("解析可见文档库失败，本轮检索将不返回任何结果", exc_info=True)
        return []

    if not isinstance(payload, dict):
        return []

    items = payload.get("items")
    if not isinstance(items, list):
        return []

    space_ids: list[int] = []
    for item in items[:MAX_SPACES]:
        if not isinstance(item, dict):
            continue
        try:
            space_id = int(item.get("space_id", 0))
        except (TypeError, ValueError):
            continue
        if space_id > 0:
            space_ids.append(space_id)
    return space_ids


def resolve_visible_spaces(
    client: PerDocClient,
    cookies: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """解析调用者可见的文档库详情（含标识与名称）。

    **为什么两个函数而不是一个**：``get_document`` 工具需要**标识**
    （``identify``）来拼 URL，而检索过滤只需要 **id**。
    合成一个返回值会带上用不到的字段。

    Args:
        client: per_doc 客户端。
        cookies: 调用者 Cookie。

    Returns:
        可见库列表；拿不到时返回空列表。
    """
    try:
        payload = client.get_json(SPACES_PATH, cookies=cookies)
    except Exception:  # noqa: BLE001
        logger.warning("解析可见文档库详情失败", exc_info=True)
        return []

    if not isinstance(payload, dict):
        return []

    items = payload.get("items")
    if not isinstance(items, list):
        return []

    result: list[dict[str, Any]] = []
    for item in items[:MAX_SPACES]:
        if not isinstance(item, dict):
            continue
        result.append(
            {
                "space_id": item.get("space_id"),
                "identify": item.get("identify"),
                "space_name": item.get("space_name"),
                "doc_count": item.get("doc_count"),
            }
        )
    return result


__all__ = [
    "MAX_SPACES",
    "SPACES_PATH",
    "resolve_visible_space_ids",
    "resolve_visible_spaces",
]
