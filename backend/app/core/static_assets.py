"""把内置的静态资源播种到运行期静态目录。

站点 Logo 与默认封面是「随代码走」的默认资源：仓库里存一份
（``app/static/images/*``），运行期目录（``PER_DOC_STATIC_DIR``）存一份。

为什么不直接把 ``app/static`` 挂载出去：那会让「用户自定的 Logo」
无处安放 —— 配置项 ``logo`` 可能指向运维放进去的自定义图片。
播种的做法是「启动时把内置资源复制过去，已存在的文件不覆盖」，
这样运维改过的文件不会被重启冲掉。

本模块在 ``app.main`` 挂载 StaticFiles 之前调用。
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

# 内置静态资源目录（随代码分发）
BUILTIN_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def seed_static_assets(target_dir: Path) -> int:
    """把内置静态资源复制到运行期目录。

    只复制**目标不存在**的文件：运维手工替换过的同名文件会被保留，
    避免每次重启都把自定义 Logo 冲回默认样式。

    Args:
        target_dir: 运行期静态资源目录。

    Returns:
        新复制的文件数。
    """
    if not BUILTIN_STATIC_DIR.is_dir():
        return 0

    copied = 0
    for source in BUILTIN_STATIC_DIR.rglob("*"):
        if not source.is_file():
            continue
        relative = source.relative_to(BUILTIN_STATIC_DIR)
        target = target_dir / relative
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copyfile(source, target)
        except OSError:
            logger.exception("静态资源播种失败：%s", relative)
            continue
        copied += 1

    if copied:
        logger.info("已播种内置静态资源 (count=%s, dir=%s)", copied, target_dir)
    return copied
