"""分词工具测试（B10 工具层）。

覆盖 jieba 分词、停用词过滤、FTS5 查询表达式生成与降级切分。
"""

from __future__ import annotations

import pytest

from app.utils import tokenizer


class TestTokenize:
    """基础切词。"""

    def test_chinese_split(self) -> None:
        tokens = tokenizer.tokenize("用户登录接口说明")
        assert "用户" in tokens
        assert "登录" in tokens
        assert "接口" in tokens

    def test_english_kept_as_word(self) -> None:
        tokens = tokenizer.tokenize("deploy with docker compose")
        assert "docker" in tokens
        assert "compose" in tokens

    def test_english_lowercased(self) -> None:
        tokens = tokenizer.tokenize("Docker Compose")
        assert "docker" in tokens
        assert "compose" in tokens

    def test_mixed_content(self) -> None:
        tokens = tokenizer.tokenize("使用 Docker 部署 per_doc 文档系统")
        assert "docker" in tokens
        assert "部署" in tokens

    def test_empty_text_returns_empty(self) -> None:
        assert tokenizer.tokenize("") == []

    def test_none_returns_empty(self) -> None:
        assert tokenizer.tokenize(None) == []

    def test_whitespace_only_returns_empty(self) -> None:
        assert tokenizer.tokenize("   \n\t  ") == []

    def test_stop_words_removed(self) -> None:
        tokens = tokenizer.tokenize("的 了 和 是 在")
        assert "的" not in tokens
        assert "了" not in tokens

    def test_english_stop_words_removed(self) -> None:
        tokens = tokenizer.tokenize("the and of")
        assert "the" not in tokens
        assert "and" not in tokens

    def test_single_chinese_char_kept(self) -> None:
        """单字保留：jieba 会把「旧内容」切成 ['旧','内容']，
        丢弃单字会让查询退化为「内容」而误召回。"""
        assert "书" in tokenizer.tokenize("书")

    def test_single_english_letter_dropped(self) -> None:
        tokens = tokenizer.tokenize("a b cd")
        assert "a" not in tokens
        assert "b" not in tokens
        assert "cd" in tokens

    def test_duplicates_removed(self) -> None:
        tokens = tokenizer.tokenize("登录 登录 login login")
        assert tokens.count("登录") == 1
        assert tokens.count("login") == 1

    def test_punctuation_stripped(self) -> None:
        tokens = tokenizer.tokenize("你好，世界！")
        assert all(token for token in tokens)
        assert "，" not in "".join(tokens)

    def test_deterministic(self) -> None:
        """同输入必须得到同输出：写入与查询两侧口径一致的前提。"""
        first = tokenizer.tokenize("用户登录接口说明")
        second = tokenizer.tokenize("用户登录接口说明")
        assert first == second


class TestBuildIndexText:
    """索引文本构造。"""

    def test_joined_by_space(self) -> None:
        assert tokenizer.build_index_text("用户登录") == "用户 登录"

    def test_empty_returns_empty_string(self) -> None:
        assert tokenizer.build_index_text("") == ""
        assert tokenizer.build_index_text(None) == ""

    def test_no_punctuation_in_output(self) -> None:
        result = tokenizer.build_index_text("a-b_c")
        assert "-" not in result


class TestBuildMatchQuery:
    """MATCH 表达式构造。"""

    def test_and_between_tokens(self) -> None:
        query = tokenizer.build_match_query("用户 登录")
        assert query is not None
        assert " AND " in query

    def test_tokens_quoted(self) -> None:
        query = tokenizer.build_match_query("用户")
        assert query == '"用户"'

    def test_none_for_empty_keyword(self) -> None:
        assert tokenizer.build_match_query("") is None
        assert tokenizer.build_match_query(None) is None
        assert tokenizer.build_match_query("   ") is None

    def test_none_for_stop_words_only(self) -> None:
        assert tokenizer.build_match_query("的 了") is None


class TestBuildLikePattern:
    """LIKE 兜底模式构造。"""

    def test_single_keyword(self) -> None:
        assert tokenizer.build_like_pattern("登录") == "%登录%"

    def test_spaces_become_wildcards(self) -> None:
        assert tokenizer.build_like_pattern("用户 登录") == "%用户%登录%"

    def test_none_for_empty_keyword(self) -> None:
        assert tokenizer.build_like_pattern("") is None
        assert tokenizer.build_like_pattern(None) is None
        assert tokenizer.build_like_pattern("   ") is None

    def test_none_for_whitespace_only(self) -> None:
        assert tokenizer.build_like_pattern("  \t ") is None


class TestTokenizeQuery:
    """查询侧切词（精确模式）。"""

    def test_full_words_only(self) -> None:
        """精确模式只取完整词，不取子词。"""
        tokens = tokenizer.tokenize_query("管理系统")
        assert "管理系统" in tokens
        assert "系统" not in tokens

    def test_index_contains_query_tokens(self) -> None:
        """索引 token 必须是查询 token 的超集，否则检索会漏召回。"""
        text = "用户登录接口说明"
        index_tokens = set(tokenizer.tokenize(text))
        query_tokens = set(tokenizer.tokenize_query(text))
        assert query_tokens.issubset(index_tokens)

    def test_empty_returns_empty(self) -> None:
        assert tokenizer.tokenize_query("") == []
        assert tokenizer.tokenize_query(None) == []

    def test_single_char_dropped(self) -> None:
        """英文单字符不入索引。"""
        assert tokenizer.tokenize_query("a") == []


class TestFallbackCut:
    """jieba 缺失时的降级切分。"""

    def test_chinese_bigram(self) -> None:
        tokens = tokenizer._fallback_cut("用户登录")
        assert "用户" in tokens
        assert "户登" in tokens

    def test_english_word_preserved(self) -> None:
        assert "docker" in tokenizer._fallback_cut("docker 容器")

    def test_single_chinese_char(self) -> None:
        assert "书" in tokenizer._fallback_cut("书")


class TestJiebaLoader:
    """jieba 加载。"""

    def test_jieba_available_or_graceful(self) -> None:
        """jieba 可用时返回实例，不可用时返回 None，都不应抛错。"""
        result = tokenizer._get_jieba()
        assert result is None or hasattr(result, "cut_for_search")

    def test_cached(self) -> None:
        assert tokenizer._get_jieba() is tokenizer._get_jieba()


class TestStopWords:
    """停用词表。"""

    def test_contains_chinese_particles(self) -> None:
        assert "的" in tokenizer.STOP_WORDS

    def test_contains_english_articles(self) -> None:
        assert "the" in tokenizer.STOP_WORDS

    def test_is_frozenset(self) -> None:
        assert isinstance(tokenizer.STOP_WORDS, frozenset)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("用户登录", "用户"),
        ("Docker", "docker"),
        ("部署docker", "docker"),
    ],
)
def test_token_contains(text: str, expected: str) -> None:
    """参数化：关键 token 必须命中。"""
    assert expected in tokenizer.tokenize(text)
