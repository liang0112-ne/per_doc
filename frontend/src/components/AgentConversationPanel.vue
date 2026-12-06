<script setup lang="ts">
/**
 * 历史会话面板。
 *
 * 折叠在对话页左侧：点「历史」按钮展开。
 *
 * **为什么做成侧边抽屉而不是独立页面**：对话是**长驻工作区**，
 * 用户要能「看一眼历史 → 切过去 → 继续聊」。
 * 跳独立页面会打断这个流程。
 *
 * **为什么要删之前先确认**：删除会话是**不可逆**的 ——
 * checkpoint 删了就没了，没有「回收站」。
 */

import { onMounted } from 'vue'
import { ElMessageBox } from 'element-plus'

import { useAgentConversations } from '@/composables/useAgentConversations'

const emit = defineEmits<{
  /** 面板关闭 */
  close: []
}>()

const {
  conversations,
  loadConversations,
  loading,
  remove,
  restoringId,
  startNew,
  switchTo,
} = useAgentConversations()

onMounted(() => {
  void loadConversations()
})

/**
 * 切换会话。
 *
 * @param conversationId 会话标识
 */
async function onSwitch(conversationId: string): Promise<void> {
  const ok = await switchTo(conversationId)
  if (ok) {
    emit('close')
  }
}

/**
 * 删除会话（先确认）。
 *
 * @param conversationId 会话标识
 * @param title 会话标题
 */
async function onRemove(conversationId: string, title: string): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除会话「${title || conversationId}」？删除后无法恢复。`,
      '删除会话',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    // 用户取消 —— 不做任何事
    return
  }
  await remove(conversationId)
}
</script>

<template>
  <aside class="pd-conv">
    <div class="pd-conv-head">
      <span class="pd-conv-title">历史会话</span>
      <el-button text size="small" @click="startNew">新建</el-button>
      <el-button text size="small" @click="emit('close')">关闭</el-button>
    </div>

    <div v-if="loading" class="pd-conv-hint">加载中…</div>
    <div v-else-if="!conversations.length" class="pd-conv-hint">
      还没有历史会话
    </div>

    <ul v-else class="pd-conv-list">
      <li
        v-for="item in conversations"
        :key="item.conversation_id"
        class="pd-conv-item"
      >
        <button
          type="button"
          class="pd-conv-open"
          :disabled="restoringId === item.conversation_id"
          @click="onSwitch(item.conversation_id)"
        >
          <span class="pd-conv-name">{{ item.title || '（无标题）' }}</span>
          <span class="pd-conv-meta">
            <span v-if="item.agent_name">{{ item.agent_name }}</span>
            <span>{{ item.message_count }} 条</span>
          </span>
        </button>
        <el-button
          class="pd-conv-delete"
          text
          size="small"
          :disabled="restoringId === item.conversation_id"
          @click="onRemove(item.conversation_id, item.title)"
        >
          删除
        </el-button>
      </li>
    </ul>
  </aside>
</template>

<style scoped>
.pd-conv {
  width: 260px;
  flex-shrink: 0;
  border-right: 1px solid var(--pd-border);
  background: var(--pd-bg-card);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.pd-conv-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-bottom: 1px solid var(--pd-border);
}

.pd-conv-title {
  flex: 1;
  font-weight: 600;
  font-size: 13px;
  color: var(--pd-text);
}

.pd-conv-hint {
  padding: 20px 12px;
  font-size: 12px;
  color: var(--pd-text-secondary);
  text-align: center;
}

.pd-conv-list {
  flex: 1;
  overflow-y: auto;
  margin: 0;
  padding: 4px 0;
  list-style: none;
}

.pd-conv-item {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 0 8px 0 12px;
}

.pd-conv-item:hover {
  background: var(--pd-bg-subtle, rgba(0, 0, 0, 0.04));
}

.pd-conv-open {
  flex: 1;
  min-width: 0;
  padding: 8px 0;
  border: none;
  background: none;
  cursor: pointer;
  text-align: left;
  font: inherit;
  color: inherit;
}

.pd-conv-open:disabled {
  cursor: default;
  opacity: 0.6;
}

.pd-conv-name {
  display: block;
  font-size: 13px;
  color: var(--pd-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pd-conv-meta {
  display: flex;
  gap: 8px;
  margin-top: 2px;
  font-size: 11px;
  color: var(--pd-text-secondary);
}

.pd-conv-delete {
  flex-shrink: 0;
}
</style>
