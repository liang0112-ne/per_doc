<script setup lang="ts">
/**
 * 版本差异对比组件。
 *
 * 消费后端 `DiffOut.lines`（后端 B9）：每行的 `kind` 为
 * `equal` / `delete` / `insert`，`old_line` / `new_line` 为行号（可能为 null）。
 *
 * 展示约定：删除行在上、新增行在下（与主流 diff 工具一致），
 * 后端已按此顺序产出，前端不再重排。
 */

import { computed } from 'vue'

import type { DiffLineOut } from '@/api'

interface Props {
  /** 差异行。 */
  lines: DiffLineOut[]
  /** 紧凑模式：隐藏行号列，用于抽屉内嵌展示。 */
  compact?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  compact: false,
})

/** 差异统计。 */
const stats = computed(() => {
  let added = 0
  let removed = 0
  for (const line of props.lines) {
    if (line.kind === 'insert') {
      added += 1
    } else if (line.kind === 'delete') {
      removed += 1
    }
  }
  return { added, removed }
})

/** 行类型对应的 class 后缀。 */
function lineClass(kind: string): string {
  switch (kind) {
    case 'insert':
      return 'is-insert'
    case 'delete':
      return 'is-delete'
    default:
      return 'is-equal'
  }
}
</script>

<template>
  <div class="pd-diff">
    <div v-if="!compact" class="pd-diff-summary">
      <span class="pd-diff-stat pd-diff-added">+{{ stats.added }}</span>
      <span class="pd-diff-stat pd-diff-removed">-{{ stats.removed }}</span>
    </div>

    <div v-if="lines.length === 0" class="pd-diff-empty">两个版本内容完全一致</div>

    <pre v-else class="pd-diff-body"><code
      v-for="(line, index) in lines"
      :key="`${index}-${line.kind}`"
      class="pd-diff-line"
      :class="lineClass(line.kind)"
    ><span v-if="!compact" class="pd-diff-lineno">{{ line.old_line ?? '' }}</span><span
        v-if="!compact"
        class="pd-diff-lineno"
      >{{ line.new_line ?? '' }}</span><span class="pd-diff-sign">{{
        line.kind === 'insert' ? '+' : line.kind === 'delete' ? '-' : ' '
    }}</span><span class="pd-diff-text">{{ line.content }}</span></code></pre>
  </div>
</template>

<style scoped>
.pd-diff {
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
  overflow: hidden;
}

.pd-diff-summary {
  display: flex;
  gap: 12px;
  padding: 8px 14px;
  border-bottom: 1px solid var(--pd-border-light);
  background: var(--pd-bg-card);
  font-size: 13px;
  font-weight: 600;
}

.pd-diff-added {
  color: var(--pd-success);
}

.pd-diff-removed {
  color: var(--pd-danger);
}

.pd-diff-empty {
  padding: 24px;
  text-align: center;
  font-size: 13px;
  color: var(--pd-text-muted);
  background: var(--pd-bg-card);
}

.pd-diff-body {
  margin: 0;
  padding: 8px 0;
  overflow-x: auto;
  background: var(--pd-bg-card);
  font-size: 13px;
  line-height: 1.6;
}

.pd-diff-line {
  display: flex;
  white-space: pre-wrap;
  word-break: break-all;
  padding: 0 12px;
}

.pd-diff-lineno {
  flex: 0 0 42px;
  text-align: right;
  padding-right: 10px;
  color: var(--pd-text-muted);
  user-select: none;
}

.pd-diff-sign {
  flex: 0 0 16px;
  color: var(--pd-text-muted);
  user-select: none;
}

.pd-diff-text {
  flex: 1;
  min-width: 0;
}

.is-insert {
  background: rgba(46, 161, 33, 0.12);
}

.is-insert .pd-diff-sign {
  color: var(--pd-success);
}

.is-delete {
  background: rgba(212, 56, 13, 0.12);
}

.is-delete .pd-diff-sign {
  color: var(--pd-danger);
}
</style>
