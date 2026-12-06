/**
 * 历史会话的交互逻辑。
 *
 * 职责：加载会话列表、切换会话、删除会话、恢复消息历史。
 * **不含任何渲染代码**。
 *
 * **为什么恢复历史时要重置 store**：切换会话等于换了一个上下文 ——
 * 旧的审批待办、旧的路由判定、旧的用量都属于上一个会话，
 * 不清掉会出现「A 会话的审批卡片挂在 B 会话上」。
 */

import { ref } from 'vue'
import { ElMessage } from 'element-plus'

import {
  deleteConversation,
  getConversationMessages,
  listConversations,
} from '@/api/agent'
import type { AgentConversationOut, AgentMessageOut } from '@/api/types'
import { useAgentStore } from '@/stores/agent'

/**
 * 历史会话控制器。
 *
 * @returns 控制器的公开接口
 */
export function useAgentConversations() {
  const store = useAgentStore()

  /** 会话列表。 */
  const conversations = ref<AgentConversationOut[]>([])

  /** 是否正在加载列表。 */
  const loading = ref(false)

  /** 当前正在恢复的会话标识 —— 用来显示加载态。 */
  const restoringId = ref('')

  /**
   * 加载会话列表。
   *
   * **为什么拉不到时不报错**：会话列表是**辅助信息** ——
   * 拉不到只影响「历史面板」，不该影响当前对话。
   */
  async function loadConversations(): Promise<void> {
    loading.value = true
    try {
      conversations.value = await listConversations()
    } catch {
      conversations.value = []
    } finally {
      loading.value = false
    }
  }

  /**
   * 切换到某个会话并恢复其消息历史。
   *
   * @param conversationId 会话标识
   * @returns 是否恢复成功
   */
  async function switchTo(conversationId: string): Promise<boolean> {
    if (!conversationId || restoringId.value) {
      return false
    }
    restoringId.value = conversationId
    try {
      const messages = await getConversationMessages(conversationId)
      if (!messages.length) {
        ElMessage.info('这个会话还没有内容')
        return false
      }
      store.reset()
      store.conversationId = conversationId
      for (const item of messages) {
        store.appendMessage(toRole(item), item.content ?? '')
      }
      return true
    } catch (error) {
      const text = error instanceof Error ? error.message : '加载会话失败'
      ElMessage.error(text)
      return false
    } finally {
      restoringId.value = ''
    }
  }

  /**
   * 删除某个会话。
   *
   * @param conversationId 会话标识
   * @returns 是否删除成功
   */
  async function remove(conversationId: string): Promise<boolean> {
    try {
      await deleteConversation(conversationId)
      conversations.value = conversations.value.filter(
        (item) => item.conversation_id !== conversationId,
      )
      // 删掉的正好是当前会话时，把前端也切到新会话
      if (store.conversationId === conversationId) {
        store.reset()
      }
      ElMessage.success('会话已删除')
      return true
    } catch (error) {
      const text = error instanceof Error ? error.message : '删除会话失败'
      ElMessage.error(text)
      return false
    }
  }

  /**
   * 新建会话。
   *
   * 只是换一个会话标识 —— 消息列表清空，历史保留。
   */
  function startNew(): void {
    store.reset()
  }

  return {
    conversations,
    loadConversations,
    loading,
    remove,
    restoringId,
    startNew,
    switchTo,
  }
}

/**
 * 把后端的角色名转成前端的角色类型。
 *
 * **为什么要转换**：后端可能返回未知的角色名（如工具消息），
 * 直接当 `AgentMessageRole` 用会让类型撒谎。
 */
function toRole(item: AgentMessageOut): 'user' | 'assistant' {
  return item.role === 'user' ? 'user' : 'assistant'
}
