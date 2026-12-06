"""服务间鉴权：共享密钥校验。

agent 服务**不暴露公网**，只信任来自 per_doc 后端的请求（规则 A5）。鉴权方式
是共享密钥（``AGENT_SERVICE_TOKEN``）：请求头带 ``X-Agent-Token``，值与配置一致
才放行。

设计要点：
    - 使用 ``secrets.compare_digest`` 做**恒定时间比较**，避免时序侧信道泄露密钥
    - 密钥为空时**拒绝一切业务请求**（fail-closed）——
      「忘了配密钥」不应等于「放行所有人」
    - 校验失败统一抛 ``AuthError``，不区分「没传」与「传错」，避免探测
    - 健康检查等公开端点不参与校验（由路由层决定是否挂 ``Depends``）

「请求来源校验」的定位：真正的网络层隔离靠**只监听本机/内网地址**；
共享密钥是第二道防线，防的是「同机其他进程误打」。
"""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, Header

from app.core.config import settings
from app.core.exceptions import AuthError


def verify_service_token(
    token: Annotated[str | None, Header(alias="X-Agent-Token")] = None,
) -> str:
    """校验服务间共享密钥。

    作为 FastAPI 依赖使用：``Depends(verify_service_token)``。

    Args:
        token: 请求头 ``X-Agent-Token`` 的值；未传时为 ``None``。

    Returns:
        通过校验时返回该 token（供调用方记录调用来源标识）。

    Raises:
        AuthError: 密钥缺失、配置为空或与配置不匹配。
    """
    expected = settings.service_token
    if not expected:
        # fail-closed：未配置密钥时不放行任何请求
        raise AuthError("服务间共享密钥未配置，agent 服务拒绝处理请求")

    if not token or not secrets.compare_digest(token, expected):
        raise AuthError("服务间鉴权失败：共享密钥无效")

    return token


ServiceAuth = Depends(verify_service_token)
