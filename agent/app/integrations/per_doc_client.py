"""agent → per_doc 的 HTTP 客户端。

**核心职责：身份透传（规则 A3 / A4）**。

agent 服务**不直连** per_doc 数据库 —— 它对文档库没有自己的权限模型，
擅自连库就等于绕过了 per_doc 的可见性与权限判定。因此：

    调用者（浏览器）的 session Cookie 被原样透传给 per_doc，
    per_doc 按「这是那个用户在请求」来判定可见性。

这带来一个重要性质：**agent 没有特权**。
    智能体能读到的文档，用户自己就能读到；
    智能体读不到的文档，模型也不会「通过 agent」读到。

实现要点：
    - Cookie 只在**单次请求内**透传，不落盘、不进日志、不缓存
    - 每个请求带独立的 ``httpx.Client``（或复用长连接池），
      绝不在客户端实例上保存 Cookie —— 否则会跨用户串号
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx

from app.core.config import settings
from app.core.exceptions import UpstreamError

logger = logging.getLogger(__name__)

# 透传请求时保留的 Cookie 名单。
# 只透传会话与访问凭据两类 —— 不透传 CSRF token、偏好设置等无关 Cookie，
# 避免把无关状态带到上游，也避免 Cookie 头无限膨胀。
FORWARDED_COOKIE_NAMES = ("per_doc_session", "per_doc_access")


class PerDocClient:
    """per_doc 后端的 HTTP 客户端。

    每次调用都通过 :meth:`session` 上下文管理器绑定调用者的 Cookie，
    保证不同请求之间**不共享**身份状态。
    """

    def __init__(
        self,
        base_url: str | None = None,
        timeout: int | None = None,
        *,
        with_service_token: bool = False,
    ) -> None:
        """初始化客户端。

        Args:
            base_url: per_doc 基地址；不传则取配置。
            timeout: 单次请求超时（秒）；不传则取配置。
            with_service_token: 是否附带服务间共享密钥。
                **只有内部通道调用需要开**（如配置拉取）——
                用户侧调用走的是「代理层转发的调用者身份」，
                带上服务密钥反而会让 per_doc 把 agent 当成特权来源。
        """
        self._base_url = (base_url or settings.per_doc_base_url).rstrip("/")
        self._timeout = timeout or settings.per_doc_timeout
        self._with_service_token = with_service_token

    def with_timeout(self, timeout: int) -> PerDocClient:
        """派生一个带不同超时的客户端。

        **为什么需要**：内部通道的调用（拉配置、查索引状态）应该**快速失败** ——
        它们在关键路径上（配置拉取决定模型能不能用）。
        用默认的 30 秒超时时，per_doc 不可达会让每个请求都卡 30 秒。
        索引同步这种后台任务则可以用长超时。

        Args:
            timeout: 新的超时（秒）。

        Returns:
            新客户端实例。
        """
        return PerDocClient(
            base_url=self._base_url,
            timeout=timeout,
            with_service_token=self._with_service_token,
        )

    @property
    def base_url(self) -> str:
        """per_doc 基地址。"""
        return self._base_url

    @contextmanager
    def session(self, cookies: dict[str, str] | None = None) -> Iterator[httpx.Client]:
        """创建一个绑定了调用者身份的客户端会话。

        Args:
            cookies: 调用者的 Cookie 字典（通常是浏览器传来的 ``Cookie`` 头解析结果）。
                为空表示游客访问。

        Yields:
            配置好 base_url / 超时 / Cookie 的 ``httpx.Client``。

        注意：
            Cookie 只存在于这个 with 块内，退出即丢弃 —— 不落盘、不缓存。
        """
        headers = {"Accept": "application/json"}
        if self._with_service_token:
            # 内部通道鉴权：共享密钥（规则 A5）
            headers[settings.token_header_name] = settings.service_token
        client = httpx.Client(
            base_url=self._base_url,
            timeout=self._timeout,
            headers=headers,
            cookies=self._filter_cookies(cookies),
            follow_redirects=False,
        )
        try:
            yield client
        finally:
            client.close()

    def request(
        self,
        method: str,
        path: str,
        cookies: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        """发起一次请求并返回响应。

        不抛异常 —— 由调用方按状态码决定如何处理（404 与 500 的语义不同）。
        网络层异常会翻译成 ``UpstreamError``。

        Args:
            method: HTTP 方法。
            path: 请求路径（以 ``/`` 开头）。
            cookies: 调用者的 Cookie。
            **kwargs: 透传给 httpx 的其他参数（``params`` / ``json`` 等）。

        Returns:
            httpx 响应对象。

        Raises:
            UpstreamError: 网络层失败（连接拒绝、超时等）。
        """
        try:
            with self.session(cookies) as client:
                return client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            # 不把异常原文返回给客户端 —— 它含上游地址与内部细节
            logger.warning("调用 per_doc 失败 %s %s：%s", method, path, type(exc).__name__)
            raise UpstreamError(f"无法访问文档服务：{type(exc).__name__}") from exc

    def get_json(
        self,
        path: str,
        cookies: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """GET 并解析 JSON 响应。

        Args:
            path: 请求路径。
            cookies: 调用者的 Cookie。
            params: 查询参数。

        Returns:
            解析后的 JSON 数据。

        Raises:
            UpstreamError: 网络失败或上游返回非 2xx。
        """
        response = self.request("GET", path, cookies=cookies, params=params)
        return self._parse(response, path)

    def post_json(
        self,
        path: str,
        cookies: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        """POST 并解析 JSON 响应。

        Args:
            path: 请求路径。
            cookies: 调用者的 Cookie。
            json_body: 请求体。

        Returns:
            解析后的 JSON 数据。

        Raises:
            UpstreamError: 网络失败或上游返回非 2xx。
        """
        response = self.request("POST", path, cookies=cookies, json=json_body)
        return self._parse(response, path)

    def _parse(self, response: httpx.Response, path: str) -> Any:
        """解析响应体；非 2xx 时抛 ``UpstreamError``。"""
        if response.status_code >= 400:
            logger.warning("per_doc 返回异常状态 %s %s", response.status_code, path)
            raise UpstreamError(f"文档服务返回错误（HTTP {response.status_code}）")
        try:
            return response.json()
        except ValueError as exc:
            raise UpstreamError("文档服务返回了无法解析的内容") from exc

    @staticmethod
    def _filter_cookies(cookies: dict[str, str] | None) -> dict[str, str]:
        """只保留需要透传的 Cookie。

        白名单而非黑名单：新增 Cookie 时不会意外把无关状态带出去。
        """
        if not cookies:
            return {}
        return {name: cookies[name] for name in FORWARDED_COOKIE_NAMES if name in cookies}


def parse_cookie_header(raw: str | None) -> dict[str, str]:
    """把 ``Cookie`` 请求头解析成字典。

    Args:
        raw: 形如 ``a=1; b=2`` 的原始 Cookie 头。

    Returns:
        Cookie 名字到值的映射；无内容时返回空字典。
    """
    if not raw:
        return {}
    result: dict[str, str] = {}
    for part in raw.split(";"):
        name, separator, value = part.strip().partition("=")
        if separator and name:
            result[name] = value
    return result
