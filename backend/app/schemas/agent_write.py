"""智能体写操作的内部通道契约（agent → per_doc）。

**这是跨进程契约，两端各有一份实现**：
agent 侧 ``agent/app/tools/write_tools.py`` 产出，
per_doc 侧本模块校验。字段名必须一致 —— 代理层原样转发。

**为什么写操作要走内部通道而不是普通用户接口**（规则 A6）：
普通用户接口靠 session Cookie + CSRF 判定「谁在写」。
agent 不是浏览器，它只有共享密钥。写操作是**不可逆**的
（改了文档就改了），因此必须落在 per_doc 自己的事务与审计里，
不能由 agent 自行决定写不写。

**为什么不把写能力做成 per_doc 的公开 API**：那等于给 agent 一张
「绕过用户身份」的万能写票。内部通道要求共享密钥，
而共享密钥只配在两个服务之间 —— 攻击面被限制在服务端之间。

**契约要点**：

- ``account``：**必须**是发起这次对话的用户账号。
  per_doc 用它做审计与权限判定（规则 A4：透传调用者身份）。
- ``space``：目标文档库标识 —— agent 不猜，由 per_doc 侧解析。
- ``action``：写操作类型 —— 审计按它分类。
- ``version``：乐观锁版本号；不传表示「新建」。

**扩展点**：新增写操作类型只需扩展 ``action`` 的取值，
per_doc 侧在 ``agent_service`` 里加分支。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

# 写操作类型 —— 与 agent 侧 `app/tools/write_tools.py` 一致
ACTION_CREATE_DOCUMENT = "create_document"
ACTION_UPDATE_DOCUMENT = "update_document"
ACTION_APPEND_SECTION = "append_section"
ACTION_RENAME_DOCUMENT = "rename_document"
ACTION_MOVE_DOCUMENT = "move_document"
ACTION_DELETE_DOCUMENT = "delete_document"

# 合法写操作
VALID_ACTIONS: tuple[str, ...] = (
    ACTION_CREATE_DOCUMENT,
    ACTION_UPDATE_DOCUMENT,
    ACTION_APPEND_SECTION,
    ACTION_RENAME_DOCUMENT,
    ACTION_MOVE_DOCUMENT,
    ACTION_DELETE_DOCUMENT,
)

# 破坏性操作 —— 需要在审批卡片上额外提示（方案 §9 Q7：允许，但单独提示）
DESTRUCTIVE_ACTIONS: tuple[str, ...] = (
    ACTION_DELETE_DOCUMENT,
    ACTION_MOVE_DOCUMENT,
)


class AgentWriteRequest(BaseModel):
    """一次写操作请求。

    Attributes:
        action: 写操作类型。
        account: 发起对话的用户账号 —— 审计与权限判定的依据。
        space: 目标文档库标识。
        document_name: 文档名称（新建 / 改名时必填）。
        markdown: 文档正文。
        parent_id: 父节点 id；为空表示挂在根下（新建时用）。
        target_parent_id: 目标父节点 id（移动时用）。
        document_id: 目标文档 id（更新 / 追加 / 改名 / 移动 / 删除时必填）。
        version: 乐观锁版本号；不传表示不校验。
        request_id: 幂等键 —— 同一请求重复提交只写一次。
    """

    action: str = Field(min_length=1, max_length=32)
    account: str = Field(min_length=1, max_length=51)
    space: str = Field(min_length=1, max_length=64)
    document_name: str | None = Field(default=None, max_length=255)
    markdown: str = Field(default="", max_length=2_000_000)
    parent_id: int | None = Field(default=None, ge=0)
    target_parent_id: int | None = Field(default=None, ge=0)
    document_id: int | None = Field(default=None, ge=1)
    version: int | None = Field(default=None, ge=1)
    request_id: str = Field(default="", max_length=64)

    def validate_action(self) -> str:
        """校验写操作类型。

        Returns:
            归一化后的类型。

        Raises:
            ValueError: 类型非法。
        """
        normalized = self.action.strip().lower()
        if normalized not in VALID_ACTIONS:
            raise ValueError(f"action 只能是 {'/'.join(VALID_ACTIONS)} 之一")
        return normalized


class AgentWriteOut(BaseModel):
    """写操作响应。

    Attributes:
        success: 是否写入成功。
        document_id: 写入的文档 id。
        document_name: 写入的文档名称。
        version: 写入后的版本号。
        log_id: 审计记录 id。
        removed_count: 删除操作时被移除的节点数（含后代）。
        parent_id: 移动后的父节点 id。
        message: 失败时的可读提示。
    """

    success: bool = Field(description="是否写入成功")
    document_id: int | None = Field(default=None, description="文档 id")
    document_name: str | None = Field(default=None, description="文档名称")
    version: int | None = Field(default=None, description="写入后的版本号")
    log_id: int | None = Field(default=None, description="审计记录 id")
    removed_count: int | None = Field(default=None, description="删除的节点数（含后代）")
    parent_id: int | None = Field(default=None, description="移动后的父节点 id")
    message: str | None = Field(default=None, description="失败提示")


__all__ = [
    "ACTION_APPEND_SECTION",
    "ACTION_CREATE_DOCUMENT",
    "ACTION_DELETE_DOCUMENT",
    "ACTION_MOVE_DOCUMENT",
    "ACTION_RENAME_DOCUMENT",
    "ACTION_UPDATE_DOCUMENT",
    "AgentWriteOut",
    "AgentWriteRequest",
    "DESTRUCTIVE_ACTIONS",
    "VALID_ACTIONS",
]
