"""内部通道鉴权：agent 服务 → per_doc 的写入授权。

**为什么需要独立的通道**：agent 服务要往 per_doc 写 token 用量记录，
但它**不是浏览器**，没有用户的 session Cookie，也不能走 CSRF 流程
（CSRF 的前提是「浏览器自动带 Cookie」）。

因此这里用**共享密钥**（与 agent 侧 ``AGENT_SERVICE_TOKEN`` 同一份）：
请求头带 ``X-Agent-Token``，值与配置一致才放行。

**与 agent 侧鉴权对称**：agent 服务用同一个机制校验来自 per_doc 的请求
（见 ``agent/app/core/auth.py``）—— 两侧同一套约定，便于排查。

**fail-closed**：密钥为空时**拒绝一切请求**。
「忘了配密钥」不应等于「放行写入审计表」。

**恒定时间比较**：用 ``secrets.compare_digest`` 避免时序侧信道泄露密钥。

**范围限定**：本模块只授权「内部回写」这一类操作。
per_doc 的**用户侧**接口（``/api/*``）一律走 session / CSRF，
绝不放宽到「有共享密钥就能调」—— 那会让密钥等价于万能后门。
"""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, Header

from app.core.config import settings
from app.core.exceptions import AuthError


def verify_agent_token(
    token: Annotated[str | None, Header(alias="X-Agent-Token")] = None,
) -> str:
    """校验内部通道的共享密钥。

    作为 FastAPI 依赖使用：``Depends(verify_agent_token)``。

    Args:
        token: 请求头 ``X-Agent-Token`` 的值；未传时为 ``None``。

    Returns:
        通过校验时返回该 token。

    Raises:
        AuthError: 密钥缺失、配置为空或与配置不匹配。
    """
    expected = settings.agent_service_token
    if not expected:
        raise AuthError("内部通道密钥未配置，拒绝处理智能体回写请求")

    if not token or not secrets.compare_digest(token, expected):
        raise AuthError("内部通道鉴权失败：共享密钥无效")

    return token


AgentChannelAuth = Depends(verify_agent_token)


__all__ = ["AgentChannelAuth", "verify_agent_token"]
