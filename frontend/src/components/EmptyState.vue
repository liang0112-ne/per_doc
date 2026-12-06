<script setup lang="ts">
/**
 * 空状态占位组件。
 *
 * 统一各页面「没有数据」时的视觉与文案，避免每个页面各写一套。
 * 图标用 Element Plus 的全局注册组件按名引用，故 icon 用字符串类型。
 */

interface Props {
  /** 主文案。 */
  title: string
  /** 补充说明。 */
  description?: string
  /** Element Plus 图标组件名，如 'Document'。 */
  icon?: string
  /** 按钮文案；为空则不渲染按钮。 */
  actionText?: string
}

withDefaults(defineProps<Props>(), {
  description: '',
  icon: 'Document',
  actionText: '',
})

const emit = defineEmits<{
  (e: 'action'): void
}>()
</script>

<template>
  <div class="pd-empty">
    <el-icon class="pd-empty-icon">
      <component :is="icon" />
    </el-icon>
    <div class="pd-empty-title">{{ title }}</div>
    <div v-if="description" class="pd-empty-desc">{{ description }}</div>
    <el-button v-if="actionText" type="primary" @click="emit('action')">
      {{ actionText }}
    </el-button>
  </div>
</template>

<style scoped>
.pd-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 56px 24px;
  text-align: center;
}

.pd-empty-icon {
  font-size: 44px;
  color: var(--pd-text-muted);
}

.pd-empty-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--pd-text);
}

.pd-empty-desc {
  font-size: 13px;
  color: var(--pd-text-secondary);
  max-width: 420px;
}

.pd-empty :deep(.el-button) {
  margin-top: 6px;
}
</style>
