"""后台管理与系统配置模块的数据契约。

请求与响应分离（见 ``backend/rules/backend.mdc`` §4）：
- 请求：``AdminUserCreate`` / ``AdminUserStatusUpdate`` / ``AdminPasswordReset`` /
  ``AdminOptionsUpdate``
- 响应：``AdminStatsOut`` / ``AdminUserListOut`` / ``AdminSpaceListOut`` /
  ``AdminLogListOut`` / ``AdminOptionOut`` / ``PublicOptionsOut``
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.identity import is_valid_account, is_valid_email


class AdminUserCreate(BaseModel):
    """后台新建用户请求。"""

    account: str = Field(min_length=3, max_length=51, description="登录名")
    password: str = Field(min_length=8, max_length=64, description="明文密码")
    email: str | None = Field(default=None, max_length=100, description="邮箱")
    real_name: str = Field(default="", max_length=255, description="昵称")

    @field_validator("account")
    @classmethod
    def _check_account(cls, value: str) -> str:
        """账号格式校验。"""
        if not is_valid_account(value):
            raise ValueError("账号格式不正确")
        return value

    @field_validator("email")
    @classmethod
    def _check_email(cls, value: str | None) -> str | None:
        """邮箱格式校验；未填时跳过。"""
        if value is None or value == "":
            return None
        if not is_valid_email(value):
            raise ValueError("邮箱格式不正确")
        return value


class AdminUserStatusUpdate(BaseModel):
    """启用 / 禁用用户请求。"""

    status: int = Field(ge=0, le=1, description="0 启用 / 1 禁用")


class AdminPasswordReset(BaseModel):
    """重置用户密码请求。"""

    password: str = Field(min_length=8, max_length=64, description="新密码明文")


class AdminUserAdminUpdate(BaseModel):
    """授予 / 撤销管理员资格请求。"""

    is_admin: bool = Field(description="是否授予管理员资格")


class AdminOptionsUpdate(BaseModel):
    """更新系统配置请求。

    只接受声明过的配置键；未知键由 service 层拒绝。
    """

    values: dict[str, str] = Field(description="配置键值对")


class AdminLogCleanup(BaseModel):
    """日志清理请求。

    只允许按「时间下界」清理，不接受按 id 区间或全表清空 ——
    日志是审计流水，误删无法恢复，接口设计上必须让误操作难以发生。
    """

    before: datetime = Field(description="清理该时间点之前的日志（不含该时刻本身）")
    dry_run: bool = Field(default=False, description="只统计将被删除的条数，不实际删除")


class AdminLogCleanupOut(BaseModel):
    """日志清理结果响应。"""

    deleted: int = Field(default=0, description="被删除（或将被删除）的日志条数")
    before: datetime = Field(description="本次清理的时间下界")
    dry_run: bool = Field(default=False, description="是否为试运行")


class AdminOptionOut(BaseModel):
    """单个配置项响应。"""

    option_key: str = Field(description="配置键")
    option_value: str | None = Field(default=None, description="配置值")
    title: str = Field(default="", description="配置项标题")
    value_type: str = Field(default="string", description="值类型：string/int/bool/list")
    is_public: bool = Field(default=False, description="是否公开可读")
    editable: bool = Field(default=False, description="是否允许通过接口修改")


class AdminOptionsOut(BaseModel):
    """系统配置列表响应。"""

    items: list[AdminOptionOut] = Field(default_factory=list)


class PublicOptionsOut(BaseModel):
    """公开系统配置响应（匿名可读）。"""

    site_name: str = Field(default="per_doc", description="站点名称")
    site_description: str = Field(default="", description="首页公告")
    logo: str = Field(default="", description="站点 Logo")
    default_cover: str = Field(default="", description="默认封面")
    allow_register: bool = Field(default=True, description="是否允许注册")
    markdown_theme: str = Field(default="theme__light", description="Markdown 主题")
    require_login: bool = Field(
        default=True,
        description="是否要求登录后才能浏览内容；为 false 时游客可读公开库",
    )


class AdminStatsOut(BaseModel):
    """后台统计概览响应。"""

    user_count: int = Field(default=0, description="用户总数")
    active_user_count: int = Field(default=0, description="启用状态的用户数")
    space_count: int = Field(default=0, description="文档库总数")
    private_space_count: int = Field(default=0, description="需访问密码的文档库数")
    document_count: int = Field(default=0, description="文档总数")
    history_count: int = Field(default=0, description="历史版本总数")
    attachment_count: int = Field(default=0, description="附件总数")
    storage_bytes: float = Field(default=0.0, description="附件占用字节数")
    log_count: int = Field(default=0, description="操作日志总数")
    index_count: int = Field(default=0, description="全文索引条目数")
    new_user_count: int = Field(default=0, description="本月新增用户数")
    new_space_count: int = Field(default=0, description="本月新增文档库数")
    new_document_count: int = Field(default=0, description="本月新增文档数")


class AdminUserOut(BaseModel):
    """后台用户列表项响应。"""

    model_config = ConfigDict(from_attributes=True)

    member_id: int
    account: str
    real_name: str
    email: str | None = None
    phone: str | None = None
    status: int = Field(default=0, description="0 启用 / 1 禁用")
    create_time: datetime
    last_login_time: datetime | None = None
    is_admin: bool = Field(default=False, description="是否在管理员白名单中")


class AdminUserListOut(BaseModel):
    """后台用户分页列表响应。"""

    total: int = Field(default=0)
    page: int = Field(default=1)
    page_size: int = Field(default=20)
    items: list[AdminUserOut] = Field(default_factory=list)


class AdminSpaceOut(BaseModel):
    """后台文档库列表项响应。"""

    model_config = ConfigDict(from_attributes=True)

    space_id: int
    space_name: str
    identify: str
    group_name: str
    is_private: int = Field(default=0, description="0 公开 / 1 需访问密码")
    member_id: int = Field(default=0, description="创建者 id")
    create_time: datetime
    doc_count: int = Field(default=0, description="文档数（实时统计）")


class AdminSpaceListOut(BaseModel):
    """后台文档库分页列表响应。"""

    total: int = Field(default=0)
    page: int = Field(default=1)
    page_size: int = Field(default=20)
    items: list[AdminSpaceOut] = Field(default_factory=list)


class AdminLogOut(BaseModel):
    """操作日志列表项响应。"""

    model_config = ConfigDict(from_attributes=True)

    log_id: int
    user_id: int
    username: str | None = None
    action: str | None = None
    detail: str | None = None
    ip: str | None = None
    create_time: datetime


class AdminLogListOut(BaseModel):
    """操作日志分页列表响应。"""

    total: int = Field(default=0)
    page: int = Field(default=1)
    page_size: int = Field(default=20)
    items: list[AdminLogOut] = Field(default_factory=list)
