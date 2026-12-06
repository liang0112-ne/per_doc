<script setup lang="ts">
/**
 * 历史版本详情面板（F13）。
 *
 * 从 `HistoryDrawer.vue` 拆出：面板有「详情」与「差异」两种形态，
 * 逻辑与样式体量都不小，独立成组件后抽屉只负责列表与编排。
 *
 * 差异态复用 `DiffViewer.vue`（紧凑模式），详情态用前端 Markdown 渲染，
 * 与阅读页样式保持一致。
 */

import DiffViewer from '@/components/DiffViewer.vue'
import MarkdownViewer from '@/components/MarkdownViewer.vue'
import type { DiffOut, HistoryOut } from '@/api/types'

interface Props {
  /** 选中版本的详情。 */
  detail: HistoryOut | null
  /** 详情加载中。 */
  detailLoading?: boolean
  /** 差异结果；非 null 即处于差异态。 */
  diff: DiffOut | null
  /** 差异加载中。 */
  diffLoading?: boolean
  /** 所属文档 id（Markdown 渲染的锚点作用域）。 */
  documentId?: number
}

const props = withDefaults(defineProps<Props>(), {
  detailLoading: false,
  diffLoading: false,
  documentId: 0,
})
</script>

<template>
  <div class="pd-history-panel">
    <div class="pd-history-panel-head">
      <span class="pd-history-panel-title">
        {{ props.diff !== null ? '与当前内容的差异' : '版本内容预览' }}
      </span>
    </div>

    <div class="pd-history-panel-body">
      <template v-if="props.diff !== null">
        <div v-if="props.diffLoading" class="pd-history-loading">
          <el-skeleton :rows="6" animated />
        </div>
        <DiffViewer v-else-if="props.diff" :lines="props.diff.lines" compact />
      </template>

      <template v-else>
        <div v-if="props.detailLoading" class="pd-history-loading">
          <el-skeleton :rows="6" animated />
        </div>
        <MarkdownViewer
          v-else-if="props.detail"
          :source="props.detail.markdown ?? ''"
          :document-id="props.documentId"
        />
        <div v-else class="pd-history-panel-empty">正在加载版本内容…</div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.pd-history-panel {
  flex-shrink: 0;
  height: 45%;
  min-height: 220px;
  display: flex;
  flex-direction: column;
  border-top: 1px solid var(--pd-border);
}

.pd-history-panel-head {
  flex-shrink: 0;
  padding: 10px 0;
}

.pd-history-panel-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--pd-text-secondary);
}

.pd-history-panel-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.pd-history-panel-empty {
  padding: 24px;
  text-align: center;
  font-size: 13px;
  color: var(--pd-text-muted);
}
</style>
