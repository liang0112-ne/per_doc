/**
 * 智能体接口。
 *
 * 前端**只与 per_doc 交互**，不直连 agent 服务 ——
 * agent 服务只信任来自 per_doc 的请求（边界规则 A5），
 * 权限判定也只有 per_doc 一处实现（A10）。
 *
 * **SSE 为什么不用 axios**：axios 的浏览器适配器基于 XHR，
 * XHR 不支持响应流式读取；`fetch` 有 `ReadableStream` 才能逐块拿。
 * 因此对话接口走原生 `fetch`，其余接口仍走 `http` 实例
 * （统一解包、统一错误处理、统一 CSRF）。
 */

import { get, post, del } from './http'
import type {
  AgentApprovalOut,
  AgentConversationOut,
  AgentMessageOut,
  AgentSource,
  AgentSummaryOut,
} from './types'

/** 对话请求体。 */
export interface AgentChatRequest {
  /** 会话标识 —— 多轮记忆的锚点 */
  conversation_id: string
  /** 用户提问原文 */
  message: string
  /** 智能体名；省略时由后端解析 */
  agent?: string
  /** 限定的文档库标识 */
  space?: string
  /** 单次请求的写模式覆盖 */
  write_mode?: string
}

/** 审批决策请求体。 */
export interface AgentApprovalSubmit {
  conversation_id: string
  decisions: Array<{
    request_id: string
    decision: 'approve' | 'edit' | 'reject'
    args?: Record<string, unknown>
    message?: string
  }>
}

/** SSE 事件类型 —— 与后端 `docs/modules/AGENT.md` 的事件表一致。 */
export type AgentStreamEventType =
  | 'token'
  | 'citations'
  | 'tool_call'
  | 'approval_required'
  | 'usage'
  | 'routing'
  | 'done'
  | 'error'

/** SSE 事件负载。 */
export interface AgentStreamEvent {
  type: AgentStreamEventType
  /** token 事件的文本 */
  text?: string
  /** 引用来源 */
  sources?: AgentSource[]
  /** 工具调用名 */
  name?: string
  /** 工具调用参数；`approval_required` 事件里是待审批的工具参数 */
  args?: Record<string, unknown>
  /** 审批单号 */
  request_id?: string
  /** 待审批的工具名 */
  tool?: string
  /** 审批说明 */
  description?: string
  /** 发起审批时生效的写模式 */
  write_mode?: string
  /** 审批单过期时间戳 */
  expires_at?: number
  /** 剩余有效秒数 */
  remaining_seconds?: number
  /** 审批操作的人话名称（如「新建文档」） */
  action_label?: string
  /** 审批操作的人话摘要（改哪个文档、改成什么） */
  preview?: string
  /** 是否是破坏性操作（前端要额外醒目提示） */
  destructive?: boolean
  /** 路由判定：本轮由哪个智能体接的 */
  agent?: string
  /** 路由判定理由 */
  reason?: string
  /** 本轮输入 token 数 */
  input_tokens?: number
  /** 本轮输出 token 数 */
  output_tokens?: number
  /** 本轮总 token 数 */
  total_tokens?: number
  /** 模型调用次数 */
  calls?: number
  /** 用量是否为估算值（端点不返回真实 usage 时） */
  estimated?: boolean
  /** 错误码 */
  code?: number
  /** 错误提示 */
  message?: string
  /** 本轮是否因等待审批而中断 */
  interrupted?: boolean
}

/** 列出可用智能体。 */
export function listAgents(): Promise<AgentSummaryOut[]> {
  return get<AgentSummaryOut[]>('/agent/agents')
}

/** 列出当前用户的待审批。 */
export function listPendingApprovals(): Promise<AgentApprovalOut[]> {
  return get<AgentApprovalOut[]>('/agent/approvals')
}

/** 提交审批决策。 */
export function submitApprovals(
  payload: AgentApprovalSubmit,
): Promise<AgentApprovalOut[]> {
  return post<AgentApprovalOut[]>('/agent/approvals', payload)
}

/** 列出当前用户的会话。 */
export function listConversations(): Promise<AgentConversationOut[]> {
  return get<AgentConversationOut[]>('/agent/conversations')
}

/** 取某个会话的消息历史。 */
export function getConversationMessages(
  conversationId: string,
): Promise<AgentMessageOut[]> {
  return get<AgentMessageOut[]>(
    `/agent/conversations/${encodeURIComponent(conversationId)}/messages`,
  )
}

/** 删除某个会话。 */
export function deleteConversation(
  conversationId: string,
): Promise<{ success: boolean; removed: boolean }> {
  return del<{ success: boolean; removed: boolean }>(
    `/agent/conversations/${encodeURIComponent(conversationId)}`,
  )
}

/**
 * 发起流式对话，逐块回调 SSE 事件。
 *
 * @param payload 对话请求体
 * @param onEvent 事件回调
 * @param signal 取消信号（组件卸载时中断请求）
 * @throws 请求失败时抛出后端的错误信息
 */
export async function streamChat(
  payload: AgentChatRequest,
  onEvent: (event: AgentStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(resolveChatUrl(), {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    },
    body: JSON.stringify(payload),
    signal,
  })

  if (!response.ok) {
    throw new Error(await readErrorMessage(response))
  }
  if (!response.body) {
    throw new Error('浏览器不支持流式响应')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  for (;;) {
    const { done, value } = await reader.read()
    if (done) {
      break
    }
    buffer += decoder.decode(value, { stream: true })

    // SSE 以空行分隔事件；最后一段可能不完整，留到下一轮
    const parts = buffer.split('\n\n')
    buffer = parts.pop() ?? ''
    for (const part of parts) {
      const event = parseSseFrame(part)
      if (event) {
        onEvent(event)
      }
    }
  }

  // 流结束时可能还有残留的一段
  const tail = parseSseFrame(buffer)
  if (tail) {
    onEvent(tail)
  }
}

/**
 * 解析一帧 SSE。
 *
 * @param frame 帧文本
 * @returns 事件对象；不是有效帧时返回 null
 */
function parseSseFrame(frame: string): AgentStreamEvent | null {
  const lines = frame.split('\n')
  let type = ''
  const dataLines: string[] = []

  for (const line of lines) {
    if (line.startsWith('event:')) {
      type = line.slice(6).trim()
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).trim())
    }
  }

  if (!dataLines.length) {
    return null
  }

  try {
    const parsed = JSON.parse(dataLines.join('\n')) as AgentStreamEvent
    // 事件类型以 event 字段为准；缺失时退回负载里的 type
    return type ? { ...parsed, type: type as AgentStreamEventType } : parsed
  } catch {
    return null
  }
}

/**
 * 拼接聊天接口地址。
 *
 * 走与 axios 一致的 baseURL 逻辑 —— 浏览器默认相对路径 `/api`，
 * 由 Vite 代理转发到后端。
 */
function resolveChatUrl(): string {
  const configured = import.meta.env?.VITE_API_BASE
  return `${configured || '/api'}/agent/chat`
}

/**
 * 从错误响应里提取可读提示。
 *
 * 后端统一返回 `{ code, message, detail }`；非该结构退化为通用文案。
 */
async function readErrorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { message?: string }
    return body.message || '智能体服务暂时不可用'
  } catch {
    return '智能体服务暂时不可用'
  }
}
