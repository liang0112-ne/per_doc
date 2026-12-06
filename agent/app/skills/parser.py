"""``SKILL.md`` 解析：frontmatter 拆分 + YAML 校验。

**纯函数模块**：只读文本、返回结果，不碰文件系统、不抛业务异常 ——
所有失败都以「返回错误信息」的形式表达，由调用方决定怎么报错。

为什么不用 ``yaml.safe_load`` 之外的自研解析：frontmatter 就是 YAML，
自研只会造出与 YAML 不兼容的子集。而 ``yaml.safe_load`` 已经防住了
任意对象构造（不执行任意 Python 对象构造器）。

字段校验规则来自 [Agent Skills 规范](https://agentskills.io/specification)：

- ``name``：必填，≤64 字符，小写字母/数字/连字符，须与目录同名
- ``description``：必填，≤1024 字符
- ``license`` / ``compatibility`` / ``metadata``：可选
- ``allowed-tools``：可选，逗号分隔或 YAML 列表
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import yaml

# frontmatter 分隔符：必须是文件开头的三横线，正文里的横线不算
FRONTMATTER_DELIMITER = "---"

# name 允许的字符：小写字母、数字、连字符
NAME_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

MAX_NAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 1024


@dataclass(frozen=True)
class ParseError:
    """一条解析错误。

    Attributes:
        message: 面向人的中文说明（指明哪个字段、为什么不合格）。
    """

    message: str


@dataclass(frozen=True)
class ParseResult:
    """解析结果。

    Attributes:
        frontmatter: frontmatter 字段（原始键值）。
        body: Markdown 正文。
        errors: 错误列表；为空表示解析成功。
    """

    frontmatter: dict[str, Any]
    body: str
    errors: tuple[ParseError, ...] = ()

    @property
    def is_ok(self) -> bool:
        """是否解析成功。"""
        return not self.errors


def split_frontmatter(text: str) -> tuple[str, str]:
    """把文本拆成 frontmatter 与正文。

    Args:
        text: ``SKILL.md`` 全文。

    Returns:
        ``(frontmatter 原文, 正文)``。
        没有 frontmatter 时 frontmatter 部分为空串，正文为全文。

    Note:
        分隔符必须是**文件开头**的 ``---``：正文里的 ``---``
        （Markdown 水平线）不能被误判为 frontmatter 起始。
    """
    stripped = text.lstrip("\ufeff").lstrip()
    if not stripped.startswith(FRONTMATTER_DELIMITER):
        return "", text

    lines = stripped.splitlines()
    # 第一行确认是分隔符（startswith 已保证，这里只是取出来比较）
    if lines[0].strip() != FRONTMATTER_DELIMITER:
        return "", text

    for index in range(1, len(lines)):
        if lines[index].strip() == FRONTMATTER_DELIMITER:
            frontmatter = "\n".join(lines[1:index])
            body = "\n".join(lines[index + 1 :])
            return frontmatter, body

    # 有起始分隔符但没有结束分隔符 —— 整篇当作正文，frontmatter 视为空
    return "", text


def validate_frontmatter(
    fields: dict[str, Any],
    *,
    directory_name: str | None = None,
) -> list[ParseError]:
    """校验 frontmatter 字段是否符合规范。

    Args:
        fields: frontmatter 字段。
        directory_name: skill 目录名；给出时会校验 ``name`` 与目录同名。

    Returns:
        错误列表；为空表示校验通过。
    """
    errors: list[ParseError] = []

    name = fields.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append(ParseError("缺少必填字段 name"))
    else:
        normalized = name.strip()
        if len(normalized) > MAX_NAME_LENGTH:
            errors.append(ParseError(f"name 长度 {len(normalized)} 超过上限 {MAX_NAME_LENGTH}"))
        elif not NAME_PATTERN.match(normalized):
            errors.append(
                ParseError(
                    f"name {normalized!r} 不合法：只能是小写字母、数字与连字符，"
                    "且连字符不能位于首尾"
                )
            )
        elif directory_name is not None and normalized != directory_name:
            errors.append(ParseError(f"name {normalized!r} 与目录名 {directory_name!r} 不一致"))

    description = fields.get("description")
    if not isinstance(description, str) or not description.strip():
        errors.append(ParseError("缺少必填字段 description"))
    elif len(description.strip()) > MAX_DESCRIPTION_LENGTH:
        errors.append(
            ParseError(
                f"description 长度 {len(description.strip())} 超过上限 {MAX_DESCRIPTION_LENGTH}"
            )
        )

    tools = fields.get("allowed-tools")
    if tools is not None and not isinstance(tools, (str, list)):
        errors.append(ParseError("allowed-tools 必须是字符串或字符串列表"))

    return errors


def normalize_allowed_tools(value: Any) -> tuple[str, ...]:
    """把 ``allowed-tools`` 归一化为工具名元组。

    规范允许两种写法：逗号分隔的字符串，或 YAML 列表。

    Args:
        value: 原始值。

    Returns:
        工具名元组（去空白、去空项、去重、保序）。
    """
    if value is None:
        return ()
    if isinstance(value, str):
        parts = value.split(",")
    elif isinstance(value, list):
        parts = [str(item) for item in value]
    else:
        return ()

    seen: set[str] = set()
    result: list[str] = []
    for part in parts:
        name = part.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        result.append(name)
    return tuple(result)


def parse_skill_markdown(
    text: str,
    *,
    directory_name: str | None = None,
) -> ParseResult:
    """解析 ``SKILL.md`` 全文。

    Args:
        text: 文件内容。
        directory_name: skill 目录名；给出时校验 ``name`` 与目录同名。

    Returns:
        解析结果（含 frontmatter、正文与错误列表）。
    """
    raw_frontmatter, body = split_frontmatter(text)

    if raw_frontmatter.strip():
        try:
            loaded = yaml.safe_load(raw_frontmatter)
        except yaml.YAMLError as exc:
            return ParseResult(
                frontmatter={},
                body=body,
                errors=(ParseError(f"frontmatter YAML 语法错误：{exc.__class__.__name__}"),),
            )
        if loaded is None:
            fields: dict[str, Any] = {}
        elif isinstance(loaded, dict):
            fields = loaded
        else:
            return ParseResult(
                frontmatter={},
                body=body,
                errors=(ParseError("frontmatter 必须是键值映射（YAML 字典）"),),
            )
    else:
        fields = {}

    errors = validate_frontmatter(fields, directory_name=directory_name)
    return ParseResult(frontmatter=fields, body=body, errors=tuple(errors))
