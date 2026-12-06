<script setup lang="ts">
/**
 * 后台页的统计概览卡片（F14）。
 *
 * 从 `AdminView.vue` 拆出：卡片有 5 项 + 口径提示，
 * 独立后主页面只做 Tab 编排与权限判定。
 *
 * 口径提示：后端的 `document_count` 含各库的根节点，
 * 实际文档数要减去库数 —— 这与 F4 记录的 §6.5.4 陷阱同源。
 */

import { computed } from 'vue'

import { formatFileSize } from '@/utils/contract'
import type { AdminStatsOut } from '@/api/types'

interface Props {
  /** 统计概览；为空表示尚未加载。 */
  stats: AdminStatsOut | null
  /** 加载中。 */
  loading?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
})

/** 统计卡片。 */
const cards = computed(() => {
  const stats = props.stats
  if (!stats) {
    return []
  }
  return [
    {
      key: 'users',
      label: '用户',
      value: stats.user_count,
      extra: `启用 ${stats.active_user_count} · 本月 +${stats.new_user_count}`,
    },
    {
      key: 'spaces',
      label: '文档库',
      value: stats.space_count,
      extra: `私密 ${stats.private_space_count} · 本月 +${stats.new_space_count}`,
    },
    {
      key: 'docs',
      label: '文档',
      value: stats.document_count,
      extra: `历史 ${stats.history_count} · 本月 +${stats.new_document_count}`,
    },
    {
      key: 'files',
      label: '附件',
      value: stats.attachment_count,
      extra: formatFileSize(stats.storage_bytes),
    },
    { key: 'logs', label: '操作日志', value: stats.log_count, extra: `索引 ${stats.index_count}` },
  ]
})

/** 是否为统计口径中的根节点修正提示。 */
const docCountHint = computed(() => {
  const stats = props.stats
  if (!stats) {
    return ''
  }
  return `文档数含各库根节点，实际文档为 ${Math.max(0, stats.document_count - stats.space_count)} 篇`
})
</script>

<template>
  <div v-if="props.loading" class="pd-admin-stats">
    <el-skeleton :rows="1" animated />
  </div>
  <div v-else class="pd-admin-stats">
    <div v-for="card in cards" :key="card.key" class="pd-admin-stat">
      <div class="pd-admin-stat-label">{{ card.label }}</div>
      <div class="pd-admin-stat-value">{{ card.value }}</div>
      <div class="pd-admin-stat-extra">{{ card.extra }}</div>
    </div>
  </div>
  <div v-if="docCountHint" class="pd-admin-stat-hint">{{ docCountHint }}</div>
</template>

<style scoped>
.pd-admin-stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 12px;
  margin-bottom: 8px;
}

.pd-admin-stat {
  padding: 16px 18px;
  background: var(--pd-bg-card);
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
}

.pd-admin-stat-label {
  font-size: 12px;
  color: var(--pd-text-secondary);
  margin-bottom: 6px;
}

.pd-admin-stat-value {
  font-size: 24px;
  font-weight: 700;
  line-height: 1.2;
  color: var(--pd-text);
}

.pd-admin-stat-extra {
  margin-top: 4px;
  font-size: 12px;
  color: var(--pd-text-muted);
}

.pd-admin-stat-hint {
  font-size: 12px;
  color: var(--pd-text-muted);
  margin-bottom: 12px;
}
</style>
