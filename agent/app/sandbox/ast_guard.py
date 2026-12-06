"""AST 白名单守卫：判断一段脚本是否「可以表达危险操作」。

**定位（重要）**：这是沙箱的第一层，**不构成对抗性安全边界**。
它挡的是「脚本不小心 / 顺手写了危险代码」与「明显越权的访问」，
挡不住蓄意构造的逃逸。对真正的不可信代码需要容器级隔离（规则 A11）。

四类检查：

| 类别 | 挡什么 |
|---|---|
| 导入 | 非白名单模块（``os`` / ``socket`` / ``subprocess`` / ``ctypes`` …） |
| 危险内建 | ``eval`` / ``exec`` / ``compile`` / ``__import__`` / ``globals`` / ``locals`` / ``vars`` / ``input`` |
| 逃逸路径 | dunder 属性访问（``__class__`` / ``__subclasses__`` / ``__globals__`` …） |
| 死循环 | ``while True`` 这类显式无限循环 |

守卫是**纯函数**：只读源码、返回违规列表，不执行任何东西。
这样它可以被单独穷举测试 —— 安全逻辑不该依赖运行脚本才能验证。
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

# 禁止导入的模块（即使它们不在白名单里，也单独列出来以便给出明确原因）
DANGEROUS_MODULES = frozenset(
    {
        "os",
        "sys",
        "socket",
        "subprocess",
        "shutil",
        "ctypes",
        "importlib",
        "pickle",
        "marshal",
        "shelve",
        "multiprocessing",
        "threading",
        "signal",
        "pty",
        "fcntl",
        "resource",
        "webbrowser",
        "urllib",
        "http",
        "requests",
        "ftplib",
        "smtplib",
        "telnetlib",
        "asyncio",
        "sqlite3",
        "glob",
        "pathlib",
        "tempfile",
        "platform",
        "getpass",
        "ptyprocess",
    }
)

# 禁止调用的内建名
DANGEROUS_BUILTINS = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "__import__",
        "globals",
        "locals",
        "vars",
        "input",
        "breakpoint",
        "exit",
        "quit",
        "help",
        "copyright",
        "credits",
        "license",
        "memoryview",
        # open 未列入 L1 是历史遗漏 —— 运行期受限内建层确实挡了它，
        # 但让脚本以「NameError: name 'open' is not defined」失败毫无意义。
        # 在 L1 显式拒绝能给出可读的原因，也避免排查时误以为是脚本 bug。
        "open",
    }
)

# 危险内建名的别名：脚本可以先把危险内建赋给别的名字再调用，
# 例如 ``f = eval; f("1+1")``。AST 层要识别这种「赋值即藏」的模式。
#
# 这些名字在运行期的受限内建里不存在，因此别名同样无效 ——
# 但在 L1 拦下来能更早、更清楚地说明问题。
ALIASABLE_BUILTINS = DANGEROUS_BUILTINS

# 禁止访问的 dunder 属性（逃逸路径）
DANGEROUS_ATTRIBUTES = frozenset(
    {
        "__class__",
        "__bases__",
        "__subclasses__",
        "__mro__",
        "__globals__",
        "__builtins__",
        "__code__",
        "__closure__",
        "__func__",
        "__self__",
        "__dict__",
        "__getattribute__",
        "__getattr__",
        "__setattr__",
        "__delattr__",
        "__reduce__",
        "__reduce_ex__",
        "__init_subclass__",
        "__new__",
        "__init__",
        "__loader__",
        "__spec__",
        "__import__",
    }
)

# 动态属性访问的内建名 —— 属性名非字面量时可用来探测
DYNAMIC_ATTR_BUILTINS = frozenset({"getattr", "setattr", "delattr"})

# 违规代码前缀（用于错误分类）
CODE_DANGEROUS_IMPORT = "dangerous_import"
CODE_MODULE_NOT_ALLOWED = "module_not_allowed"
CODE_DANGEROUS_BUILTIN = "dangerous_builtin"
CODE_DANGEROUS_ATTRIBUTE = "dangerous_attribute"
CODE_DYNAMIC_ATTRIBUTE = "dynamic_attribute"
CODE_INFINITE_LOOP = "infinite_loop"
CODE_SYNTAX_ERROR = "syntax_error"


@dataclass(frozen=True)
class GuardViolation:
    """一条违规记录。

    Attributes:
        code: 违规分类（``CODE_*`` 常量之一）。
        line: 源码行号（1 起）。
        message: 面向人的中文说明。
    """

    code: str
    line: int
    message: str


def check_source(source: str, allowed_modules: frozenset[str] | set[str]) -> list[GuardViolation]:
    """检查脚本源码是否违反白名单。

    Args:
        source: 脚本源码。
        allowed_modules: 允许 import 的模块名集合。

    Returns:
        违规列表；全部通过时返回空列表。

    Note:
        语法错误也算违规 —— 沙箱不能执行解析不了的代码。
    """
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [
            GuardViolation(
                code=CODE_SYNTAX_ERROR,
                line=exc.lineno or 1,
                message=f"脚本语法错误：{exc.msg}",
            )
        ]

    checker = _Checker(allowed_modules)
    checker.visit(tree)
    return checker.violations


class _Checker(ast.NodeVisitor):
    """AST 遍历器，收集违规。

    抽成类而非函数，是为了在多个 ``visit_*`` 之间共享违规列表与白名单，
    而不必层层传参。
    """

    def __init__(self, allowed_modules: frozenset[str] | set[str]) -> None:
        self.violations: list[GuardViolation] = []
        self._allowed = {name.lower() for name in allowed_modules}

    # ---------- 导入 ----------
    def visit_Import(self, node: ast.Import) -> None:
        """检查 import 语句。"""
        for alias in node.names:
            self._check_module(alias.name, node.lineno)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        """检查 from ... import 语句。"""
        if node.module:
            self._check_module(node.module, node.lineno)
        self.generic_visit(node)

    def _check_module(self, module: str, line: int) -> None:
        """校验单个模块名。"""
        root = module.split(".")[0].lower()
        if root in DANGEROUS_MODULES:
            self._add(
                CODE_DANGEROUS_IMPORT,
                line,
                f"禁止导入模块 {module}：该模块可访问文件系统、进程或网络",
            )
            return
        if root not in self._allowed:
            self._add(
                CODE_MODULE_NOT_ALLOWED,
                line,
                f"模块 {module} 不在允许导入的白名单内",
            )

    # ---------- 赋值 ----------
    def visit_Assign(self, node: ast.Assign) -> None:
        """检查赋值：识别「把危险内建藏进别名」的写法。

        ``f = eval`` 后再 ``f("1+1")`` 绕开了「直接调用 eval」的检查。
        运行期的受限内建里没有 ``eval``，所以别名同样无效 ——
        但在 L1 拦下能更早给出可读原因。
        """
        value = node.value
        if isinstance(value, ast.Name) and value.id in ALIASABLE_BUILTINS:
            for target in node.targets:
                if isinstance(target, ast.Name):
                    self._add(
                        CODE_DANGEROUS_BUILTIN,
                        node.lineno,
                        f"禁止把内建函数 {value.id} 赋给变量 {target.id}",
                    )
        self.generic_visit(node)

    # ---------- 调用 ----------
    def visit_Call(self, node: ast.Call) -> None:
        """检查函数调用。"""
        func = node.func
        if isinstance(func, ast.Name):
            name = func.id
            if name in DANGEROUS_BUILTINS:
                self._add(
                    CODE_DANGEROUS_BUILTIN,
                    node.lineno,
                    f"禁止调用内建函数 {name}()",
                )
            elif name in DYNAMIC_ATTR_BUILTINS:
                self._check_dynamic_attr(node, name)
        self.generic_visit(node)

    def _check_dynamic_attr(self, node: ast.Call, name: str) -> None:
        """``getattr(x, attr)`` 的 attr 必须是字面量字符串。

        动态属性名可以用来探测 ``__class__`` 等逃逸路径；
        字面量属性名则由属性检查单独把关。
        """
        if len(node.args) < 2:
            return
        attr = node.args[1]
        if isinstance(attr, ast.Constant) and isinstance(attr.value, str):
            if attr.value in DANGEROUS_ATTRIBUTES:
                self._add(
                    CODE_DANGEROUS_ATTRIBUTE,
                    node.lineno,
                    f"禁止访问属性 {attr.value}",
                )
            return
        self._add(
            CODE_DYNAMIC_ATTRIBUTE,
            node.lineno,
            f"禁止动态属性访问 {name}(..., <非字面量>)",
        )

    # ---------- 属性访问 ----------
    def visit_Attribute(self, node: ast.Attribute) -> None:
        """检查属性访问。"""
        if node.attr in DANGEROUS_ATTRIBUTES:
            self._add(
                CODE_DANGEROUS_ATTRIBUTE,
                node.lineno,
                f"禁止访问属性 {node.attr}",
            )
        self.generic_visit(node)

    # ---------- 无限循环 ----------
    def visit_While(self, node: ast.While) -> None:
        """检查 while 循环。

        ``while True`` 与 ``while 1`` 是显式无限循环 —— 沙箱有墙钟超时兜底，
        但这类循环几乎总是 bug 或蓄意跑飞，直接拒绝更省资源。
        """
        test = node.test
        if isinstance(test, ast.Constant) and test.value in (True, 1):
            self._add(
                CODE_INFINITE_LOOP,
                node.lineno,
                "禁止显式无限循环（while True）",
            )
        self.generic_visit(node)

    def _add(self, code: str, line: int, message: str) -> None:
        """登记一条违规。"""
        self.violations.append(GuardViolation(code=code, line=line, message=message))
