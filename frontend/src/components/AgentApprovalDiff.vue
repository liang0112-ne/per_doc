<script setup lang="ts">
/**
 * 审批参数差异展示。
 *
 * **为什么要单独一个组件**：diff 出现在两个地方 ——
 * 审批卡片里「编辑参数」的实时预览，以及已决策审批单的回看。
 * 两处必须**长得一模一样**，否则用户会怀疑「这俩是不是同一份数据」。
 *
 * **为什么是字段级而不是行级**：审批的参数是**结构化**的
 * （文档名、正文、父节点……），不是一段连续文本。
 * 逐字段对比「改哪个字段、改成什么」比逐行 diff 更符合审批的心智。
 * 正文这种长文本单独报「+3 行，-1 行」就够了。
 */

import { computed } from 'vue'

import type { AgentApprovalDiffItem } from '@/api/types'
import { computeApprovalDiff, type ApprovalDiffItem } from '@/utils/agent-diff'

interface Props {
  /** 已记录的差异（服务端下发，编辑后批准才有内容）。 */
  diff?: AgentApprovalDiffItem[]
  /** 编辑中的参数 —— 与原参数对比算出**实时**差异。 */
  draft?: Record<string, unknown> | null
  /** 原参数（模型给的）。 */
  original?: Record<string, unknown>
}

const props = withDefaults(defineProps<Props>(), {
  diff: () => [],
  draft: null,
  original: () => ({}),
})

/**
 * 要展示的差异。
 *
 * **优先用服务端的已记录差异**：它是**权威**的 —— 那是真正落库用的参数。
 * 只有在编辑中（``draft`` 有值）且服务端没有记录时，才用前端算的实时预览。
 */
const items = computed<ApprovalDiffItem[]>(() => {
  if (props.diff?.length) {
    return props.diff.map((item) => ({
      field: item.field,
      label: item.label,
      before: item.before,
      after: item.after,
      kind: item.kind as ApprovalDiffItem['kind'],
      delta: item.delta,
    }))
  }
  if (props.draft) {
    return computeApprovalDiff(props.original, props.draft)
  }
  return []
})

/**
 * 是否有差异。
 *
 * **为什么要区分「无差异」与「未编辑」**：编辑模式下用户可能只是打开
 * 输入框看了一眼就取消 —— 那种情况下「参数未改动」这句话是多余的噪音，
 * 直接不渲染 diff 区域更干净。
 */
const hasDiff = computed(() => items.value.length > 0)

/** 改动条数。 */
const changeCount = computed(() => items.value.length)

/** 某一项的 class 后缀。 */
function itemClass(kind: string): string {
  switch (kind) {
    case 'added':
      return 'is-added'
    case 'removed':
      return 'is-removed'
    default:
      return 'is-changed'
  }
}
</script>

<template>
  <div v-if="hasDiff" class="pd-adiff">
    <div class="pd-adiff-head">
      <span class="pd-adiff-title">参数改动</span>
      <span class="pd-adiff-count">{{ changeCount }} 项</span>
    </div>

    <ul class="pd-adiff-list">
      <li v-for="item in items" :key="item.field" class="pd-adiff-item">
        <div class="pd-adiff-label">{{ item.label }}</div>
        <div class="pd-adiff-values">
          <span class="pd-adiff-before">{{ item.before }}</span>
          <span class="pd-adiff-arrow">→</span>
          <span class="pd-adiff-after" :class="itemClass(item.kind)">{{ item.after }}</span>
        </div>
        <div v-if="item.delta" class="pd-adiff-delta">{{ item.delta }}</div>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.pd-adiff {
  margin-top: 10px;
  padding: 10px 12px;
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius-sm);
  background: var(--pd-bg-card);
}

.pd-adiff-head {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-bottom: 8px;
}

.pd-adiff-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--pd-text);
}

.pd-adiff-count {
  font-size: 11px;
  color: var(--pd-text-secondary);
}

.pd-adiff-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.pd-adiff-item + .pd-adiff-item {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--pd-border-light, var(--pd-border));
}

.pd-adiff-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--pd-text-secondary);
}

.pd-adiff-values {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px;
  margin-top: 3px;
  font-size: 13px;
  line-height: 1.6;
  word-break: break-word;
}

.pd-adiff-before {
  color: var(--pd-text-muted, var(--pd-text-secondary));
  text-decoration: line-through;
}

.pd-adiff-arrow {
  color: var(--pd-text-muted, var(--pd-text-secondary));
}

.pd-adiff-after {
  color: var(--pd-text);
  font-weight: 500;
}

.pd-adiff-after.is-added {
  color: var(--pd-success);
}

.pd-adiff-after.is-removed {
  color: var(--pd-danger);
}

.pd-adiff-after.is-changed {
  color: var(--pd-primary);
}

.pd-adiff-delta {
  margin-top: 2px;
  font-size: 11px;
  color: var(--pd-text-secondary);
}
</style>
