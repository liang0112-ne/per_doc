"""agent 服务业务异常。

与 per_doc 后端的 ``app.core.exceptions`` **刻意保持结构相似但不共享代码** ——
两者是独立进程、独立依赖的独立应用（规则 A1），共享一份异常基类反而制造耦合。

约定：
    业务异常只抛这里的类型，不感知 HTTP；由 ``app.main`` 注册的全局处理器
    统一转换为 ``{code, message, detail}`` 响应体。
"""

from __future__ import annotations

from typing import Any


class AgentError(Exception):
    """业务异常基类。

    Attributes:
        code: 业务错误码，随响应体返回给调用方。
        message: 面向用户的中文提示。
        detail: 可选的补充信息（不包含堆栈、密钥等内部细节）。
    """

    code = 1000
    message = "操作失败"
    http_status = 400

    def __init__(self, message: str | None = None, detail: Any = None) -> None:
        resolved = message or self.message
        super().__init__(resolved)
        self.message = resolved
        self.detail = detail

    def to_dict(self) -> dict[str, Any]:
        """转换为响应体结构。"""
        return {"code": self.code, "message": self.message, "detail": self.detail}


class ValidationError(AgentError):
    """入参或业务规则校验不通过。"""

    code = 4000
    message = "参数校验失败"


class AuthError(AgentError):
    """服务间鉴权失败：缺少或错误的共享密钥。"""

    code = 4010
    message = "服务间鉴权失败"
    http_status = 401


class PermissionError(AgentError):  # noqa: A001 - 语义化命名，覆盖内置 PermissionError
    """已鉴权但无权执行目标操作。"""

    code = 4030
    message = "没有操作权限"
    http_status = 403


class NotFoundError(AgentError):
    """目标资源不存在（智能体 / 会话 / Skill 等）。"""

    code = 4004
    message = "资源不存在"
    http_status = 404


class ConflictError(AgentError):
    """资源状态冲突，例如审批已被处理过。"""

    code = 4009
    message = "资源冲突"
    http_status = 409


class UpstreamError(AgentError):
    """上游依赖不可用：per_doc 后端连接失败、模型端点报错等。

    这类错误对用户可读为「智能体服务暂时不可用」，但**不暴露内部细节**
    （上游 URL、密钥、堆栈一律不透传）。
    """

    code = 5020
    message = "上游服务暂时不可用"
    http_status = 502


class ModelError(AgentError):
    """模型调用失败：鉴权失败、参数错误、上下文超长等。"""

    code = 5003
    message = "模型调用失败"
    http_status = 502


class SandboxError(AgentError):
    """沙箱拒绝或执行失败。

    区分「被策略拒绝」与「运行异常」由 ``detail`` 标注，便于前端区分提示语。
    """

    code = 5005
    message = "脚本执行被拒绝"
    http_status = 400
