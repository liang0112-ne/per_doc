"""存量文档的渲染一致性测试（golden test，§5.4 A-8）。

与 ``test_render_golden.py`` 的分工：

- ``test_render_golden.py`` —— 手写的最小语法样例，定位「是哪条规则变了」；
- 本文件 —— 从真实存量库导出的业务文档，捕捉「规则变了但没人注意到」。

基准由 ``scripts/generate_golden.py`` 生成::

    python -m scripts.generate_golden --overwrite

基准文件放在 ``tests/fixtures/golden/legacy/``，每个文档一组
``.md``（输入）/ ``.html``（期望输出）/ ``.toc.json``（期望目录）。

若渲染规则有意变更，需重新生成基准并在提交说明里写清原因 ——
否则「输出漂移」与「有意变更」就再也分不开了。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.plugins.registry import get_default_renderer

LEGACY_DIR = Path(__file__).parent / "fixtures" / "golden" / "legacy"


def _cases() -> list[Path]:
    """列出全部存量文档样例。"""
    if not LEGACY_DIR.exists():
        return []
    return sorted(LEGACY_DIR.glob("*.md"))


_CASES = _cases()


def test_legacy_fixtures_present() -> None:
    """存量基准必须存在 —— 否则下面的参数化用例会「假通过」。"""
    assert _CASES, (
        "存量 golden 基准缺失，请运行：python -m scripts.generate_golden --overwrite"
    )


@pytest.mark.parametrize("markdown_file", _CASES, ids=lambda p: p.stem)
def test_legacy_golden_render(markdown_file: Path) -> None:
    """存量文档的渲染结果必须与基准 HTML 完全一致。"""
    renderer = get_default_renderer()
    assert renderer is not None, "渲染器未注册"

    expected_file = markdown_file.with_suffix(".html")
    assert expected_file.exists(), f"缺少基准文件：{expected_file.name}"

    actual = renderer.render(markdown_file.read_text(encoding="utf-8"))
    expected = expected_file.read_text(encoding="utf-8")
    assert actual == expected


@pytest.mark.parametrize("markdown_file", _CASES, ids=lambda p: p.stem)
def test_legacy_golden_toc(markdown_file: Path) -> None:
    """存量文档的目录提取结果必须与基准 JSON 完全一致。"""
    renderer = get_default_renderer()
    assert renderer is not None, "渲染器未注册"

    expected_file = markdown_file.with_suffix(".toc.json")
    assert expected_file.exists(), f"缺少目录基准：{expected_file.name}"

    actual = renderer.render_toc(markdown_file.read_text(encoding="utf-8"))
    expected = json.loads(expected_file.read_text(encoding="utf-8"))
    assert actual == expected


def test_legacy_sample_is_representative() -> None:
    """基准样本量与内容规模应当足够覆盖真实场景。

    只导出三五篇的话，基准很容易全是同一种内容形态，
    规则漂移就发现不了。这里守住样本量的下限。
    """
    assert len(_CASES) >= 30, "存量基准样本过少，覆盖不到真实内容形态"

    # 至少要有一篇带目录的文档 —— 目录提取是检索与跳转的基础
    with_toc = [path for path in _CASES if path.with_suffix(".toc.json").exists()]
    assert with_toc, "存量基准里没有带目录的文档"

    # 至少要有一篇较长文档 —— 短文档不会暴露截断 / 编码类问题
    longest = max(len(path.read_text(encoding="utf-8")) for path in _CASES)
    assert longest >= 500, "存量基准里没有足够长的文档"
