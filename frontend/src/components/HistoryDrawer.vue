<script setup lang="ts">
/**
 * 历史版本抽屉（F13）。
 *
 * 结构：上方版本列表（可滚动）+ 下方详情面板。
 * 详情面板有两种形态：
 * - **详情**：展示选中快照的正文（前端 Markdown 渲染）；
 * - **差异**：与当前内容做行级 diff，复用 `DiffViewer.vue`（紧凑模式）。
 *
 * 列表与面板已分别拆到 `HistoryVersionList.vue` 与 `HistoryDetailPanel.vue`，
 * 本组件只负责编排：选择 / 对比 / 恢复 / 删除的动作触发与确认弹窗。
 * 组件不直接调接口 —— 全部走 `composables/useHistory.ts`，
 * 数据由父组件通过 props 传入，动作通过 emit 抛出。
 */

import { computed, onUnmounted, ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'

import EmptyState from '@/components/EmptyState.vue'
import HistoryDetailPanel from '@/components/HistoryDetailPanel.vue'
import HistoryVersionList from '@/components/HistoryVersionList.vue'
import { actionLabel } from '@/composables/useHistory'
import { useResponsive } from '@/composables/useResponsive'
import type { DiffOut, DocumentOut, HistoryBriefOut, HistoryOut } from '@/api/types'

interface Props {
  /** 是否展开。 */
  modelValue: boolean
  /** 当前文档；为空表示无文档可查历史。 */
  document: DocumentOut | null
  /** 版本列表。 */
  items: HistoryBriefOut[]
  /** 版本总数。 */
  total: number
  /** 当前页码。 */
  page: number
  /** 列表加载中。 */
  loading?: boolean
  /** 列表错误信息。 */
  error?: string
  /** 选中版本的详情。 */
  detail: HistoryOut | null
  /** 详情加载中。 */
  detailLoading?: boolean
  /** 差异结果。 */
  diff: DiffOut | null
  /** 差异加载中。 */
  diffLoading?: boolean
  /** 正在恢复的历史 id。 */
  restoring?: number | null
  /** 正在删除的历史 id。 */
  deleting?: number | null
  /** 是否可写（恢复 / 删除需登录）。 */
  canWrite?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
  error: '',
  detailLoading: false,
  diffLoading: false,
  restoring: null,
  deleting: null,
  canWrite: false,
})

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'load', page: number): void
  (e: 'select', historyId: number): void
  (e: 'compare', historyId: number): void
  (e: 'close-diff'): void
  (e: 'restore', historyId: number): void
  (e: 'remove', historyId: number): void
}>()

/** 当前选中的历史版本 id。 */
const selectedId = ref(0)

/** 响应式断点（F16）。 */
const responsive = useResponsive()
onUnmounted(() => responsive.stop())

/** 是否处于差异视图。 */
const showDiff = computed(() => props.diff !== null)

/** 是否已选中某个版本。 */
const hasSelection = computed(() => selectedId.value !== 0)

/**
 * 抽屉宽度。
 *
 * 宽屏用 760px（差异视图需要足够横向空间）；
 * 窄屏改为 100% —— 760px 在 375px 视口下会直接溢出视口（F16）。
 */
const drawerSize = computed(() => (responsive.isMobile.value ? '100%' : '760px'))

/** 关闭抽屉。 */
function close(): void {
  emit('update:modelValue', false)
}

/** 选中一条版本：加载详情。 */
function onSelect(item: HistoryBriefOut): void {
  selectedId.value = item.history_id
  // 切换版本时退出差异视图 —— 否则新选的版本详情被旧差异挡住，
  // 用户点了列表项却看不到变化
  if (showDiff.value) {
    emit('close-diff')
  }
  emit('select', item.history_id)
}

/** 查看与当前内容的差异。 */
function onCompare(item: HistoryBriefOut): void {
  selectedId.value = item.history_id
  emit('compare', item.history_id)
}

/** 关闭差异视图，回到详情。 */
function onCloseDiff(): void {
  emit('close-diff')
}

/** 恢复历史版本（需二次确认）。 */
async function onRestore(item: HistoryBriefOut): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定要把文档恢复到「${actionLabel(item.action, item.action_name)}」这一版本吗？` +
        '当前内容会先被存为一条历史版本，恢复后仍可回退。',
      '恢复历史版本',
      { confirmButtonText: '恢复', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  emit('restore', item.history_id)
}

/** 删除历史版本（需二次确认）。 */
async function onRemove(item: HistoryBriefOut): Promise<void> {
  try {
    await ElMessageBox.confirm('删除后该历史版本无法找回，确定要删除吗？', '删除历史版本', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  emit('remove', item.history_id)
}

// 抽屉重新打开时重置选中项，避免残留上一份内容
watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      selectedId.value = 0
    }
  },
)
</script>

<template>
  <el-drawer
    :model-value="props.modelValue"
    title="历史版本"
    :size="drawerSize"
    direction="rtl"
    @update:model-value="emit('update:modelValue', $event)"
    @close="close"
  >
    <div class="pd-history">
      <div class="pd-history-toolbar">
        <span class="pd-history-count">共 {{ props.total }} 个版本</span>
        <el-button v-if="showDiff" size="small" text type="primary" @click="onCloseDiff">
          返回详情
        </el-button>
      </div>

      <div v-if="props.loading" class="pd-history-loading">
        <el-skeleton :rows="5" animated />
      </div>

      <el-result
        v-else-if="props.error"
        icon="error"
        title="历史版本加载失败"
        :sub-title="props.error"
      >
        <template #extra>
          <el-button type="primary" @click="emit('load', props.page)">重试</el-button>
        </template>
      </el-result>

      <EmptyState
        v-else-if="props.items.length === 0"
        title="还没有历史版本"
        description="文档内容发生变更后会自动记录快照"
        icon="Clock"
      />

      <template v-else>
        <HistoryVersionList
          :items="props.items"
          :selected-id="selectedId"
          :restoring="props.restoring"
          :deleting="props.deleting"
          :can-write="props.canWrite"
          @select="onSelect"
          @compare="onCompare"
          @restore="onRestore"
          @remove="onRemove"
        />

        <div v-if="props.total > props.items.length" class="pd-history-more">
          <el-button size="small" :disabled="props.loading" @click="emit('load', props.page + 1)">
            加载更多
          </el-button>
        </div>

        <HistoryDetailPanel
          v-if="hasSelection"
          :detail="props.detail"
          :detail-loading="props.detailLoading"
          :diff="props.diff"
          :diff-loading="props.diffLoading"
          :document-id="props.document?.document_id"
        />
      </template>
    </div>
  </el-drawer>
</template>

<style scoped>
.pd-history {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}

.pd-history-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--pd-border);
  flex-shrink: 0;
}

.pd-history-count {
  font-size: 13px;
  color: var(--pd-text-secondary);
}

.pd-history-loading {
  padding: 16px 0;
}

.pd-history-more {
  flex-shrink: 0;
  padding: 12px 0;
  text-align: center;
}
</style>
