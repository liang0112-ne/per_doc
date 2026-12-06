<script setup lang="ts">
/**
 * 编辑页底部的状态条。
 *
 * 从 `EditorView.vue` 拆出来的原因（前端规则 §13）：
 * 状态条有 6 段文案与 1 个脏标记点，模板写长了会挤占页面的行数预算，
 * 而它本身是一个纯粹的展示块 —— 数据全由 props 传入，无业务逻辑。
 */

interface Props {
  /** 保存状态提示文案。 */
  statusText: string
  /** 当前文档版本号。 */
  version?: number
  /** 是否有未保存的修改。 */
  dirty?: boolean
  /** 当前正文的字符数。 */
  charCount?: number
}

const props = withDefaults(defineProps<Props>(), {
  version: 0,
  dirty: false,
  charCount: 0,
})
</script>

<template>
  <div class="pd-editor-page-status">
    <span class="pd-editor-page-status-dot" :class="{ 'is-dirty': props.dirty }" />
    <span>{{ props.statusText }}</span>
    <span>版本 {{ props.version }}</span>
    <span class="pd-editor-page-status-spacer" />
    <span>Markdown</span>
    <span>UTF-8</span>
    <span>{{ props.charCount }} 字</span>
  </div>
</template>

<style scoped>
/*
 * 状态条样式原先放在 `views/editor-view.css` 里，但状态条已拆成独立组件 ——
 * 父组件的 scoped 样式无法作用到子组件内部元素，样式必须跟着组件走。
 */
.pd-editor-page-status {
  display: flex;
  align-items: center;
  gap: 14px;
  height: 28px;
  padding: 0 16px;
  font-size: 12px;
  color: var(--pd-text-secondary);
  background: var(--pd-bg-card);
  border-top: 1px solid var(--pd-border);
  flex-shrink: 0;
}

.pd-editor-page-status-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--pd-success);
}

.pd-editor-page-status-dot.is-dirty {
  background: var(--pd-warning);
}

.pd-editor-page-status-spacer {
  flex: 1;
}

/* 窄屏（F16）：条目太多，横向滚动而不是换行 */
@media (max-width: 768px) {
  .pd-editor-page-status {
    gap: 10px;
    padding: 0 10px;
    overflow-x: auto;
    white-space: nowrap;
  }
}
</style>
