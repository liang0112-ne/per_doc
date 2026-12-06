"""导出模块的数据契约。

请求与响应分离（见 ``backend/rules/backend.mdc`` §4）：
- ``ExportFormatOut``：导出能力查询响应
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ExportFormatOut(BaseModel):
    """导出能力响应。"""

    enabled: bool = Field(description="导出功能是否可用")
    formats: list[str] = Field(default_factory=list, description="已支持的导出格式")
