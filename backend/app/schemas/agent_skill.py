"""Skill 管理的数据契约（请求 / 响应）。

**为什么单独一个文件**：Skill 有三组操作（CRUD / 安装 / 校验），
契约条目不少，塞进 ``agent_settings.py`` 会让那个文件变成杂物袋。

**请求与响应分离**（见 ``backend/rules/backend.mdc`` §4）：

- 请求：``AgentSkillUpsert`` / ``AgentSkillInstallRequest`` / ``AgentSkillValidateRequest``
- 响应：``AgentSkillOut`` / ``AgentSkillListOut`` / ``AgentSkillInstallOut`` / ``AgentSkillValidateOut``
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class AgentSkillUpsert(BaseModel):
    """用户私有 Skill 的保存请求。

    Attributes:
        name: Skill 名（小写字母 / 数字 / 连字符）。
        description: 描述（模型判断相关性的唯一依据）。
        body: ``SKILL.md`` 正文（不含 frontmatter）。
        allowed_tools: 声明允许使用的工具名。
        version: 版本号。
    """

    name: str = Field(min_length=1, max_length=64, description="Skill 名")
    description: str = Field(default="", max_length=1024, description="描述")
    body: str = Field(default="", max_length=100_000, description="SKILL.md 正文")
    allowed_tools: list[str] = Field(default_factory=list, description="工具白名单")
    version: str = Field(default="1.0.0", max_length=50, description="版本号")


class AgentSkillOut(BaseModel):
    """Skill 响应。

    Attributes:
        name: Skill 名。
        description: 描述。
        version: 版本号。
        scope: 可见范围。
        source: 来源（``builtin`` / ``market`` / ``user``）。
        source_url: 市场下载来源。
        allowed_tools: 工具白名单。
        is_user: 是否为用户私有。
        has_body: 是否有正文（公共 Skill 的正文在磁盘上，库里没有）。
        body: 正文；仅详情接口返回。
    """

    name: str
    description: str = ""
    version: str = "1.0.0"
    scope: str = "common"
    source: str = "builtin"
    source_url: str = ""
    allowed_tools: list[str] = Field(default_factory=list)
    is_user: bool = False
    has_body: bool = False
    body: str = ""


class AgentSkillListOut(BaseModel):
    """Skill 列表响应。

    Attributes:
        items: Skill 列表。
    """

    items: list[AgentSkillOut] = Field(default_factory=list)


class AgentSkillInstallRequest(BaseModel):
    """市场安装请求。

    Attributes:
        url: 下载地址（http/https）。
        scope: 安装到的 scope（``common`` 或智能体名）。
        replace: 目标已存在时是否覆盖。
    """

    url: str = Field(min_length=1, max_length=1000, description="下载地址")
    scope: str = Field(default="common", max_length=64, description="安装到的 scope")
    replace: bool = Field(default=False, description="是否覆盖同名 Skill")


class AgentSkillInstallOut(BaseModel):
    """市场安装结果。

    Attributes:
        success: 是否成功。
        name: 安装的 Skill 名。
        scope: 安装到的 scope。
        message: 面向人的说明。
        issues: 问题列表（校验失败的原因）。
    """

    success: bool = False
    name: str = ""
    scope: str = ""
    message: str = ""
    issues: list[dict[str, str]] = Field(default_factory=list)


class AgentSkillValidateRequest(BaseModel):
    """只校验不上传的请求。

    Attributes:
        url: 下载地址。
    """

    url: str = Field(min_length=1, max_length=1000, description="下载地址")


class AgentSkillValidateOut(BaseModel):
    """校验结果。

    Attributes:
        ok: 是否通过校验。
        name: Skill 名。
        description: 描述。
        allowed_tools: 工具白名单。
        file_count: 文件数。
        issues: 问题列表。
    """

    ok: bool = False
    name: str = ""
    description: str = ""
    allowed_tools: list[str] = Field(default_factory=list)
    file_count: int = 0
    issues: list[dict[str, str]] = Field(default_factory=list)


class AgentInternalSkillsRequest(BaseModel):
    """内部通道拉取用户私有 Skill 的请求。

    Attributes:
        account: 账号 —— agent 侧从 per_doc 认定的调用者透传而来。
    """

    account: str = Field(default="guest", min_length=1, max_length=100)


class AgentInternalSkillsOut(BaseModel):
    """内部通道下发的用户私有 Skill。

    Attributes:
        skills: Skill 列表（含正文与工具白名单）。
    """

    skills: list[dict[str, object]] = Field(default_factory=list)


__all__ = [
    "AgentInternalSkillsOut",
    "AgentInternalSkillsRequest",
    "AgentSkillInstallOut",
    "AgentSkillInstallRequest",
    "AgentSkillListOut",
    "AgentSkillOut",
    "AgentSkillUpsert",
    "AgentSkillValidateOut",
    "AgentSkillValidateRequest",
]
