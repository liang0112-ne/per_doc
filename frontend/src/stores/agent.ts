/**
 * 智能体对话状态。
 *
 * 职责边界：只维护「对话消息流」与「审批待办」，
 * 不负责发起请求（请求在 composable 里），也不负责渲染。
 *
 * **为什么用 store 而不是纯 composable**：
 * 审批卡片需要在「流式过程中」出现、在「用户点了同意之后」消失，
 * 而流的生命周期跨越组件的重新渲染。用 store 让这些状态有单一归属，
 * 避免组件局部状态与流状态各说各话。
 *
 * **为什么消息带 id**：流式过程中消息会被持续追加 token，
 * 用数组下标当 key 会在重排时错位（前端规则 §4.2）。
 */

import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import type {
  AgentApprovalOut,
  AgentSource,
  AgentSummaryOut,
} from '@/api/types'

/** 消息角色。 */
export type AgentMessageRole = 'user' | 'assistant'

/** 本轮的路由判定。 */
export interface AgentRouting {
  /** 本轮由哪个智能体接的 */
  agent: string
  /** 判定理由 */
  reason: string
}

/** 本轮的 token 用量。 */
export interface AgentUsage {
  input_tokens: number
  output_tokens: number
  total_tokens: number
  /** 模型调用次数 */
  calls: number
  /** 用量是否为估算值 */
  estimated: boolean
}

/** 一条对话消息。 */
export interface AgentMessage {
  /** 唯一标识 —— 用它做列表 key，不��用数组下标。 */
  id: string
  role: AgentMessageRole
  /** 正文（助手消息在流式过程中会持续增长） */
  content: string
  /** 引用来源 */
  sources: AgentSource[]
  /** 待审批信息；非空表示这条消息在等审批 */
  approval: AgentApprovalOut | null
  /** 这条消息的审批是否已决策（决策后卡片保留，供核对落库结果） */
  decided: boolean
  /** 出错时的提示 */
  error: string
  /** 是否仍在流式输出中 */
  streaming: boolean
}

/** store 内部状态。 */
export const useAgentStore = defineStore('agent', () => {
  /** 会话标识 —— 多轮记忆的锚点。 */
  const conversationId = ref('')

  /** 消息列表。 */
  const messages = ref<AgentMessage[]>([])

  /** 当前是否正在流式输出。 */
  const streaming = ref(false)

  /** 可用智能体清单。 */
  const agents = ref<AgentSummaryOut[]>([])

  /**
   * 当前选中的智能体名。
   *
   * **为什么它可以是空串**：空串表示「**没有显式选择**」——
   * 此时由后端的路由层决定用哪个智能体。
   * 一旦用户手动选过，就一直尊重用户的选择（路由不该抢方向盘）。
   */
  const agentName = ref('')

  /**
   * 用户是否**显式**选过智能体。
   *
   * **为什么不能靠 ``agentName`` 是否为空来判断**：清单加载后我们会把
   * 第一个智能体填进 ``agentName`` 作为展示默认值。若用「非空」判断，
   * 就会变成「永远算显式选择」—— 路由层从此再也没机会工作。
   */
  const agentExplicit = ref(false)

  /** 待审批列表（跨消息汇总，便于顶栏角标展示）。 */
  const pendingApprovals = ref<AgentApprovalOut[]>([])

  /** 错误提示。 */
  const errorMessage = ref('')

  /** 本轮的路由判定。 */
  const routing = ref<AgentRouting | null>(null)

  /** 本轮的 token 用量。 */
  const usage = ref<AgentUsage | null>(null)

  /** 是否存在待审批项。 */
  const hasPendingApproval = computed(() => pendingApprovals.value.length > 0)

  /** 是否处于「等待审批」状态 —— 此时输入框应禁用。 */
  const isAwaitingApproval = computed(() => hasPendingApproval.value)

  /**
   * 确保会话标识存在。
   *
   * 首次进入页面时生成一个；已有会话则沿用 ——
   * 换掉它就等于换了一个新会话，多轮记忆会断。
   */
  function ensureConversation(): string {
    if (!conversationId.value) {
      conversationId.value = `c-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
    }
    return conversationId.value
  }

  /** 追加一条消息。 */
  function appendMessage(role: AgentMessageRole, content: string): AgentMessage {
    const message: AgentMessage = {
      id: `m-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`,
      role,
      content,
      sources: [],
      approval: null,
      decided: false,
      error: '',
      streaming: false,
    }
    messages.value.push(message)
    return message
  }

  /**
   * 取最后一条助手消息。
   *
   * 流式输出期间 token 会持续追加到它身上 —— 前端不应靠「最后一条是不是助手」
   * 来猜，这里给一个明确的入口。
   */
  function lastAssistantMessage(): AgentMessage | null {
    for (let index = messages.value.length - 1; index >= 0; index -= 1) {
      const item = messages.value[index]
      if (item.role === 'assistant') {
        return item
      }
    }
    return null
  }

  /**
   * 记录一条待审批。 */
  function setApproval(approval: AgentApprovalOut): void {
    const target = lastAssistantMessage()
    if (target) {
      target.approval = approval
    }
    if (!pendingApprovals.value.some((item) => item.request_id === approval.request_id)) {
      pendingApprovals.value.push(approval)
    }
  }

  /**
   * 用户切换了智能体（**显式选择**）。
   *
   * **为什么要单独一个动作而不是直接改 ``agentName``**：
   * 改成「显式选择」会影响下一轮请求是否携带 ``agent`` 参数 ——
   * 显式选了就要带上（不再让路由抢），没选过就不带（交给路由）。
   * 这两件事必须由**同一个动作**触发，否则会出现
   * 「界面上选了 A，请求里却没带 A」。
   *
   * @param name 智能体名；空串表示「交回给路由」
   */
  function selectAgent(name: string): void {
    agentName.value = name
    agentExplicit.value = Boolean(name)
  }

  /** 移除一条待审批（决策已提交）。 */
  function removeApproval(requestId: string): void {
    pendingApprovals.value = pendingApprovals.value.filter(
      (item) => item.request_id !== requestId,
    )
    for (const message of messages.value) {
      if (message.approval?.request_id === requestId) {
        message.approval = null
      }
    }
  }

  /**
   * 把一条审批标记为**已决策**（保留卡片与权威 diff）。
   *
   * **为什么不直接移除**：用户提交决策后仍应能核对
   * 「我批的到底落库了什么」—— 服务端回传的审批单里带着**权威 diff**
   * （模型原本要的 vs 实际落库用的）。直接移除卡片会把这个信息丢掉，
   * 用户只能刷新页面去别处找。
   *
   * @param approval 服务端回传的已决策审批单
   */
  function markApprovalDecided(approval: AgentApprovalOut): void {
    const target = messages.value.find(
      (item) => item.approval?.request_id === approval.request_id,
    )
    if (target) {
      target.approval = { ...target.approval, ...approval }
      target.decided = true
    }
    pendingApprovals.value = pendingApprovals.value.filter(
      (item) => item.request_id !== approval.request_id,
    )
  }

  /** 清空会话（换新会话标识）。 */
  function reset(): void {
    messages.value = []
    pendingApprovals.value = []
    errorMessage.value = ''
    streaming.value = false
    routing.value = null
    usage.value = null
    conversationId.value = ''
  }

  return {
    agentExplicit,
    agentName,
    agents,
    conversationId,
    errorMessage,
    hasPendingApproval,
    isAwaitingApproval,
    messages,
    pendingApprovals,
    routing,
    streaming,
    usage,
    appendMessage,
    ensureConversation,
    lastAssistantMessage,
    markApprovalDecided,
    removeApproval,
    reset,
    selectAgent,
    setApproval,
  }
})
