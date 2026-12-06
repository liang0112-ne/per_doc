"""模型档案的数据结构与档案集合管理。

**规则 A12：模型配置的唯一权威源是 per_doc 数据库**。
因此本模块**不从环境变量读取** ``base_url`` / ``api_key`` / ``model`` ——
档案由 ``app.config`` 从 per_doc 拉取后注入。

档案是**列表**而不是单个配置，理由（见 ``AGENT_REBUILD_PLAN.md`` §5.3）：

- 不同任务用不同模型（问答用便宜模型，文档加工用强模型）；
- 主档案不可用时自动降级到下一个。

**降级链的顺序**：默认档案优先，其余按「启用 + 档案 id 序」排列。
这样「谁是默认」这件事只有一个答案（配置必须能唯一确定行为）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelProfile:
    """一个模型档案（对应后台管理页的一行）。

    Attributes:
        id: 档案标识。
        name: 展示名。
        base_url: OpenAI 兼容端点基地址。
        api_key: 明文 API Key —— 只在内存中短暂持有，不落盘、不进日志（规则 A13）。
        model: 模型名。
        provider: 提供方（``openai_compat`` / ``ollama``）。
        temperature: 采样温度。
        max_tokens: 单次最大输出 token。
        timeout: 单次调用超时（秒）。
        supports_tools: 端点是否支持 tool calling。
        is_default: 是否为默认档案。
        is_active: 是否启用。
    """

    id: str
    name: str
    base_url: str
    api_key: str
    model: str
    provider: str = "openai_compat"
    temperature: float = 0.3
    max_tokens: int = 4096
    timeout: int = 60
    supports_tools: bool = True
    is_default: bool = False
    is_active: bool = True

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ModelProfile:
        """从内部通道下发的字典构造档案。

        缺失字段一律用保守默认值 —— 配置是外部输入，不能假设它完整。

        Args:
            payload: 档案字典。

        Returns:
            模型档案实例。
        """
        return cls(
            id=str(payload.get("id", "")),
            name=str(payload.get("name", "")),
            base_url=str(payload.get("base_url", "")).rstrip("/"),
            api_key=str(payload.get("api_key", "")),
            model=str(payload.get("model", "")),
            provider=str(payload.get("provider", "openai_compat")),
            temperature=float(payload.get("temperature", 0.3)),
            max_tokens=int(payload.get("max_tokens", 4096)),
            timeout=int(payload.get("timeout", 60)),
            supports_tools=bool(payload.get("supports_tools", True)),
            is_default=bool(payload.get("is_default", False)),
            is_active=bool(payload.get("is_active", True)),
        )

    def is_usable(self) -> bool:
        """档案是否可用（启用 + 端点与模型名齐备）。"""
        return bool(self.is_active and self.base_url and self.model and self.api_key)

    def safe_repr(self) -> str:
        """不泄露 Key 的字符串表示（供日志使用）。"""
        return f"ModelProfile(id={self.id!r}, model={self.model!r}, provider={self.provider!r})"


@dataclass
class ProfileSet:
    """档案集合：提供默认档案与降级链。

    Attributes:
        version: 配置版本号；用于判断是否需要重建模型实例。
        profiles: 全部档案（按降级优先级排列）。
    """

    version: str = ""
    profiles: list[ModelProfile] = field(default_factory=list)

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> ProfileSet:
        """从内部通道的配置快照构造档案集合。

        Args:
            payload: 配置快照（含 ``version`` 与 ``model_profiles``）。

        Returns:
            档案集合；档案按「默认优先」排序。
        """
        raw = payload.get("model_profiles", [])
        profiles = [
            ModelProfile.from_dict(item)
            for item in raw
            if isinstance(item, dict) and item.get("id")
        ]
        profiles.sort(key=lambda item: (not item.is_default, item.id))
        return cls(version=str(payload.get("version", "")), profiles=profiles)

    def usable(self) -> list[ModelProfile]:
        """返回可用档案（按降级优先级）。"""
        return [item for item in self.profiles if item.is_usable()]

    def default(self) -> ModelProfile | None:
        """返回默认档案；没有可用档案时返回 ``None``。"""
        usable = self.usable()
        if not usable:
            return None
        for item in usable:
            if item.is_default:
                return item
        return usable[0]

    def by_id(self, profile_id: str) -> ModelProfile | None:
        """按 id 查找档案。"""
        for item in self.profiles:
            if item.id == profile_id:
                return item
        return None

    def is_empty(self) -> bool:
        """集合里是否没有可用档案。"""
        return not self.usable()


__all__ = ["ModelProfile", "ProfileSet"]
