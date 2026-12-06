"""沙箱层：AST 守卫 + 策略 + 子进程后端。

**安全边界（规则 A11）**：本层不是对抗性安全边界，详见 ``base`` 模块说明。

扩展点：``SandboxBackend`` 是 Protocol，M2 可加 Docker 后端并通过注册表切换。
"""

from __future__ import annotations
