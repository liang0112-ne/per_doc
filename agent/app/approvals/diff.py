"""审批参数差异的**人话化**构造。

**为什么需要这一层**：``store.diff_args`` 给的是「字段名 + 原始值」，
那是给程序看的。审批人想看的是：

```text
文档名称：  旧标题 → 新标题
正文：      （改动 12 行，+180 字）
```

而不是：

```text
{"field": "document_name", "before": "旧标题", "after": "新标题"}
{"field": "markdown", "before": "……5000 字……", "after": "……5100 字……"}
```

**三个设计决策**：

1. **长文本不逐字对比，只报体量**。审批人不需要看 5000 字的 Markdown
   全文对比 —— 他需要知道「正文被整体替换了，改动很大」。
   真要逐字看，审批卡片会变成一个文本编辑器。
2. **字段名给人话标签**。``document_name`` → 「文档名称」，
   ``target_parent_id`` → 「目标父节点」。
3. **缺失与显式空值要分开**。模型没给 ``document_name`` 与
   模型给了 ``document_name: ""`` 是两件事 —— 前者是「没这个字段」，
   后者是「这个字段是空的」。前者显示「（无）」，后者显示「（空）」。

**为什么放在 agent 侧而不是前端算**：diff 是**审批记录的一部分**，
需要落库、可追溯、跨进程一致。前端算的 diff 只存在于那一瞬间的屏幕上，
刷新页面就没了 —— 「审批单在别处也这么显示」这个契约要求它是服务端产物。
"""

from __future__ import annotations

from typing import Any

# 字段名 → 人话标签。
#
# **为什么不全用原字段名**：审批卡片是给「不懂参数」的人看的。
# ``target_parent_id`` 这种名字没人知道是干嘛的。
#
# **为什么只列常用字段**：没列出的字段回落到「原样显示字段名」——
# 新增写工具时不必记得回来补这张表（漏了只是不好看，不会出错）。
FIELD_LABELS: dict[str, str] = {
    "space": "文档库",
    "document_id": "目标文档",
    "document_name": "文档名称",
    "markdown": "正文",
    "parent_id": "父节点",
    "target_parent_id": "目标父节点",
    "version": "版本号",
    "title": "标题",
    "content": "内容",
    "name": "名称",
}

# 长文本的阈值：超过这个长度就不逐字展示，只报体量。
#
# **为什么是 120 字**：审批卡片是窄卡片，120 字以内还能扫一眼看完；
# 再长就变成一堵墙，审批人反而会跳过。
LONG_TEXT_THRESHOLD = 120

# 长文本的展示上限（截断后展示的字数）。
LONG_TEXT_PREVIEW = 80


def label_for(field: str) -> str:
    """取字段的人话标签。

    Args:
        field: 字段名。

    Returns:
        人话标签；未登记的字段回落到原字段名。
    """
    return FIELD_LABELS.get(field, field)


def format_value(value: Any) -> str:
    """把参数值渲染成**给人看**的一行文本。

    Args:
        value: 参数值。

    Returns:
        展示文本。
    """
    if value is None:
        return "（无）"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return "（空）"
        if len(text) > LONG_TEXT_THRESHOLD:
            return f"{text[:LONG_TEXT_PREVIEW]}…（共 {len(text)} 字）"
        return text
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        return f"（{len(value)} 个字段的对象）"
    if isinstance(value, list):
        return f"（{len(value)} 项的列表）"
    return str(value)


def _split_lines(text: str) -> list[str]:
    """按行切分文本（**跨平台一致**的切法）。

    **为什么不用 ``str.splitlines()``**：Python 的 ``splitlines()``
    会在 ``\\r`` / ``\\r\\n`` / ``\\n`` 上切，还会把结尾的空行算进去 ——
    而 JS 的 ``split(/\\r\\n|\\r|\\n/)`` 规则不同。两端切法不一致，
    同一段文本算出来的「改了 N 行」就会对不上。

    这里显式按三种换行符切分，**与前端的切法逐字对齐**。

    Args:
        text: 文本。

    Returns:
        行列表。
    """
    if not text:
        return []
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return normalized.split("\n")


def _text_delta(before: Any, after: Any) -> str | None:
    """计算两段文本的体量差异描述。

    **为什么用「行级」而不是「字符级」计数**：审批人关心的是
    「正文改动有多大」，按行计数更贴近「改了几段」的直觉。

    **为什么要按「去空白后的行」做匹配**：纯空白差异（多一个空格、
    换行方式不同）不该被报成「改了 1 行」—— 那会让审批人误判
    改动幅度。两端都按去空白后的行做匹配，口径一致。

    Args:
        before: 原文本。
        after: 新文本。

    Returns:
        差异描述；两段都是短文本时返回 ``None``（交给逐字展示）。
    """
    import difflib  # noqa: PLC0415 - 局部导入：只有长文本才需要

    before_text = before if isinstance(before, str) else ""
    after_text = after if isinstance(after, str) else ""
    before_lines = [line.strip() for line in _split_lines(before_text)]
    after_lines = [line.strip() for line in _split_lines(after_text)]
    matcher = difflib.SequenceMatcher(None, before_lines, after_lines)
    added = 0
    removed = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("delete", "replace"):
            removed += i2 - i1
        if tag in ("insert", "replace"):
            added += j2 - j1
    if added == 0 and removed == 0:
        return "（仅空白差异）"
    parts: list[str] = []
    if added:
        parts.append(f"+{added} 行")
    if removed:
        parts.append(f"-{removed} 行")
    return "，".join(parts)


def build_diff(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    """构造字段级差异清单（人话版）。

    **为什么不用 ``store.diff_args`` 的输出直接下发**：那个函数的
    ``field`` 是原始键名，``before`` / ``after`` 是原始值，
    前端要自己再翻译一遍 —— 而「翻译规则」散在前端就意味着
    两端可能给出不一致的展示。这里把翻译收敛到服务端一处。

    Args:
        before: 原参数（模型给的）。
        after: 修改后的参数（用户编辑的）。

    Returns:
        差异列表；每项含 ``field`` / ``label`` / ``before`` / ``after`` /
        ``kind``。无差异时返回空列表。
    """
    from app.approvals.store import diff_args

    changes: list[dict[str, Any]] = []
    for item in diff_args(before, after):
        field = str(item.get("field", ""))
        old = item.get("before")
        new = item.get("after")
        entry: dict[str, Any] = {
            "field": field,
            "label": label_for(field),
            "before": format_value(old),
            "after": format_value(new),
            "kind": _change_kind(old, new),
        }
        if entry["kind"] == "text":
            delta = _text_delta(old, new)
            if delta:
                entry["delta"] = delta
        changes.append(entry)
    return changes


def _change_kind(before: Any, after: Any) -> str:
    """判定一次改动的性质。

    **判据顺序很重要**：先判「有无」，再判「是不是文本」。
    如果先判文本，那么「新增一个字符串字段」会被判成 ``text`` ——
    而它明明是**新增**（没有前值可比）。前端展示上「新增」比「文本改动」
    更准确：新增字段没有「旧值」这一说。

    Args:
        before: 原值。
        after: 新值。

    Returns:
        ``added`` / ``removed`` / ``text`` / ``changed`` 之一。
    """
    if before is None:
        return "added"
    if after is None:
        return "removed"
    if isinstance(before, str) or isinstance(after, str):
        return "text"
    return "changed"


__all__ = [
    "FIELD_LABELS",
    "LONG_TEXT_PREVIEW",
    "LONG_TEXT_THRESHOLD",
    "build_diff",
    "format_value",
    "label_for",
]
