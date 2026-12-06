<script setup lang="ts">
/**
 * 历史版本列表（F13）。
 *
 * 从 `HistoryDrawer.vue` 拆出：列表项的布局与样式体量较大，
 * 独立后抽屉组件只负责编排（选择 / 对比 / 恢复 / 删除 的触发）。
 *
 * 「对比」按钮对游客也可见 —— 对比是只读操作；
 * 「恢复 / 删除」需登录（`canWrite` 为 false 时不渲染），
 * 前端不制造「点了才报错」的体验。
 */

import { actionLabel } from '@/composables/useHistory'
import type { HistoryBriefOut } from '@/api/types'

interface Props {
  /** 版本列表。 */
  items: HistoryBriefOut[]
  /** 当前选中的历史 id。 */
  selectedId: number
  /** 正在恢复的历史 id。 */
  restoring?: number | null
  /** 正在删除的历史 id。 */
  deleting?: number | null
  /** 是否可写（恢复 / 删除需登录）。 */
  canWrite?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  restoring: null,
  deleting: null,
  canWrite: false,
})

const emit = defineEmits<{
  (e: 'select', item: HistoryBriefOut): void
  (e: 'compare', item: HistoryBriefOut): void
  (e: 'restore', item: HistoryBriefOut): void
  (e: 'remove', item: HistoryBriefOut): void
}>()

/** 格式化时间。 */
function formatTime(value: string | null): string {
  if (!value) {
    return '—'
  }
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return '—'
  }
  return date.toLocaleString('zh-CN')
}
</script>

<template>
  <ul class="pd-history-list">
    <li
      v-for="item in props.items"
      :key="item.history_id"
      class="pd-history-item"
      :class="{ 'is-active': item.history_id === props.selectedId }"
    >
      <button type="button" class="pd-history-item-main" @click="emit('select', item)">
        <span class="pd-history-item-action">
          {{ actionLabel(item.action, item.action_name) }}
        </span>
        <span class="pd-history-item-time">{{ formatTime(item.modify_time) }}</span>
        <span class="pd-history-item-meta">
          版本 {{ item.version }}
          <template v-if="item.modify_name"> · {{ item.modify_name }}</template>
        </span>
      </button>

      <div class="pd-history-item-ops">
        <el-tooltip content="与当前内容对比" placement="top">
          <el-button text size="small" @click="emit('compare', item)">对比</el-button>
        </el-tooltip>
        <el-tooltip v-if="props.canWrite" content="恢复到此版本" placement="top">
          <el-button
            text
            size="small"
            :loading="props.restoring === item.history_id"
            @click="emit('restore', item)"
          >
            恢复
          </el-button>
        </el-tooltip>
        <el-tooltip v-if="props.canWrite" content="删除该版本" placement="top">
          <el-button
            text
            size="small"
            type="danger"
            :loading="props.deleting === item.history_id"
            @click="emit('remove', item)"
          >
            删除
          </el-button>
        </el-tooltip>
      </div>
    </li>
  </ul>
</template>

<style scoped>
.pd-history-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  margin: 0;
  padding: 8px 0 0;
  list-style: none;
}

.pd-history-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 8px;
  border-bottom: 1px solid var(--pd-border-light);
  border-radius: var(--pd-radius-sm);
}

.pd-history-item:hover {
  background: var(--pd-bg-hover, var(--pd-bg-card));
}

.pd-history-item.is-active {
  background: var(--pd-primary-light);
}

.pd-history-item-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 0;
  border: none;
  background: none;
  text-align: left;
  cursor: pointer;
  color: inherit;
}

.pd-history-item-action {
  font-size: 14px;
  font-weight: 600;
  color: var(--pd-text);
}

.pd-history-item-time {
  font-size: 12px;
  color: var(--pd-text-secondary);
}

.pd-history-item-meta {
  font-size: 12px;
  color: var(--pd-text-muted);
}

.pd-history-item-ops {
  display: flex;
  align-items: center;
  gap: 2px;
  flex-shrink: 0;
}
</style>
