"""文档（Document）模块的数据契约。

请求与响应分离（见 ``backend/rules/backend.mdc`` §4）：
- ``DocumentCreate`` / ``DocumentUpdate`` / ``DocumentMove``：请求体
- ``DocumentOut``：响应体

说明：``content`` 字段是渲染后的 HTML，由 B8 的渲染模块写入；
    B7 只负责 Markdown 源码的存取，因此本模块只透传不做渲染。
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.utils.identifier import is_valid_document_identify


class DocumentCreate(BaseModel):
    """新建文档请求。"""

    document_name: str = Field(min_length=1, max_length=500, description="文档名称")
    identify: str | None = Field(default=None, max_length=50, description="URL 短标识")
    parent_id: int = Field(default=0, ge=0, description="父节点 id，0 表示顶层")
    markdown: str | None = Field(default=None, description="Markdown 源码")

    @field_validator("document_name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        """名称去除首尾空白。"""
        stripped = value.strip()
        if not stripped:
            raise ValueError("文档名称不能为空")
        return stripped

    @field_validator("identify")
    @classmethod
    def _check_identify(cls, value: str | None) -> str | None:
        """标识格式校验；未填时由 service 自动生成。"""
        if value is None or value == "":
            return None
        if not is_valid_document_identify(value):
            raise ValueError("标识只能以小写字母开头，可包含字母、数字、下划线、点和短横线")
        return value


class DocumentUpdate(BaseModel):
    """更新文档请求。

    ``version`` 是乐观锁依据，必填：客户端提交自己读到的版本号，
    服务端比对不一致时抛冲突，避免后写覆盖先写。
    """

    document_name: str | None = Field(default=None, min_length=1, max_length=500)
    markdown: str | None = Field(default=None, description="Markdown 源码")
    version: int = Field(ge=1, description="乐观锁版本号，必须与服务端当前版本一致")
    is_open: int | None = Field(default=None, ge=0, le=2, description="0 收起 / 1 展开 / 2 空目录")

    @field_validator("document_name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        """名称去除首尾空白；空字符串视为非法。"""
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("文档名称不能为空")
        return stripped

    @field_validator("is_open")
    @classmethod
    def _check_is_open(cls, value: int | None) -> int | None:
        """展开状态只允许 0 / 1 / 2。"""
        if value is None:
            return None
        if value not in (0, 1, 2):
            raise ValueError("is_open 只能是 0 / 1 / 2")
        return value


class DocumentMove(BaseModel):
    """移动 / 调整排序请求。"""

    parent_id: int = Field(ge=0, description="目标父节点 id，0 表示顶层")
    order: int | None = Field(
        default=None, ge=1, description="目标同级位置，从 1 开始；省略表示追加到末尾"
    )


class DocumentRename(BaseModel):
    """文档重命名请求。

    与 ``DocumentUpdate`` 的区别：**不带 version**。

    改名是元数据操作而非正文编辑，不参与乐观锁竞争 ——
    改名入口在文档树上，树上的 version 可能已过期（例如该文档正在别处编辑），
    若强制校验 version，用户会遇到「明明只是想改个名字，却被 409 拒绝」。
    """

    document_name: str = Field(min_length=1, max_length=500, description="新的文档名称")

    @field_validator("document_name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        """名称去除首尾空白；去除后为空视为非法。"""
        stripped = value.strip()
        if not stripped:
            raise ValueError("文档名称不能为空")
        return stripped


class DocumentOut(BaseModel):
    """文档详情响应。"""

    model_config = ConfigDict(from_attributes=True)

    document_id: int
    document_name: str
    identify: str
    space_id: int
    parent_id: int
    order_sort: int
    markdown: str | None = None
    content: str | None = Field(default=None, description="渲染后的 HTML，由渲染模块写入")
    version: int
    is_open: int = 0
    view_count: int = 0
    member_id: int
    create_time: datetime
    modify_time: datetime | None = None
    markdown_theme: str = Field(
        default="theme__light", description="文档级 Markdown 主题，映射到渲染器的 class"
    )
    modify_name: str | None = Field(default=None, description="最后修改人昵称；无匹配用户时为空")


class DocumentSaveOut(BaseModel):
    """保存后的轻量响应。

    为什么需要它（编辑体验）：
    自动保存是高频操作，每次都要传回完整文档 ——
    其中 ``markdown`` 与 ``content``（渲染后的 HTML）都是全文级的数据。
    长文档时这部分 JSON 的解析发生在浏览器主线程，
    正好卡在用户下一次按键之前，表现为「输入延迟」。

    保存接口的调用方（前端 store）真正需要的只有**新的版本号**，
    因此提供一个只含必要字段的响应体，用 ``lite=true`` 开启。
    完整响应仍保留给需要正文的调用方（默认行为不变）。
    """

    document_id: int
    document_name: str
    version: int = Field(description="递增后的版本号，乐观锁依据")
    modify_time: datetime | None = None


class TocItem(BaseModel):
    """目录项。"""

    level: int = Field(ge=1, le=6, description="标题层级，1 表示 h1")
    text: str = Field(description="标题文本")
    id: str = Field(description="标题锚点 id，与正文中的 id 对应")


class RenderResultOut(BaseModel):
    """渲染结果响应（供前端预览栏使用）。"""

    html: str = Field(description="渲染后的 HTML")
    toc: list[TocItem] = Field(default_factory=list, description="标题目录")
