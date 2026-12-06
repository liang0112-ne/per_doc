"""Markdown 渲染一致性测试（golden test）。

规则 §8 要求：「Markdown 渲染必须有一致性测试」——
用固定样例渲染出基准 HTML，后续渲染规则变更时对比基准，
及时发现输出漂移，避免无意中改变既有文档的呈现效果。

基准文件放在 ``tests/fixtures/golden/``，``*.md`` 是输入，
同名 ``*.html`` 是期望输出。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.plugins.registry import get_default_renderer

GOLDEN_DIR = Path(__file__).parent / "fixtures" / "golden"


def _cases() -> list[Path]:
    """列出全部 Markdown 输入样例。"""
    return sorted(GOLDEN_DIR.glob("*.md"))


@pytest.mark.parametrize("markdown_file", _cases(), ids=lambda p: p.stem)
def test_golden_render(markdown_file: Path) -> None:
    """渲染结果必须与基准 HTML 完全一致。"""
    renderer = get_default_renderer()
    assert renderer is not None, "渲染器未注册"

    expected_file = markdown_file.with_suffix(".html")
    assert expected_file.exists(), f"缺少基准文件：{expected_file.name}"

    actual = renderer.render(markdown_file.read_text(encoding="utf-8"))
    expected = expected_file.read_text(encoding="utf-8")
    assert actual == expected


@pytest.mark.parametrize("markdown_file", _cases(), ids=lambda p: p.stem)
def test_golden_toc(markdown_file: Path) -> None:
    """目录提取结果必须与基准 JSON 完全一致。"""
    import json

    renderer = get_default_renderer()
    assert renderer is not None, "渲染器未注册"

    expected_file = markdown_file.with_suffix(".toc.json")
    if not expected_file.exists():
        pytest.skip("该样例未定义目录基准")

    actual = renderer.render_toc(markdown_file.read_text(encoding="utf-8"))
    expected = json.loads(expected_file.read_text(encoding="utf-8"))
    assert actual == expected
