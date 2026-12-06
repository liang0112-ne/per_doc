<script setup lang="ts">
/**
 * 编辑页右侧预览区（F16 拆分）。
 *
 * 只包一层壳：标题条 + `MarkdownViewer`。
 * 预览复用阅读页的同一个渲染组件，保证「所见即所得」的样式完全一致。
 *
 * 窄屏下由父组件控制显隐（编辑 / 预览分时显示），本组件不感知断点。
 */

import MarkdownViewer from '@/components/MarkdownViewer.vue'

/**
 * 预览渲染的防抖间隔（毫秒）。
 *
 * 预览每次输入都要跑一遍完整渲染管线（markdown-it + highlight.js + KaTeX +
 * DOMPurify），长文档下单次可达数百毫秒。同步渲染会把主线程占满，
 * 用户表现为「打字卡顿、按键延迟」。留出缓冲让输入始终跟手。
 */
const PREVIEW_DEBOUNCE_MS = 300

interface Props {
  /** Markdown 源文本。 */
  source: string
  /** 文档 id（用于渲染器插件上下文）。 */
  documentId?: number
  /** 是否隐藏（窄屏下与编辑器分时显示）。 */
  hidden?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  documentId: 0,
  hidden: false,
})
</script>

<template>
  <section class="pd-editor-preview" :class="{ 'is-hidden': props.hidden }">
    <div class="pd-editor-preview-head">
      <span>实时预览</span>
      <span class="pd-editor-preview-tag">Markdown</span>
    </div>
    <div class="pd-editor-preview-body">
      <MarkdownViewer
        :source="source"
        :document-id="documentId"
        :debounce-ms="PREVIEW_DEBOUNCE_MS"
      />
    </div>
  </section>
</template>

<style scoped>
.pd-editor-preview {
  width: 44%;
  min-width: 320px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  border-left: 1px solid var(--pd-border);
  background: var(--pd-bg-card);
}

.pd-editor-preview-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 16px;
  font-size: 13px;
  color: var(--pd-text-secondary);
  border-bottom: 1px solid var(--pd-border);
  flex-shrink: 0;
}

.pd-editor-preview-tag {
  font-size: 11px;
  color: var(--pd-text-muted);
}

.pd-editor-preview-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 16px 20px;
}

/*
 * 小屏桌面（≤1024px）：并排显示会挤占编辑区，预览整体隐藏。
 * 窄屏（≤768px）：预览占满宽度，与编辑器分时显示 ——
 * 父组件通过 `is-hidden-mobile` 类控制当前该显示哪一个。
 */
@media (max-width: 1024px) {
  .pd-editor-preview {
    display: none;
  }
}

@media (max-width: 768px) {
  .pd-editor-preview {
    display: flex;
    width: 100%;
    min-width: 0;
    border-left: none;
  }
}

/* 分时显示：窄屏下隐藏预览 / 编辑区之一 */
.pd-editor-preview.is-hidden {
  display: none;
}
</style>
