"""记忆命名空间规范。

**为什么命名空间按层分**：三层记忆（温 / 冷）的**生命周期与检索方式完全不同** ——
温层每轮都要进上下文，因此要小；冷层按需检索，因此可以大。
混在一个命名空间里就没法用「命名空间」这个天然边界做隔离。

**规范**::

    ("memories", <account>, "warm")     跨会话的偏好与近期摘要（每轮进上下文）
    ("memories", <account>, "cold")     长期事实与过往结论（按需检索）
    ("skills", <account>)               用户私有 skill（M3.5 用）
    ("approvals", <account>)            待审批单（M5 用）

**为什么账号是命名空间的第二段**：账号即隔离边界，
「A 用户的记忆绝不能出现在 B 用户的上下文里」这条约束，
在命名空间层面就成立，而不是靠调用方记得加过滤条件。

**游客不写记忆**：命名空间用 ``guest`` 兜底，但游客的记忆**不落库**
（由调用方决定不调用写入路径），避免公共账号的对话互相污染。
"""

from __future__ import annotations

# 记忆根命名空间
ROOT = "memories"

# 记忆层
WARM = "warm"
COLD = "cold"

# 其他用途的命名空间根
SKILLS_ROOT = "skills"
APPROVALS_ROOT = "approvals"

# 游客账号标识
GUEST_ACCOUNT = "guest"


def warm_ns(account: str) -> tuple[str, str, str]:
    """温层命名空间。

    Args:
        account: 账号。

    Returns:
        命名空间元组。
    """
    return (ROOT, account or GUEST_ACCOUNT, WARM)


def cold_ns(account: str) -> tuple[str, str, str]:
    """冷层命名空间。

    Args:
        account: 账号。

    Returns:
        命名空间元组。
    """
    return (ROOT, account or GUEST_ACCOUNT, COLD)


def skills_ns(account: str) -> tuple[str, str]:
    """用户私有 skill 命名空间。

    Args:
        account: 账号。

    Returns:
        命名空间元组。
    """
    return (SKILLS_ROOT, account or GUEST_ACCOUNT)


def approvals_ns(account: str) -> tuple[str, str]:
    """待审批命名空间。

    Args:
        account: 账号。

    Returns:
        命名空间元组。
    """
    return (APPROVALS_ROOT, account or GUEST_ACCOUNT)


def user_ns(account: str) -> tuple[tuple[str, ...], ...]:
    """某账号的全部命名空间。

    Args:
        account: 账号。

    Returns:
        命名空间元组序列。
    """
    return (warm_ns(account), cold_ns(account))


def is_guest(account: str) -> bool:
    """是否游客账号。

    Args:
        account: 账号。

    Returns:
        是否为游客。
    """
    return not account or account == GUEST_ACCOUNT


__all__ = [
    "APPROVALS_ROOT",
    "COLD",
    "GUEST_ACCOUNT",
    "ROOT",
    "SKILLS_ROOT",
    "WARM",
    "approvals_ns",
    "cold_ns",
    "is_guest",
    "skills_ns",
    "user_ns",
    "warm_ns",
]
