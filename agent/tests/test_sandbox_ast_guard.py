"""AG5 测试：AST 白名单守卫（纯函数，可穷举）。

覆盖：
    - 危险模块导入被拒
    - 非白名单模块被拒
    - 白名单模块放行
    - 危险内建被拒
    - 逃逸属性被拒
    - 动态属性访问被拒
    - 显式死循环被拒
    - 语法错误被拒
    - 正常脚本零违规
"""

from __future__ import annotations

import pytest

from app.sandbox.ast_guard import (
    CODE_DANGEROUS_ATTRIBUTE,
    CODE_DANGEROUS_BUILTIN,
    CODE_DANGEROUS_IMPORT,
    CODE_DYNAMIC_ATTRIBUTE,
    CODE_INFINITE_LOOP,
    CODE_MODULE_NOT_ALLOWED,
    CODE_SYNTAX_ERROR,
    check_source,
)

ALLOWED = frozenset({"json", "math", "re", "datetime", "collections"})


def codes(source: str) -> list[str]:
    """返回源码的违规分类列表。"""
    return [item.code for item in check_source(source, ALLOWED)]


class TestImportGuards:
    """导入白名单。"""

    @pytest.mark.parametrize(
        "module",
        ["os", "sys", "socket", "subprocess", "shutil", "ctypes", "pathlib", "pickle"],
    )
    def test_dangerous_modules_are_rejected(self, module: str) -> None:
        assert CODE_DANGEROUS_IMPORT in codes(f"import {module}")

    def test_dangerous_from_import_is_rejected(self) -> None:
        assert CODE_DANGEROUS_IMPORT in codes("from os import path")

    def test_non_whitelisted_module_is_rejected(self) -> None:
        """不在白名单里的模块也要拒 —— 白名单而非黑名单。"""
        assert CODE_MODULE_NOT_ALLOWED in codes("import numpy")

    @pytest.mark.parametrize("module", ["json", "math", "re", "datetime", "collections"])
    def test_whitelisted_modules_are_allowed(self, module: str) -> None:
        assert codes(f"import {module}") == []

    def test_from_whitelisted_module_is_allowed(self) -> None:
        assert codes("from json import dumps") == []

    def test_dangerous_module_in_dotted_form_is_rejected(self) -> None:
        assert CODE_DANGEROUS_IMPORT in codes("import os.path")


class TestBuiltinGuards:
    """危险内建。"""

    @pytest.mark.parametrize(
        "call",
        ["eval('1')", "exec('x=1')", "compile('1','','eval')", "__import__('os')"],
    )
    def test_dangerous_builtins_are_rejected(self, call: str) -> None:
        assert CODE_DANGEROUS_BUILTIN in codes(call)

    @pytest.mark.parametrize("call", ["globals()", "locals()", "vars()", "input('x')"])
    def test_state_introspection_builtins_are_rejected(self, call: str) -> None:
        assert CODE_DANGEROUS_BUILTIN in codes(call)

    def test_open_is_rejected(self) -> None:
        """``open`` 在 L1 被拒。

        运行期的受限内建里确实没有 ``open``，但让它以
        「NameError: name 'open' is not defined」失败毫无意义 ——
        在 L1 给出可读原因，排查时不会误判为脚本 bug。
        """
        assert CODE_DANGEROUS_BUILTIN in codes("RESULT = open('x.txt')")

    def test_safe_builtins_are_allowed(self) -> None:
        assert codes("print('hi')") == []
        assert codes("len([1,2,3])") == []


class TestAliasGuards:
    """危险内建的别名藏法。"""

    @pytest.mark.parametrize("builtin", ["eval", "exec", "open", "__import__", "compile"])
    def test_aliasing_dangerous_builtin_is_rejected(self, builtin: str) -> None:
        """``f = eval`` 这类「赋值即藏」要拦下来。"""
        assert CODE_DANGEROUS_BUILTIN in codes(f"f = {builtin}\nRESULT = f('1')")

    def test_normal_assignment_is_allowed(self) -> None:
        """普通赋值不能误伤。"""
        assert codes("x = 1\nRESULT = x") == []

    def test_chained_assignment_is_allowed(self) -> None:
        """链式赋值不能误伤。"""
        assert codes("x = y = 1\nRESULT = x + y") == []

    def test_attribute_assignment_is_allowed(self) -> None:
        """属性赋值不能误伤。"""
        assert codes("obj.value = 1") == []


class TestAttributeGuards:
    """逃逸路径。"""

    @pytest.mark.parametrize(
        "expression",
        [
            "x.__class__",
            "x.__mro__",
            "x.__globals__",
            "x.__subclasses__()",
            "x.__dict__",
            "x.__code__",
        ],
    )
    def test_dunder_attributes_are_rejected(self, expression: str) -> None:
        assert CODE_DANGEROUS_ATTRIBUTE in codes(expression)

    def test_getattr_with_dangerous_name_is_rejected(self) -> None:
        assert CODE_DANGEROUS_ATTRIBUTE in codes("getattr(x, '__class__')")

    def test_getattr_with_dynamic_name_is_rejected(self) -> None:
        assert CODE_DYNAMIC_ATTRIBUTE in codes("getattr(x, name)")

    def test_getattr_with_safe_literal_is_allowed(self) -> None:
        assert codes("getattr(x, 'upper')") == []

    def test_normal_attribute_access_is_allowed(self) -> None:
        assert codes("data.keys()") == []


class TestLoopGuards:
    """显式死循环。"""

    def test_while_true_is_rejected(self) -> None:
        assert CODE_INFINITE_LOOP in codes("while True:\n    pass")

    def test_while_one_is_rejected(self) -> None:
        assert CODE_INFINITE_LOOP in codes("while 1:\n    pass")

    def test_conditional_loop_is_allowed(self) -> None:
        """带条件的循环是正常逻辑，不能误伤。"""
        assert codes("while x < 10:\n    x += 1") == []

    def test_for_loop_is_allowed(self) -> None:
        assert codes("for i in range(10):\n    print(i)") == []


class TestSyntaxErrors:
    """语法错误。"""

    def test_syntax_error_is_rejected(self) -> None:
        violations = check_source("def broken(:", ALLOWED)
        assert len(violations) == 1
        assert violations[0].code == CODE_SYNTAX_ERROR


class TestNormalScripts:
    """正常脚本零违规。"""

    def test_representative_script_passes(self) -> None:
        source = (
            "import json\n"
            "import math\n"
            "from datetime import datetime\n"
            "\n"
            "def summarize(items):\n"
            "    return {'count': len(items), 'at': datetime.now().isoformat()}\n"
            "\n"
            "RESULT = summarize(INPUT.get('items', []))\n"
        )
        assert check_source(source, ALLOWED) == []

    def test_class_definition_is_allowed(self) -> None:
        assert codes("class Foo:\n    pass") == []

    def test_comprehension_is_allowed(self) -> None:
        assert codes("RESULT = [x*2 for x in range(10)]") == []

    def test_lambda_is_allowed(self) -> None:
        assert codes("f = lambda x: x + 1") == []
