<script setup lang="ts">
/**
 * 文档历史抽屉封装（F16）。
 *
 * 阅读页与编辑页都要挂历史抽屉，且两者的用法完全一致：
 * 打开时加载列表、选中看详情、对比、恢复、删除。
 * 初版两个页面各写一遍编排逻辑，恢复后刷新方式还不同
 * （一个调 `openDocument`，一个调 `editor.refresh`），
 * 容易出现两处行为不一致 —— 故抽成本组件。
 *
 * 职责边界：
 * - 本组件持有 `useHistory`，负责抽屉内的全部交互；
 * - 数据操作由父组件通过 props 传入的 `spaceKey` / `document` 决定；
 * - 恢复成功后 emit `restored`，由父组件决定如何刷新正文
 *   （阅读页重新拉文档、编辑页静默刷新编辑器）。
 */

import { watch } from 'vue'

import HistoryDrawer from '@/components/HistoryDrawer.vue'
import { useHistory } from '@/composables/useHistory'
import type { DocumentOut } from '@/api/types'

interface Props {
  /** 抽屉是否展开。 */
  modelValue: boolean
  /** 文档库标识。 */
  spaceKey: string
  /** 当前文档；为空表示无文档可查历史。 */
  document: DocumentOut | null
  /** 是否可写（恢复 / 删除需登录）。 */
  canWrite?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  canWrite: false,
})

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'restored'): void
}>()

const history = useHistory()

/** 当前文档 id。 */
const documentId = () => props.document?.document_id ?? 0

/** 抽屉打开时加载列表。 */
watch(
  () => props.modelValue,
  (open) => {
    if (!open) {
      return
    }
    void history.load(props.spaceKey, documentId())
  },
)

/** 加载指定页的历史版本。 */
function onLoad(page: number): void {
  void history.load(props.spaceKey, documentId(), page)
}

/** 加载某个历史版本的详情。 */
function onSelect(historyId: number): void {
  void history.loadDetail(props.spaceKey, documentId(), historyId)
}

/** 查看某个历史版本与当前内容的差异。 */
function onCompare(historyId: number): void {
  void history.loadDiff(props.spaceKey, documentId(), historyId)
}

/**
 * 恢复历史版本。
 *
 * 恢复会覆盖当前内容并递增版本号，恢复后必须让父组件重新拉取，
 * 否则正文与版本号仍是旧的，后续编辑会带过期 version 触发 409。
 */
async function onRestore(historyId: number): Promise<void> {
  const restored = await history.restore(props.spaceKey, documentId(), historyId)
  if (!restored) {
    return
  }
  await history.load(props.spaceKey, documentId())
  emit('restored')
}

/** 删除历史版本。 */
async function onRemove(historyId: number): Promise<void> {
  const ok = await history.remove(props.spaceKey, documentId(), historyId)
  if (ok) {
    await history.load(props.spaceKey, documentId())
  }
}
</script>

<template>
  <HistoryDrawer
    :model-value="props.modelValue"
    :document="props.document"
    :items="history.items.value"
    :total="history.total.value"
    :page="history.page.value"
    :loading="history.loading.value"
    :error="history.error.value"
    :detail="history.detail.value"
    :detail-loading="history.detailLoading.value"
    :diff="history.diff.value"
    :diff-loading="history.diffLoading.value"
    :restoring="history.restoring.value"
    :deleting="history.deleting.value"
    :can-write="props.canWrite"
    @update:model-value="emit('update:modelValue', $event)"
    @load="onLoad"
    @select="onSelect"
    @compare="onCompare"
    @close-diff="history.closeDiff()"
    @restore="onRestore"
    @remove="onRemove"
  />
</template>
