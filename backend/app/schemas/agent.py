"""智能体内部通道的数据契约。

**为什么单独成文件**：这是 per_doc 与 agent 服务之间的**跨进程契约**，
两端各有一份实现（agent 侧 ``app/llm/usage.py`` 产出，
per_doc 侧本模块校验）。契约变更需同步两侧，因此独立成文件更醒目。

**与用户侧 schema 的区别**：本模块的契约**不面向前端**，
字段命名与 per_doc 内部风格一致（``input_tokens`` 等），
而不是前端友好的驼峰转换 —— 少一层转换，少一处可能出错的地方。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class AgentUsageReport(BaseModel):
    """agent 服务上报的 token 用量。

    Attributes:
        conversation_id: 会话标识。
        agent: 智能体名（如 ``kb_qa``）。
        model: 模型名。
        provider: 模型厂商 / provider 名。
        input_tokens: 输入（提示词）token 数。
        output_tokens: 输出（模型生成）token 数。
        total_tokens: 总 token 数。
        estimated: 是否含估算值。True 表示端点未返回 usage，
            数字是估算的 —— **不应与精确值混算统计**。
        round_count: 本轮的模型调用次数。
        account: 发起对话的账号（用于审计追溯）。
    """

    conversation_id: str = Field(default="", max_length=128, description="会话标识")
    agent: str = Field(default="", max_length=64, description="智能体名")
    model: str = Field(default="", max_length=128, description="模型名")
    provider: str = Field(default="", max_length=64, description="模型 provider")
    input_tokens: int = Field(default=0, ge=0, le=10_000_000, description="输入 token 数")
    output_tokens: int = Field(default=0, ge=0, le=10_000_000, description="输出 token 数")
    total_tokens: int = Field(default=0, ge=0, le=20_000_000, description="总 token 数")
    estimated: bool = Field(default=False, description="是否含估算值")
    round_count: int = Field(default=0, ge=0, le=1000, description="模型调用次数")
    account: str = Field(default="", max_length=51, description="发起对话的账号")

    def to_detail(self) -> str:
        """转成写入 ``md_logs.detail`` 的 JSON 字符串。

        用 ``ensure_ascii=False`` 让中文在数据库里可读 ——
        后台审计界面直接展示 ``detail``，转义后的 ``\\uXXXX`` 没人愿意看。
        """
        import json

        return json.dumps(
            {
                "conversation_id": self.conversation_id,
                "agent": self.agent,
                "model": self.model,
                "provider": self.provider,
                "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "total_tokens": self.total_tokens,
                "estimated": self.estimated,
                "round_count": self.round_count,
                "account": self.account,
            },
            ensure_ascii=False,
        )


class AgentUsageReportOut(BaseModel):
    """用量上报的响应。

    Attributes:
        success: 是否已记录。
        log_id: 写入的日志 id；未写入时为 ``None``。
    """

    success: bool = Field(description="是否已记录")
    log_id: int | None = Field(default=None, description="写入的日志 id")


__all__ = ["AgentUsageReport", "AgentUsageReportOut"]
