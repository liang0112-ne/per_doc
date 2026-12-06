"""公开系统配置接口。

- ``GET /api/options`` 读取公开配置（站点名称 / 公告 / 是否允许注册等）

只暴露与展示相关的配置项；管理员白名单、上传限制等内部配置
不允许匿名读取（见 ``option_service.public_options``）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import get_db
from app.schemas.admin import PublicOptionsOut
from app.services import option_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/options", tags=["options"])


@router.get("", response_model=PublicOptionsOut)
def read_public_options(db: Session = Depends(get_db)) -> PublicOptionsOut:
    """读取公开系统配置。

    首页需要站点名称与公告才能渲染，注册页需要知道「是否开放注册」，
    因此该接口允许匿名访问。
    """
    values = option_service.public_options(db)
    return PublicOptionsOut(
        site_name=str(values.get("site_name", "")),
        site_description=str(values.get("site_description", "")),
        logo=str(values.get("logo", "")),
        default_cover=str(values.get("default_cover", "")),
        allow_register=bool(values.get("allow_register", True)),
        markdown_theme=str(values.get("markdown_theme", "theme__light")),
        require_login=settings.require_login,
    )
