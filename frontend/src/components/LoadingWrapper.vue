<script setup lang="ts">
/**
 * 加载态包装组件。
 *
 * 统一「加载中 / 空数据 / 出错 / 正常内容」四种状态的切换，
 * 避免每个页面重复写 v-if 分支。
 *
 * 出错态默认提供「重试」按钮，由父组件通过 `onRetry` 提供重试逻辑。
 */

import EmptyState from '@/components/EmptyState.vue'

interface Props {
  /** 是否加载中。 */
  loading?: boolean
  /** 错误信息；为空表示无错误。 */
  error?: string
  /** 是否为空数据。 */
  empty?: boolean
  /** 空状态文案。 */
  emptyText?: string
  /** 空状态补充说明。 */
  emptyDescription?: string
  /** 空状态图标名（Element Plus 图标组件名）。 */
  emptyIcon?: string
}

withDefaults(defineProps<Props>(), {
  loading: false,
  error: '',
  empty: false,
  emptyText: '暂无数据',
  emptyDescription: '',
  emptyIcon: 'Document',
})

const emit = defineEmits<{
  (e: 'retry'): void
}>()
</script>

<template>
  <div class="pd-loading-wrap">
    <div v-if="loading" class="pd-loading-box">
      <el-skeleton :rows="3" animated />
    </div>

    <el-result
      v-else-if="error"
      icon="error"
      title="加载失败"
      :sub-title="error"
    >
      <template #extra>
        <el-button type="primary" @click="emit('retry')">重试</el-button>
      </template>
    </el-result>

    <EmptyState
      v-else-if="empty"
      :title="emptyText"
      :description="emptyDescription"
      :icon="emptyIcon"
    >
      <template #default />
    </EmptyState>

    <slot v-else />
  </div>
</template>

<style scoped>
.pd-loading-wrap {
  min-height: 120px;
}

.pd-loading-box {
  padding: 20px;
  background: var(--pd-bg-card);
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
}
</style>
