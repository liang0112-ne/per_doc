<script setup lang="ts">
/**
 * 智能体对话页。
 *
 * 独立页面（不进阅读页 / 编辑页）——
 * 对话是一个**长驻的工作区**，与「看文档」「改文档」是两种心智，
 * 塞进同一个页面会让两边都别扭。
 *
 * 组成：顶栏 + 消息流 + 输入区。
 * 消息流里的助手气泡支持 Markdown 渲染（复用 `MarkdownViewer`），
 * 审批卡片内嵌在助手气泡下方。
 */

import { computed, nextTick, onMounted, ref, watch } from 'vue'

import AgentApprovalCard from '@/components/AgentApprovalCard.vue'
import AgentCitationPanel from '@/components/AgentCitationPanel.vue'
import AgentConversationPanel from '@/components/AgentConversationPanel.vue'
import AgentSwitcher from '@/components/AgentSwitcher.vue'
import MarkdownViewer from '@/components/MarkdownViewer.vue'
import SiteHeader from '@/components/SiteHeader.vue'
import { useAgentChat } from '@/composables/useAgentChat'
import { useAgentStore } from '@/stores/agent'

const store = useAgentStore()
const { abort, decide, loadAgents, loadPendingApprovals, loadingAgents, send } = useAgentChat()

/** 输入框内容。 */
const input = ref('')

/** 消息流容器 —— 用于自动滚动到底。 */
const messageBox = ref<HTMLElement | null>(null)

/** 正在提交决策的审批单号。 */
const deciding = ref('')

/** 是否展开历史会话面板。 */
const showHistory = ref(false)

/** 是否有消息。 */
const hasMessages = computed(() => store.messages.length > 0)

/** 输入框是否禁用。 */
const inputDisabled = computed(() => store.streaming)

/**
 * 用量提示文本。
 *
 * **为什么展示它**：让用户对 token 消耗有感知 ——
 * 既是透明度，也是「别刷屏」的软提示。
 */
const usageText = computed(() => {
  const usage = store.usage
  if (!usage || !usage.total_tokens) {
    return ''
  }
  const prefix = usage.estimated ? '约 ' : ''
  return `${prefix}${usage.total_tokens} tokens`
})

/** 发送消息。 */
async function onSend(): Promise<void> {
  const text = input.value
  if (!text.trim()) {
    return
  }
  input.value = ''
  await send(text)
}

/** 回车发送（Shift+Enter 换行）。 */
function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    void onSend()
  }
}

/** 提交审批决策。 */
async function onDecide(
  requestId: string,
  decision: 'approve' | 'edit' | 'reject',
  args?: Record<string, unknown>,
  message?: string,
): Promise<void> {
  deciding.value = requestId
  try {
    await decide(requestId, decision, args, message)
  } finally {
    deciding.value = ''
  }
}

/** 滚动到底部。 */
async function scrollToBottom(): Promise<void> {
  await nextTick()
  const element = messageBox.value
  if (element) {
    element.scrollTop = element.scrollHeight
  }
}

// 消息变化时自动滚到底 —— 用户在等回复，不该手动拖
watch(
  () => store.messages.map((item) => item.content.length).join(','),
  () => {
    void scrollToBottom()
  },
)

onMounted(async () => {
  await loadAgents()
  await loadPendingApprovals()
})
</script>

<template>
  <div class="pd-agent">
    <SiteHeader :show-search="false" />

    <div class="pd-agent-body">
      <AgentConversationPanel v-if="showHistory" @close="showHistory = false" />

      <div class="pd-agent-main">
        <div class="pd-agent-head">
          <el-button text size="small" @click="showHistory = !showHistory">
            历史
          </el-button>
          <AgentSwitcher
            :model-value="store.agentName"
            :agents="store.agents"
            :explicit="store.agentExplicit"
            :routing="store.routing"
            :loading="loadingAgents"
            @update:model-value="store.selectAgent"
          />
          <el-button text :disabled="!store.streaming" @click="abort">停止</el-button>
          <span v-if="usageText" class="pd-agent-usage">{{ usageText }}</span>
        </div>

        <div ref="messageBox" class="pd-agent-messages">
          <div v-if="!hasMessages" class="pd-agent-empty">
            <p class="pd-agent-empty-title">问点什么</p>
            <p class="pd-agent-empty-hint">
              智能体会先检索文档库，再基于命中的文档作答。
            </p>
          </div>

          <div
            v-for="message in store.messages"
            :key="message.id"
            class="pd-agent-message"
            :class="`is-${message.role}`"
          >
            <div class="pd-agent-bubble">
              <MarkdownViewer v-if="message.role === 'assistant' && message.content" :source="message.content" />
              <p v-else-if="message.role === 'assistant'" class="pd-agent-thinking">
                <span v-if="message.streaming">正在思考…</span>
                <span v-else-if="!message.content">（无内容）</span>
              </p>
              <p v-else class="pd-agent-user-text">{{ message.content }}</p>

              <AgentApprovalCard
                v-if="message.approval"
                :approval="message.approval"
                :busy="deciding === message.approval.request_id"
                :decided="message.decided"
                @decide="onDecide"
              />

              <AgentCitationPanel v-if="message.sources.length" :sources="message.sources" />
            </div>
          </div>
        </div>

        <div class="pd-agent-input">
          <el-input
            v-model="input"
            type="textarea"
            :rows="3"
            resize="none"
            :disabled="inputDisabled"
            placeholder="输入问题，Enter 发送，Shift+Enter 换行"
            @keydown="onKeydown"
          />
          <el-button
            type="primary"
            :disabled="inputDisabled || !input.trim()"
            :loading="store.streaming"
            @click="onSend"
          >
            发送
          </el-button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.pd-agent {
  display: flex;
  flex-direction: column;
  height: 100vh;
}

.pd-agent-body {
  flex: 1;
  display: flex;
  min-height: 0;
  max-width: 1200px;
  width: 100%;
  margin: 0 auto;
}

/* 主区域 —— 历史面板展开时它被挤窄 */
.pd-agent-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
  min-width: 0;
}

.pd-agent-head {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 16px;
  border-bottom: 1px solid var(--pd-border);
}

/* 路由提示与用量 —— 右侧对齐，弱化显示 */
.pd-agent-usage {
  margin-left: auto;
  font-size: 12px;
  color: var(--pd-text-secondary);
  opacity: 0.75;
}

.pd-agent-messages {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
}

.pd-agent-empty {
  padding: 60px 0;
  text-align: center;
}

.pd-agent-empty-title {
  margin: 0;
  font-size: 16px;
  color: var(--pd-text);
}

.pd-agent-empty-hint {
  margin: 8px 0 0;
  font-size: 13px;
  color: var(--pd-text-secondary);
}

.pd-agent-message {
  margin-bottom: 16px;
}

.pd-agent-message.is-user {
  display: flex;
  justify-content: flex-end;
}

.pd-agent-message.is-user .pd-agent-bubble {
  max-width: 80%;
  background: var(--pd-primary-light);
}

.pd-agent-bubble {
  padding: 10px 14px;
  border-radius: var(--pd-radius-sm);
  background: var(--pd-bg-card);
  border: 1px solid var(--pd-border);
}

.pd-agent-user-text {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
}

.pd-agent-thinking {
  margin: 0;
  font-size: 13px;
  color: var(--pd-text-secondary);
}

.pd-agent-input {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  padding: 12px 16px;
  border-top: 1px solid var(--pd-border);
  background: var(--pd-bg-card);
}
</style>
