"""智能体配置（模型档案 + 其它分组）的数据契约。

请求与响应分离（见 ``backend/rules/backend.mdc`` §4）：

- 请求：``AgentProfileUpsert`` / ``AgentProfileTestRequest`` /
  ``AgentSettingsUpdate``
- 响应：``AgentProfileOut`` / ``AgentProfileListOut`` /
  ``AgentSettingsOut`` / ``AgentProfileTestOut``

**关于 API Key 的回传语义**（前端表单会用到）：

- ``api_key`` 为 ``None`` → 表示「不修改现有 Key」；
- ``api_key`` 以 ``****`` 开头 → 是脱敏值，同样表示「不修改」；
- 其它值 → 视为新 Key，服务端加密后覆盖。

这样前端可以在「加载档案 → 用户只改了模型名 → 保存」的场景下
原样回传脱敏值，而不会把脱敏串当成真 Key 存进去。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

# 脱敏值的固定前缀（与 app.core.secret._MASK_PREFIX 一致）
MASK_PREFIX = "****"

# 模型档案支持的提供方
PROVIDER_OPENAI_COMPAT = "openai_compat"
PROVIDER_OLLAMA = "ollama"
ALLOWED_PROVIDERS = (PROVIDER_OPENAI_COMPAT, PROVIDER_OLLAMA)


class AgentProfileUpsert(BaseModel):
    """模型档案保存请求（新增与更新共用）。

    Attributes:
        id: 档案标识；新增时留空则由服务端生成。
        name: 展示名。
        base_url: OpenAI 兼容端点基地址。
        api_key: API Key；``None`` 或脱敏值表示不修改。
        model: 模型名。
        provider: 提供方类型。
        temperature: 采样温度。
        max_tokens: 单次最大输出 token。
        timeout: 单次调用超时（秒）。
        supports_tools: 端点是否支持 tool calling。
        is_default: 是否为默认档案。
        is_active: 是否启用。
    """

    id: str | None = Field(default=None, max_length=100, description="档案标识")
    name: str = Field(min_length=1, max_length=100, description="展示名")
    base_url: str = Field(min_length=1, max_length=500, description="端点基地址")
    api_key: str | None = Field(default=None, max_length=500, description="API Key")
    model: str = Field(min_length=1, max_length=200, description="模型名")
    provider: str = Field(default=PROVIDER_OPENAI_COMPAT, description="提供方")
    temperature: float = Field(default=0.3, ge=0.0, le=2.0, description="采样温度")
    max_tokens: int = Field(default=4096, ge=1, le=1_000_000, description="最大输出 token")
    timeout: int = Field(default=60, ge=1, le=3600, description="单次调用超时（秒）")
    supports_tools: bool = Field(default=True, description="端点是否支持工具调用")
    is_default: bool = Field(default=False, description="是否为默认档案")
    is_active: bool = Field(default=True, description="是否启用")

    @field_validator("provider")
    @classmethod
    def _check_provider(cls, value: str) -> str:
        """提供方取值校验。"""
        if value not in ALLOWED_PROVIDERS:
            raise ValueError(f"提供方只能是 {list(ALLOWED_PROVIDERS)} 之一")
        return value

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, value: str) -> str:
        """端点地址必须是 http/https 绝对地址。"""
        trimmed = value.strip()
        if not trimmed.startswith(("http://", "https://")):
            raise ValueError("端点地址必须以 http:// 或 https:// 开头")
        return trimmed.rstrip("/")

    @field_validator("name", "model")
    @classmethod
    def _strip(cls, value: str) -> str:
        """去掉首尾空白，避免「名称 + 空格」这类脏数据。"""
        return value.strip()


class AgentProfileOut(BaseModel):
    """模型档案响应（Key 已脱敏）。

    Attributes:
        id: 档案标识。
        name: 展示名。
        base_url: 端点基地址。
        api_key_masked: 脱敏后的 API Key（``****abcd``）；未设置时为空串。
        model: 模型名。
        provider: 提供方。
        temperature: 采样温度。
        max_tokens: 最大输出 token。
        timeout: 单次调用超时（秒）。
        supports_tools: 端点是否支持工具调用。
        is_default: 是否为默认档案。
        is_active: 是否启用。
        has_api_key: 是否已配置 API Key。
    """

    id: str
    name: str
    base_url: str
    api_key_masked: str = Field(default="", description="脱敏后的 API Key")
    model: str
    provider: str = PROVIDER_OPENAI_COMPAT
    temperature: float = 0.3
    max_tokens: int = 4096
    timeout: int = 60
    supports_tools: bool = True
    is_default: bool = False
    is_active: bool = True
    has_api_key: bool = Field(default=False, description="是否已配置 API Key")


class AgentProfileListOut(BaseModel):
    """模型档案列表响应。"""

    items: list[AgentProfileOut] = Field(default_factory=list)


class AgentProfileTestRequest(BaseModel):
    """模型档案连通性测试请求。

    Attributes:
        profile: 待测试的档案；为空时测试「已保存的指定档案」。
    """

    profile: AgentProfileUpsert | None = Field(default=None, description="待测档案")


class AgentProfileTestOut(BaseModel):
    """连通性测试结果。

    Attributes:
        success: 是否连通。
        latency_ms: 往返耗时（毫秒）；失败时为 0。
        message: 结果说明（失败时含服务端返回的错误摘要）。
        model: 端点回报的模型名。
    """

    success: bool = Field(default=False, description="是否连通")
    latency_ms: int = Field(default=0, description="往返耗时（毫秒）")
    message: str = Field(default="", description="结果说明")
    model: str = Field(default="", description="端点回报的模型名")


class AgentSettingsUpdate(BaseModel):
    """其它分组配置的保存请求。

    Attributes:
        group: 分组名（``retrieval`` / ``agent`` / ``memory`` / ``sandbox`` / ``web_search``）。
        values: 分组内的键值对；只接受该分组声明过的键。
    """

    group: str = Field(min_length=1, max_length=100, description="分组名")
    values: dict[str, Any] = Field(default_factory=dict, description="分组内的配置项")


class AgentSettingsOut(BaseModel):
    """分组配置响应。

    Attributes:
        group: 分组名。
        values: 分组内的键值对（机密字段已脱敏）。
    """

    group: str
    values: dict[str, Any] = Field(default_factory=dict)


class AgentSettingsGroupOut(BaseModel):
    """全部分组配置响应。

    Attributes:
        groups: 各分组的配置内容。
    """

    groups: dict[str, dict[str, Any]] = Field(default_factory=dict)


class AgentInternalConfigOut(BaseModel):
    """内部通道下发的智能体配置（agent 服务拉取）。

    Attributes:
        version: 配置版本号；内容变化即变化，agent 据此判断是否需要重建实例。
        model_profiles: 模型档案列表，**含明文 API Key**。
        retrieval: 检索配置。
        agent: 智能体运行配置。
        memory: 记忆配置。
        sandbox: 沙箱配置。
        web_search: 联网搜索配置。
    """

    model_config = ConfigDict(protected_namespaces=())

    version: str = Field(default="", description="配置版本号")
    model_profiles: list[dict[str, Any]] = Field(default_factory=list)
    retrieval: dict[str, Any] = Field(default_factory=dict)
    agent: dict[str, Any] = Field(default_factory=dict)
    memory: dict[str, Any] = Field(default_factory=dict)
    sandbox: dict[str, Any] = Field(default_factory=dict)
    web_search: dict[str, Any] = Field(default_factory=dict)


__all__ = [
    "AgentInternalConfigOut",
    "AgentProfileListOut",
    "AgentProfileOut",
    "AgentProfileTestOut",
    "AgentProfileTestRequest",
    "AgentProfileUpsert",
    "AgentSettingsGroupOut",
    "AgentSettingsOut",
    "AgentSettingsUpdate",
    "MASK_PREFIX",
]
