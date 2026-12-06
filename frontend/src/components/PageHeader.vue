<script setup lang="ts">
/**
 * 页面标题栏。
 *
 * 统一各页面顶部的「标题 + 说明 + 右侧操作区」结构。
 * 右侧插槽由各页面按需填充（按钮、分段控件等）。
 */

interface Props {
  /** 主标题。 */
  title: string
  /** 副标题 / 说明。 */
  description?: string
}

withDefaults(defineProps<Props>(), {
  description: '',
})
</script>

<template>
  <div class="pd-page-head">
    <div class="pd-page-head-main">
      <h1 class="pd-page-head-title">{{ title }}</h1>
      <p v-if="description" class="pd-page-head-desc">{{ description }}</p>
    </div>
    <div class="pd-page-head-extra">
      <slot name="extra" />
    </div>
  </div>
</template>

<style scoped>
.pd-page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 20px;
}

.pd-page-head-main {
  min-width: 0;
}

.pd-page-head-title {
  font-size: 20px;
  font-weight: 600;
  color: var(--pd-text);
  margin: 0 0 4px;
}

.pd-page-head-desc {
  margin: 0;
  font-size: 13px;
  color: var(--pd-text-secondary);
}

.pd-page-head-extra {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 8px;
}

@media (max-width: 768px) {
  .pd-page-head {
    flex-direction: column;
    align-items: stretch;
  }

  .pd-page-head-extra {
    justify-content: flex-start;
  }
}
</style>
