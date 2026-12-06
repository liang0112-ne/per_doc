"""切片策略测试（AG14 / M2）。

覆盖四个内置策略、注册表、外部脚本与 token 估算。

**为什么重点测「结构感知」**：它是默认策略，且它的行为最复杂
（标题栈维护、表格保护、代码块排除、句子边界切分）。
每条边界规则都对应一个真实会咬人的场景。
"""

from __future__ import annotations

from pathlib import Path

from app.retrieval.chunker import Chunk, estimate_tokens
from app.retrieval.chunkers import (
    FixedLengthChunker,
    HeadingChunker,
    SeparatorChunker,
    StructureAwareChunker,
)
from app.retrieval.registry import (
    DEFAULT_STRATEGY,
    available_strategies,
    get_chunker,
    register_chunker,
)
from app.retrieval.script_chunker import ScriptChunker

SAMPLE = """# 部署指南

这是前言部分，介绍系统背景。

## 环境变量

配置项说明如下：

| 名称 | 含义 |
| --- | --- |
| DB_HOST | 数据库地址 |

## 数据库连接

连接参数需要按环境调整。

```python
# 这是注释，不是标题
connect(host=env)
```
"""


class TestEstimateTokens:
    """token 估算。"""

    def test_empty_text(self) -> None:
        """空文本是 0 token。"""
        assert estimate_tokens("") == 0

    def test_chinese_counts_by_char(self) -> None:
        """中文按字数估算。"""
        assert estimate_tokens("中文测试") == 4

    def test_english_counts_by_four(self) -> None:
        """英文按 4 字符 ≈ 1 token。"""
        assert estimate_tokens("abcdefgh") == 2

    def test_mixed_content(self) -> None:
        """中英混合分别估算。"""
        assert estimate_tokens("中文abcd") == 2 + 1


class TestStructureAwareChunker:
    """结构感知切片器（默认策略）。"""

    def test_empty_markdown(self) -> None:
        """空正文返回空列表。"""
        assert StructureAwareChunker().split("", document_id=1, space_id=1) == []

    def test_whitespace_only(self) -> None:
        """纯空白返回空列表。"""
        assert StructureAwareChunker().split("   \n\n  ", document_id=1, space_id=1) == []

    def test_ordinals_are_sequential(self) -> None:
        """序号从 0 连续递增。"""
        chunks = StructureAwareChunker().split(SAMPLE, document_id=1, space_id=1)

        assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))

    def test_produces_chunks(self) -> None:
        """能切出内容。"""
        chunks = StructureAwareChunker().split(SAMPLE, document_id=1, space_id=1)

        assert len(chunks) > 0
        assert all(chunk.content for chunk in chunks)

    def test_heading_path_is_recorded(self) -> None:
        """标题面包屑被记录。"""
        chunks = StructureAwareChunker().split(SAMPLE, document_id=1, space_id=1)

        paths = [chunk.heading_path for chunk in chunks]
        assert any("环境变量" in path for path in paths)

    def test_code_comment_is_not_treated_as_heading(self) -> None:
        """代码块里的 ``#`` 不是标题。

        若不排除，切片面包屑会变成「这是注释，不是标题」—— 完全错乱。
        """
        chunks = StructureAwareChunker().split(SAMPLE, document_id=1, space_id=1)

        assert all("这是注释" not in chunk.heading_path for chunk in chunks)

    def test_table_is_not_split(self) -> None:
        """表格不被拦腰截断。"""
        chunks = StructureAwareChunker(chunk_size=64).split(SAMPLE, document_id=1, space_id=1)

        contents = [chunk.content for chunk in chunks]
        table_rows = [content for content in contents if "| 名称 | 含义 |" in content]
        assert table_rows, "表格行应完整保留在某个切片里"

    def test_token_count_is_estimated(self) -> None:
        """token 数被估算。"""
        chunks = StructureAwareChunker().split(SAMPLE, document_id=1, space_id=1)

        assert all(chunk.token_count > 0 for chunk in chunks)


class TestFixedLengthChunker:
    """固定长度切片器。"""

    def test_empty_markdown(self) -> None:
        """空正文返回空列表。"""
        assert FixedLengthChunker().split("", document_id=1, space_id=1) == []

    def test_splits_with_overlap(self) -> None:
        """相邻切片有重叠。"""
        text = "abcdefghij" * 20
        chunks = FixedLengthChunker(chunk_size=100, chunk_overlap=20).split(
            text, document_id=1, space_id=1
        )

        assert len(chunks) > 1
        assert chunks[0].content[-10:] in chunks[1].content[:30]

    def test_ordinals_are_sequential(self) -> None:
        """序号连续。"""
        chunks = FixedLengthChunker(chunk_size=50).split("x" * 500, document_id=1, space_id=1)

        assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))

    def test_no_heading_path(self) -> None:
        """固定长度不产出面包屑。"""
        chunks = FixedLengthChunker().split("# 标题\n正文", document_id=1, space_id=1)

        assert all(chunk.heading_path == "" for chunk in chunks)


class TestSeparatorChunker:
    """分隔符切片器。"""

    def test_empty_markdown(self) -> None:
        """空正文返回空列表。"""
        assert SeparatorChunker().split("", document_id=1, space_id=1) == []

    def test_splits_by_separator(self) -> None:
        """按分隔符切开。"""
        text = "第一段\n\n第二段\n\n第三段"
        chunks = SeparatorChunker(separators=["\n\n"]).split(text, document_id=1, space_id=1)

        assert len(chunks) == 3
        assert chunks[0].content == "第一段"

    def test_separator_is_not_in_content(self) -> None:
        """分隔符本身不计入内容。"""
        chunks = SeparatorChunker(separators=["\n\n"]).split("A\n\nB", document_id=1, space_id=1)

        assert all("\n\n" not in chunk.content for chunk in chunks)

    def test_falls_back_to_default_separator(self) -> None:
        """未配置分隔符时用默认值。"""
        chunks = SeparatorChunker(separators=[]).split("A\n\nB", document_id=1, space_id=1)

        assert len(chunks) >= 1

    def test_long_piece_is_split(self) -> None:
        """超长片段会被二次切分。"""
        chunks = SeparatorChunker(separators=["\n\n"], chunk_size=64).split(
            "x" * 300, document_id=1, space_id=1
        )

        assert len(chunks) > 1


class TestHeadingChunker:
    """标题锚点切片器。"""

    def test_empty_markdown(self) -> None:
        """空正文返回空列表。"""
        assert HeadingChunker().split("", document_id=1, space_id=1) == []

    def test_splits_by_heading(self) -> None:
        """每个标题一块。"""
        chunks = HeadingChunker(min_level=2).split(SAMPLE, document_id=1, space_id=1)

        assert len(chunks) >= 2
        assert all(chunk.heading_path for chunk in chunks)

    def test_min_level_filters(self) -> None:
        """低于最小层级的标题不切块。"""
        chunks = HeadingChunker(min_level=3).split(SAMPLE, document_id=1, space_id=1)

        # H2 不切块，只有 H2 之后的内容会落在一块里
        assert len(chunks) <= 2


class TestRegistry:
    """注册表。"""

    def test_default_strategy_is_structure(self) -> None:
        """默认策略是结构感知。"""
        assert DEFAULT_STRATEGY == "structure"

    def test_builtin_strategies_registered(self) -> None:
        """四个内置策略都在注册表里。"""
        strategies = available_strategies()

        assert "structure" in strategies
        assert "fixed" in strategies
        assert "separator" in strategies
        assert "heading" in strategies

    def test_get_chunker_default(self) -> None:
        """空配置返回默认策略。"""
        chunker = get_chunker({})

        assert chunker.name == "structure"

    def test_get_chunker_by_name(self) -> None:
        """按名字取切片器。"""
        chunker = get_chunker({"chunk_strategy": "fixed", "chunk_size": 300})

        assert chunker.name == "fixed"

    def test_unknown_strategy_degrades(self) -> None:
        """未知策略降级到默认策略，不抛错。

        配置写错不该让整个索引功能瘫掉。
        """
        chunker = get_chunker({"chunk_strategy": "no-such-strategy"})

        assert chunker.name == "structure"

    def test_separator_strategy_uses_config(self) -> None:
        """分隔符策略读到配置里的分隔符。"""
        chunker = get_chunker(
            {"chunk_strategy": "separator", "separators": ["\n### "]}
        )

        assert chunker.name == "separator"

    def test_custom_chunker_can_be_registered(self) -> None:
        """自定义类可注册并使用。"""

        class MyChunker:
            name = "my_chunker"

            def split(self, markdown: str, *, document_id: int, space_id: int) -> list[Chunk]:
                return [Chunk(ordinal=0, content=markdown, token_count=1)]

        register_chunker("my_chunker", MyChunker)
        try:
            chunker = get_chunker({"chunk_strategy": "my_chunker"})
            chunks = chunker.split("内容", document_id=1, space_id=1)

            assert chunker.name == "my_chunker"
            assert len(chunks) == 1
        finally:
            from app.retrieval.registry import _FACTORIES

            _FACTORIES.pop("my_chunker", None)

    def test_invalid_numeric_config_uses_default(self) -> None:
        """非法数值配置退回默认值。"""
        chunker = get_chunker({"chunk_strategy": "fixed", "chunk_size": "abc"})

        assert chunker.name == "fixed"


class TestScriptChunker:
    """外部脚本切片器。"""

    def _write_script(self, tmp_path: Path, body: str) -> str:
        """写一个脚本文件并返回路径。

        Args:
            tmp_path: 临时目录。
            body: 脚本源码。

        Returns:
            脚本路径。
        """
        path = tmp_path / "chunker.py"
        path.write_text(body, encoding="utf-8")
        return str(path)

    def test_empty_markdown(self, tmp_path: Path) -> None:
        """空正文不调用脚本。"""
        script = self._write_script(tmp_path, "import sys, json\n")

        assert ScriptChunker(script_path=script).split("", document_id=1, space_id=1) == []

    def test_missing_script_returns_empty(self, tmp_path: Path) -> None:
        """脚本不存在时返回空列表（降级由调用方处理）。"""
        result = ScriptChunker(script_path=str(tmp_path / "nope.py")).split(
            "内容", document_id=1, space_id=1
        )

        assert result == []

    def test_parses_valid_output(self, tmp_path: Path) -> None:
        """解析合法的脚本输出。"""
        script = self._write_script(
            tmp_path,
            "import sys, json\n"
            "json.dump([{'content': '片段一', 'heading_path': '标题'}], sys.stdout)\n",
        )

        chunks = ScriptChunker(script_path=script).split("正文", document_id=1, space_id=1)

        assert len(chunks) == 1
        assert chunks[0].content == "片段一"
        assert chunks[0].heading_path == "标题"

    def test_receives_payload_on_stdin(self, tmp_path: Path) -> None:
        """脚本收到 stdin 的 JSON 入参。"""
        script = self._write_script(
            tmp_path,
            "import sys, json\n"
            "payload = json.loads(sys.stdin.read())\n"
            "json.dump([{'content': str(payload['document_id'])}], sys.stdout)\n",
        )

        chunks = ScriptChunker(script_path=script).split("正文", document_id=42, space_id=1)

        assert chunks[0].content == "42"

    def test_nonzero_exit_returns_empty(self, tmp_path: Path) -> None:
        """脚本非零退出时返回空列表。"""
        script = self._write_script(tmp_path, "import sys\nsys.exit(1)\n")

        result = ScriptChunker(script_path=script).split("正文", document_id=1, space_id=1)

        assert result == []

    def test_invalid_json_returns_empty(self, tmp_path: Path) -> None:
        """输出不是合法 JSON 时返回空列表。"""
        script = self._write_script(tmp_path, "print('not json')\n")

        result = ScriptChunker(script_path=script).split("正文", document_id=1, space_id=1)

        assert result == []

    def test_non_list_output_returns_empty(self, tmp_path: Path) -> None:
        """输出不是数组时返回空列表。"""
        script = self._write_script(tmp_path, "print('{}')\n")

        result = ScriptChunker(script_path=script).split("正文", document_id=1, space_id=1)

        assert result == []

    def test_skips_empty_content(self, tmp_path: Path) -> None:
        """跳过空内容的切片。"""
        script = self._write_script(
            tmp_path,
            "import json, sys\n"
            "json.dump([{'content': '  '}, {'content': '有效'}], sys.stdout)\n",
        )

        chunks = ScriptChunker(script_path=script).split("正文", document_id=1, space_id=1)

        assert len(chunks) == 1
        assert chunks[0].content == "有效"

    def test_token_count_defaults_to_estimate(self, tmp_path: Path) -> None:
        """未给 token_count 时自动估算。"""
        script = self._write_script(
            tmp_path,
            "import json, sys\n"
            "json.dump([{'content': '中文内容'}], sys.stdout)\n",
        )

        chunks = ScriptChunker(script_path=script).split("正文", document_id=1, space_id=1)

        assert chunks[0].token_count == 4
