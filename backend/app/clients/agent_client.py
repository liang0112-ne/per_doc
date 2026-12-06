"""agent 服务 HTTP 客户端（per_doc → agent）。

**为什么要有这个客户端**：per_doc 前端**不直连** agent 服务。
agent 服务只监听内网、只信任来自 per_doc 的请求（规则 A5），
且它不参与 per_doc 的 session / CSRF 体系。中间这层代理是必需的。

**为什么客户端单独成模块**：HTTP 细节（超时、重试、鉴权头、SSE 解析）
不该渗透到 service 层。service 只说「帮我发这个请求」。

**为什么用 httpx 而不是 requests**：httpx 支持**流式**响应 ——
SSE 必须逐块透传，不能等全部收完再返回。requests 是「一次性读完」的。

**依赖方向**：本模块只依赖 ``httpx``，不认识业务模型。

**扩展点**：新增 agent 接口只需在本模块加一个方法，
service 层与路由层不用动。
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.config import settings
from app.core.exceptions import UpstreamError

logger = logging.getLogger(__name__)

# SSE 的结束标记
_SSE_DONE = "[DONE]"


class AgentClient:
    """agent 服务客户端。

    Attributes:
        base_url: agent 服务基地址。
        token: 服务间共享密钥。
        timeout: 单次请求超时（秒）。
    """

    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
        timeout: float | None = None,
    ) -> None:
        """初始化客户端。

        Args:
            base_url: agent 服务基地址；为空时取配置。
            token: 共享密钥；为空时取配置。
            timeout: 超时（秒）；为空时取配置。
        """
        self._base_url = (base_url or settings.agent_base_url).rstrip("/")
        self._token = token if token is not None else settings.agent_service_token
        self._timeout = timeout if timeout is not None else settings.agent_timeout

    @property
    def base_url(self) -> str:
        """agent 服务基地址。"""
        return self._base_url

    def _headers(self) -> dict[str, str]:
        """构造请求头（带共享密钥）。"""
        return {settings.agent_token_header_name: self._token}

    def list_agents(self) -> list[dict[str, Any]]:
        """列出可用智能体。

        Returns:
            智能体清单。

        Raises:
            UpstreamError: agent 服务不可用或返回异常。
        """
        payload = self._request_json("GET", "/agent/agents")
        if not isinstance(payload, list):
            raise UpstreamError("智能体清单格式异常")
        return payload

    def list_approvals(self, account: str) -> list[dict[str, Any]]:
        """列出某账号的待审批。

        Args:
            account: 调用者账号。

        Returns:
            待审批列表。

        Raises:
            UpstreamError: agent 服务不可用或返回异常。
        """
        payload = self._request_json("GET", "/agent/approvals", params={"account": account})
        if not isinstance(payload, list):
            raise UpstreamError("待审批列表格式异常")
        return payload

    def submit_approvals(
        self,
        *,
        conversation_id: str,
        account: str,
        decisions: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """提交审批决策。

        Args:
            conversation_id: 会话标识。
            account: 调用者账号。
            decisions: 决策列表。

        Returns:
            已决策的审批单列表。

        Raises:
            UpstreamError: agent 服务不可用或返回异常。
        """
        payload = self._request_json(
            "POST",
            "/agent/approvals",
            json_body={
                "conversation_id": conversation_id,
                "account": account,
                "decisions": decisions,
            },
        )
        if not isinstance(payload, list):
            raise UpstreamError("审批响应格式异常")
        return payload

    def list_conversations(
        self,
        account: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """列出某账号的会话。

        Args:
            account: 调用者账号。
            limit: 返回条数上限。

        Returns:
            会话列表。

        Raises:
            UpstreamError: agent 服务不可用或返回异常。
        """
        payload = self._request_json(
            "GET",
            "/agent/conversations",
            params={"account": account, "limit": limit},
        )
        if not isinstance(payload, list):
            raise UpstreamError("会话列表格式异常")
        return [item for item in payload if isinstance(item, dict)]

    def get_conversation_messages(
        self,
        conversation_id: str,
        account: str,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """取某个会话的消息历史。

        Args:
            conversation_id: 会话标识。
            account: 调用者账号。
            limit: 返回条数上限。

        Returns:
            消息列表。

        Raises:
            UpstreamError: agent 服务不可用或返回异常。
        """
        payload = self._request_json(
            "GET",
            f"/agent/conversations/{conversation_id}/messages",
            params={"account": account, "limit": limit},
        )
        if not isinstance(payload, list):
            raise UpstreamError("会话消息格式异常")
        return [item for item in payload if isinstance(item, dict)]

    def delete_conversation(self, conversation_id: str, account: str) -> dict[str, Any]:
        """删除某个会话。

        Args:
            conversation_id: 会话标识。
            account: 调用者账号。

        Returns:
            删除结果。

        Raises:
            UpstreamError: agent 服务不可用或返回异常。
        """
        payload = self._request_json(
            "DELETE",
            f"/agent/conversations/{conversation_id}",
            params={"account": account},
        )
        if not isinstance(payload, dict):
            raise UpstreamError("会话删除响应格式异常")
        return payload

    def list_skills(self) -> list[dict[str, Any]]:
        """列出 agent 磁盘上的 Skill。

        Returns:
            Skill 清单（名称 + 描述 + scope）。

        Raises:
            UpstreamError: agent 服务不可用或返回异常。
        """
        payload = self._request_json("GET", "/agent/skills")
        if not isinstance(payload, dict):
            raise UpstreamError("Skill 清单格式异常")
        items = payload.get("skills")
        if not isinstance(items, list):
            raise UpstreamError("Skill 清单格式异常")
        return [item for item in items if isinstance(item, dict)]

    def install_skill(
        self,
        *,
        url: str,
        scope: str = "common",
        replace: bool = False,
    ) -> dict[str, Any]:
        """从 URL 安装一个 Skill。

        **为什么落在 agent 侧**：落盘要写 agent 的 ``skills/`` 目录，
        且校验要用 agent 侧的 ``ast_guard`` —— 同一套白名单，不两处各写一份。

        Args:
            url: 下载地址。
            scope: 安装到的 scope。
            replace: 是否覆盖同名 Skill。

        Returns:
            安装结果字典（含 ``success`` / ``message`` / ``issues``）。

        Raises:
            UpstreamError: agent 服务不可达或返回异常。
        """
        payload = self._request_json(
            "POST",
            "/agent/skills/install",
            json_body={"url": url, "scope": scope, "replace": replace},
        )
        if not isinstance(payload, dict):
            raise UpstreamError("Skill 安装响应格式异常")
        return payload

    def validate_skill(self, *, url: str) -> dict[str, Any]:
        """只校验不上传（预览用）。

        Args:
            url: 下载地址。

        Returns:
            校验结果字典。

        Raises:
            UpstreamError: agent 服务不可达或返回异常。
        """
        payload = self._request_json(
            "POST",
            "/agent/skills/validate",
            json_body={"url": url},
        )
        if not isinstance(payload, dict):
            raise UpstreamError("Skill 校验响应格式异常")
        return payload

    def notify_skill_changed(self, account: str) -> bool:
        """通知 agent 侧：某账号的用户 Skill 变了。

        **为什么需要**：agent 侧对用户 Skill 有 TTL 缓存。
        没有这条通知，用户写完 Skill 后要等 TTL 过期（最多 30 秒）
        才能在对话里用上它。

        **失败不影响主流程**：Skill 的写操作已经落库了，
        通知失败只意味着「生效稍慢」，不是「写失败」。

        Args:
            account: 账号。

        Returns:
            是否通知成功。
        """
        try:
            self._request_json(
                "POST",
                "/agent/skills/notify",
                json_body={"account": account},
            )
        except UpstreamError:
            logger.warning("通知 agent 用户 skill 变更失败（缓存将靠 TTL 自然过期）")
            return False
        return True

    def delete_skill(self, name: str) -> bool:
        """让 agent 侧删除磁盘上的 Skill 目录。

        **失败不抛错**：调用方把「记录已删、文件待下次启动对齐」
        当作可接受的结果 —— 磁盘清理不该阻断数据库侧的删除。

        Args:
            name: Skill 名。

        Returns:
            是否删除成功。
        """
        try:
            self._request_json("DELETE", f"/agent/skills/{name}")
        except UpstreamError:
            logger.warning("删除 agent 磁盘 skill 失败 (name=%s)", name)
            return False
        return True

    def notify_index_changed(self, document_ids: list[int]) -> bool:
        """通知 agent 服务：这些文档的内容变了，需要重建索引。

        **失败不影响主流程**：索引是派生数据，能自愈重建。
        通知只是「更快一致」的优化，不是正确性依赖。

        Args:
            document_ids: 变更的文档 id 列表。

        Returns:
            是否通知成功。
        """
        if not document_ids:
            return True
        try:
            self._request_json(
                "POST",
                "/agent/index/changed",
                json_body={"document_ids": list(document_ids)},
            )
        except UpstreamError:
            logger.warning("通知 agent 重建索引失败（索引将靠轮询自愈）")
            return False
        return True

    async def stream_chat(
        self,
        *,
        conversation_id: str,
        message: str,
        account: str,
        agent: str | None = None,
        space: str | None = None,
        write_mode: str | None = None,
        cookies: dict[str, str] | None = None,
    ) -> AsyncIterator[bytes]:
        """发起流式对话，透传 SSE 字节流。

        Args:
            conversation_id: 会话标识。
            message: 用户提问。
            account: 调用者账号。
            agent: 智能体名。
            space: 限定的文档库标识。
            write_mode: 单次请求的写模式覆盖。
            cookies: **调用者的 Cookie** —— agent 侧要靠它调 per_doc
                判定「这个用户能看到哪些文档库」。不透传的话，
                agent 侧的可见库白名单恒为空 → 检索永远无结果。

        Yields:
            SSE 字节块。

        Raises:
            UpstreamError: agent 服务不可用或返回异常。
        """
        body: dict[str, Any] = {
            "conversation_id": conversation_id,
            "message": message,
            "account": account,
        }
        if agent:
            body["agent"] = agent
        if space:
            body["space"] = space
        if write_mode:
            body["write_mode"] = write_mode

        headers = self._headers()
        if cookies:
            headers["Cookie"] = _cookie_header(cookies)

        try:
            async with (
                httpx.AsyncClient(timeout=self._timeout) as client,
                client.stream(
                    "POST",
                    f"{self._base_url}/agent/chat",
                    headers=headers,
                    json=body,
                ) as response,
            ):
                if response.status_code >= 400:
                    detail = await response.aread()
                    raise UpstreamError(_upstream_message(response.status_code, detail))
                async for chunk in response.aiter_bytes():
                    yield chunk
        except httpx.HTTPError as exc:
            logger.warning("调用 agent 服务失败：%s", type(exc).__name__)
            raise UpstreamError("智能体服务暂时不可用") from exc

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        """发起一次 JSON 请求。

        Args:
            method: HTTP 方法。
            path: 路径（相对基地址）。
            params: 查询参数。
            json_body: JSON 请求体。

        Returns:
            解析后的 JSON。

        Raises:
            UpstreamError: 请求失败或响应不是合法 JSON。
        """
        try:
            with httpx.Client(timeout=self._timeout) as client:
                response = client.request(
                    method,
                    f"{self._base_url}{path}",
                    headers=self._headers(),
                    params=params,
                    json=json_body,
                )
        except httpx.HTTPError as exc:
            logger.warning("调用 agent 服务失败：%s", type(exc).__name__)
            raise UpstreamError("智能体服务暂时不可用") from exc

        if response.status_code >= 400:
            raise UpstreamError(_upstream_message(response.status_code, response.content))

        try:
            return response.json()
        except (ValueError, json.JSONDecodeError) as exc:
            raise UpstreamError("智能体服务返回了无法解析的响应") from exc


def _cookie_header(cookies: dict[str, str]) -> str:
    """把 Cookie 字典拼成 ``Cookie`` 请求头。

    **为什么需要**：agent 侧要调 per_doc 的 ``/api/spaces`` 来判定
    「这个用户能看到哪些文档库」，而那个接口靠 **Cookie** 识别身份。
    不透传 Cookie，agent 侧的可见库白名单恒为空 —— 检索永远无结果。

    **为什么要过滤**：只转发**非空且不含分隔符**的键值。
    Cookie 头是按 ``;`` 分隔的，值里出现 ``;`` 或换行就能**注入额外的 Cookie**
    或破坏请求头结构。

    Args:
        cookies: Cookie 字典。

    Returns:
        ``Cookie`` 头的值；无可用项时返回空串。
    """
    parts: list[str] = []
    for name, value in cookies.items():
        clean_name = str(name or "").strip()
        clean_value = str(value or "").strip()
        if not clean_name or not clean_value:
            continue
        if any(char in clean_name + clean_value for char in (";", "\r", "\n", ",")):
            logger.warning("跳过含非法字符的 Cookie：%s", clean_name)
            continue
        parts.append(f"{clean_name}={clean_value}")
    return "; ".join(parts)


def _upstream_message(status_code: int, detail: bytes) -> str:
    """把上游错误翻译成对用户可读的提示。

    Args:
        status_code: 上游状态码。
        detail: 上游响应体。

    Returns:
        中文提示。

    Note:
        **不透传上游的原始错误体** —— 那可能含内部路径与堆栈。
    """
    if status_code == 401:
        return "智能体服务鉴权失败，请检查服务间密钥配置"
    if status_code == 404:
        return "智能体接口不存在"
    if status_code >= 500:
        return "智能体服务暂时不可用"
    return "智能体请求被拒绝"


__all__ = ["AgentClient"]
