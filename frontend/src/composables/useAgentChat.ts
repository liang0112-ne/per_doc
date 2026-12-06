/**
 * 智能体对话的交互逻辑。
 *
 * 职责：把「用户输入 → 流式事件 → store 状态」这条链路串起来，
 * 并处理审批决策的提交。**不含任何渲染代码**。
 *
 * **为什么流式要用 `AbortController`**：用户切换页面时必须中断请求 ——
 * 否则后端还在跑模型，白烧 token；而中断后 agent 服务那边
 * 仍会走完审批挂起逻辑，不会留下悬挂状态。
 *
 * **为什么审批提交后不立即结束流**：审批决策提交给 agent 服务后，
 * 恢复执行的结果是通过 agent 服务**重新发起**的恢复流返回的。
 * 这里不合并两段流 —— 简化心智模型：审批是一次独立动作。
 */

import { onBeforeUnmount, ref } from 'vue'
import { ElMessage } from 'element-plus'

import {
  listAgents,
  listPendingApprovals,
  streamChat,
  submitApprovals,
  type AgentStreamEvent,
} from '@/api/agent'
import { useAgentStore, type AgentMessage } from '@/stores/agent'

/**
 * 对话交互控制器。
 *
 * @returns 控制器的公开接口
 */
export function useAgentChat() {
  const store = useAgentStore()

  /** 当前请求的中断句柄。 */
  const abortController = ref<AbortController | null>(null)

  /** 是否正在加载智能体清单。 */
  const loadingAgents = ref(false)

  /** 加载可用智能体清单。 */
  async function loadAgents(): Promise<void> {
    loadingAgents.value = true
    try {
      const list = await listAgents()
      store.agents = list
      // **只填展示默认值，不算「显式选择」**：用户没选过时，
      // 该用哪个智能体由后端的路由层判定 —— 前端擅自替它决定，
      // 路由层就永远没机会工作（而路由判定的价值恰恰在于
      // 「不用每次都手工选」）。
      if (!store.agentName && list.length) {
        store.agentName = list[0].name
      }
    } catch {
      // 清单拉不到不阻断页面 —— 用户仍可手动输入问题
      store.agents = []
    } finally {
      loadingAgents.value = false
    }
  }

  /** 拉取当前用户的待审批。 */
  async function loadPendingApprovals(): Promise<void> {
    try {
      store.pendingApprovals = await listPendingApprovals()
    } catch {
      store.pendingApprovals = []
    }
  }

  /**
   * 发送一条消息。
   *
   * @param text 用户输入
   * @returns 发送是否成功发起
   */
  async function send(text: string): Promise<boolean> {
    const content = text.trim()
    if (!content || store.streaming) {
      return false
    }

    const conversationId = store.ensureConversation()
    store.appendMessage('user', content)
    const reply = store.appendMessage('assistant', '')
    reply.streaming = true
    store.streaming = true
    store.errorMessage = ''

    abortController.value = new AbortController()
    try {
      await streamChat(
        {
          conversation_id: conversationId,
          message: content,
          // **只在用户显式选过时才带 agent**：不带就是「交给路由判定」。
          // 用户手动选过一次之后就一直尊重那个选择（方案 §8 R9：
          // 前端显示判定结果并允许一键切换 —— 但切换之后不该再被抢）。
          agent: store.agentExplicit ? store.agentName : undefined,
        },
        (event) => applyEvent(event, reply),
        abortController.value.signal,
      )
      return true
    } catch (error) {
      if (isAbortError(error)) {
        // 用户主动中断：不算错误，但要把气泡收尾
        reply.streaming = false
        if (!reply.content) {
          reply.content = '（已取消）'
        }
        return false
      }
      const message = error instanceof Error ? error.message : '智能体服务暂时不可用'
      store.errorMessage = message
      reply.error = message
      reply.streaming = false
      ElMessage.error(message)
      return false
    } finally {
      reply.streaming = false
      store.streaming = false
      abortController.value = null
    }
  }

  /** 中断当前流式输出。 */
  function abort(): void {
    abortController.value?.abort()
  }

  /**
   * 提交审批决策。
   *
   * @param requestId 审批单号
   * @param decision 决策类型
   * @param args 修改后的参数（仅 edit 需要）
   * @param message 驳回理由
   */
  async function decide(
    requestId: string,
    decision: 'approve' | 'edit' | 'reject',
    args?: Record<string, unknown>,
    message?: string,
  ): Promise<void> {
    const conversationId = store.ensureConversation()
    try {
      const results = await submitApprovals({
        conversation_id: conversationId,
        decisions: [
          {
            request_id: requestId,
            decision,
            args,
            message,
          },
        ],
      })
      // 服务端回的是**已决策**的审批单 —— 其中带权威 diff
      // （「模型原本要的」vs「实际落库用的」）。
      // 用户提交后仍应能核对「我批的到底落库了什么」，所以不清卡片，
      // 而是把决策结果回填进去。
      const decided = results?.find((item) => item.request_id === requestId)
      if (decided) {
        store.markApprovalDecided(decided)
      } else {
        store.removeApproval(requestId)
      }
      ElMessage.success(
        decision === 'approve' ? '已批准' : decision === 'edit' ? '已按修改后的参数执行' : '已拒绝',
      )
    } catch (error) {
      const text = error instanceof Error ? error.message : '提交审批失败'
      ElMessage.error(text)
    }
  }

  /** 组件卸载时中断请求，避免泄漏。 */
  onBeforeUnmount(() => {
    abortController.value?.abort()
  })

  /**
   * 处理一个流式事件。
   *
   * @param event 事件
   * @param reply 本轮的助手消息
   */
  function applyEvent(event: AgentStreamEvent, reply: AgentMessage): void {
    switch (event.type) {
      case 'token':
        reply.content += event.text ?? ''
        break
      case 'citations':
        if (event.sources?.length) {
          reply.sources = event.sources
        }
        break
      case 'approval_required':
        if (event.request_id) {
          store.setApproval({
            request_id: event.request_id,
            tool: event.tool ?? '',
            // 审批人要看的就是模型给的参数 —— 丢掉的话卡片上只剩空 JSON，
            // 审批就失去了意义（人无法判断这次写入是否合理）。
            args: event.args ?? {},
            description: event.description ?? '',
            // 人话摘要与操作名：审批卡片上写「create_document」没人看得懂。
            action_label: event.action_label ?? '',
            preview: event.preview ?? '',
            destructive: event.destructive ?? false,
            write_mode: event.write_mode ?? '',
            expires_at: event.expires_at ?? 0,
            remaining_seconds: event.remaining_seconds ?? 0,
            changed: true,
          })
        }
        break
      case 'routing':
        // 路由判定：让用户知道「这轮由谁接的、为什么」
        store.routing = {
          agent: event.agent ?? '',
          reason: event.reason ?? '',
        }
        break
      case 'usage':
        store.usage = {
          input_tokens: event.input_tokens ?? 0,
          output_tokens: event.output_tokens ?? 0,
          total_tokens: event.total_tokens ?? 0,
          calls: event.calls ?? 0,
          estimated: event.estimated ?? false,
        }
        break
      case 'error':
        store.errorMessage = event.message ?? '智能体执行失败'
        break
      default:
        break
    }
  }

  return {
    abort,
    decide,
    loadAgents,
    loadPendingApprovals,
    loadingAgents,
    send,
  }
}

/** 判断异常是否是「主动中断」。 */
function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}
