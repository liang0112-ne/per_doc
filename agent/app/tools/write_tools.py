"""per_doc 的写工具：新建 / 更新 / 追加。

**规则 A6**：写操作**必须**经 per_doc 的内部通道落库，强制审计。
agent 侧**不直接写库**，也不自行判断「能不能写」——
它只提出请求，per_doc 在自己的事务里判定权限并落审计。

**规则 A10：写模式由 per_doc 最终裁决**。agent 侧的工具**不实现**写模式分支 ——
那会变成第二套裁决口径。写模式的作用是「挂起等待人工审批」，
由中间件（``WriteApprovalMiddleware``）实现，而不是由工具实现。

**为什么账号在装配时绑定而不是运行时取**：写操作必须落到一个
**真实的用户账号**上（审计与权限判定都靠它）。
账号来自本轮对话的调用者，因此工具是**按请求装配**的 ——
这与「按请求装配客户端并透传 Cookie」是同一件事，
都是为了让「这次对话是谁在说话」在整条链路上保持一致。
"""

from __future__ import annotations

import json
import logging
from typing import Any

from langchain_core.tools import BaseTool, tool

from app.integrations.per_doc_client import PerDocClient

logger = logging.getLogger(__name__)

# 内部通道的写接口路径
WRITE_PATH = "/api/internal/agent/write"

# 全部写工具名 —— 与 ``build_write_tools`` 返回的工具一一对应。
#
# **为什么单独列一份清单**：运行时服务要判断「某个智能体是否声明了写工具」，
# 而注册表里的副作用标记是**装配时**写进去的 ——
# 在写工具尚未装配时查注册表，永远查不到（首次请求时注册表还是空的）。
# 因此这里提供一份**静态清单**作为判定依据。
#
# 改写工具集时必须同步这份清单，否则会出现「定义了却挂不上」
# 或「挂上了但没定义」的错配。
WRITE_TOOL_NAMES: tuple[str, ...] = (
    "create_document",
    "update_document",
    "append_section",
    "rename_document",
    "move_document",
    "delete_document",
)


def _as_json(payload: Any) -> str:
    """把结果渲染成 JSON 文本（给模型看）。

    Args:
        payload: 任意可序列化对象。

    Returns:
        JSON 文本。
    """
    try:
        return json.dumps(payload, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return json.dumps({"success": False, "error": "结果无法序列化"}, ensure_ascii=False)


def _error(message: str) -> str:
    """构造统一的错误响应。

    Args:
        message: 错误说明。

    Returns:
        JSON 文本。
    """
    return json.dumps({"success": False, "error": message}, ensure_ascii=False)


def build_write_tools(client: PerDocClient, account: str) -> list[BaseTool]:
    """构造全部写工具。

    **为什么要走「带服务密钥」的客户端**：内部通道要求共享密钥，
    而普通用户接口靠 Cookie。写操作同时带服务密钥与调用者账号 ——
    服务密钥证明「这是 agent 发的」，账号证明「这是谁发的」（审计用）。

    Args:
        client: per_doc 客户端（带服务密钥）。
        account: 发起者账号（审计与权限判定用）。

    Returns:
        工具列表。
    """
    @tool
    def create_document(
        space: str,
        document_name: str,
        markdown: str,
        parent_id: int = 0,
    ) -> str:
        """在指定文档库中**新建**一篇文档。

        参数：
        - space: 文档库标识（短标识）。
        - document_name: 文档名称。
        - markdown: 文档正文（Markdown）。
        - parent_id: 父节点 id；0 表示挂在根下。
        """
        return _perform(
            client,
            action="create_document",
            account=account,
            space=space,
            document_name=document_name,
            markdown=markdown,
            parent_id=parent_id,
        )

    @tool
    def update_document(
        space: str,
        document_id: int,
        markdown: str,
        document_name: str = "",
    ) -> str:
        """**覆盖**一篇文档的正文。

        参数：
        - space: 文档库标识。
        - document_id: 目标文档 id。
        - markdown: 新的完整正文（**会覆盖原有内容**）。
        - document_name: 新名称；留空表示不改名。

        注意：这是**整体替换**，不是追加 —— 想保留原有内容请先 get_document 读出来再拼接。
        """
        return _perform(
            client,
            action="update_document",
            account=account,
            space=space,
            document_id=document_id,
            markdown=markdown,
            document_name=document_name or None,
        )

    @tool
    def append_section(space: str, document_id: int, markdown: str) -> str:
        """在文档**末尾追加**一节内容，不影响已有正文。

        适合「补充一节说明」这类增量写入。
        若要修改中间某段内容，请用 update_document。

        参数：
        - space: 文档库标识。
        - document_id: 目标文档 id。
        - markdown: 要追加的 Markdown 内容。
        """
        return _perform(
            client,
            action="append_section",
            account=account,
            space=space,
            document_id=document_id,
            markdown=markdown,
        )

    @tool
    def rename_document(space: str, document_id: int, document_name: str) -> str:
        """**重命名**一篇文档（不改正文）。

        什么时候用我：
        - 「把《旧名字》改名为《新名字》」；
        - 标题需要规范化（如统一加前缀）。

        什么时候别用我：
        - 想改正文内容 → 用 update_document；
        - 想改的是目录结构位置 → 用 move_document。

        参数：
        - space: 文档库标识。
        - document_id: 目标文档 id。
        - document_name: 新名称（不能为空）。
        """
        return _perform(
            client,
            action="rename_document",
            account=account,
            space=space,
            document_id=document_id,
            document_name=document_name,
        )

    @tool
    def move_document(space: str, document_id: int, target_parent_id: int) -> str:
        """把一篇文档**移动到另一个父节点下**（调整目录结构）。

        **破坏性操作**：会改变文档在树中的位置。
        目标父节点不能是文档自身或它的后代（会形成环）。

        参数：
        - space: 文档库标识。
        - document_id: 要移动的文档 id。
        - target_parent_id: 目标父节点 id；0 表示移到顶层。
        """
        return _perform(
            client,
            action="move_document",
            account=account,
            space=space,
            document_id=document_id,
            target_parent_id=target_parent_id,
        )

    @tool
    def delete_document(space: str, document_id: int) -> str:
        """**删除**一篇文档及其全部子文档。

        **破坏性且不可撤销**：会连同该文档下的所有后代节点一起删除。
        只在用户明确要求删除时使用；不确定时先问一句。
        删除会留审计记录（谁在什么时候删了什么）。

        参数：
        - space: 文档库标识。
        - document_id: 要删除的文档 id。
        """
        return _perform(
            client,
            action="delete_document",
            account=account,
            space=space,
            document_id=document_id,
        )

    return [
        create_document,
        update_document,
        append_section,
        rename_document,
        move_document,
        delete_document,
    ]


def _perform(
    client: PerDocClient,
    *,
    action: str,
    account: str,
    space: str,
    request_id: str = "",
    **fields: Any,
) -> str:
    """发起一次写操作。

    Args:
        client: per_doc 客户端。
        action: 写操作类型。
        account: 发起者账号。
        space: 文档库标识。
        request_id: 幂等键。
        **fields: 其余字段。

    Returns:
        JSON 文本（给模型看）。
    """
    if not space or not str(space).strip():
        return _error("缺少文档库标识")

    payload = {
        "action": action,
        "account": account,
        "space": space,
        "request_id": request_id,
        **fields,
    }
    try:
        response = client.post_json(WRITE_PATH, json_body=payload)
    except Exception as exc:  # noqa: BLE001 - 工具失败要给出可读原因
        logger.warning("写操作失败 (action=%s)：%s", action, type(exc).__name__)
        return _error("写入失败，请检查文档库标识与权限后重试")

    if not isinstance(response, dict):
        return _error("写入接口返回了非法响应")
    return _as_json({"success": bool(response.get("success")), **response})


__all__ = ["WRITE_PATH", "WRITE_TOOL_NAMES", "build_write_tools"]
