/**
 * 历史版本抽屉的业务逻辑 —— 组合式函数（F13）。
 *
 * 消费后端 B9 的 5 个接口：列表 / 详情 / 恢复 / 删除 / 对比。
 *
 * 关键契约：
 * - 快照存的是「变更前」的旧内容，因此「恢复某条快照」= 回到那次保存之前的状态；
 * - 恢复会递增文档版本号，调用方需用返回的新文档继续编辑（§6.5.3 乐观锁）；
 * - 列表 / 详情 / 对比对游客开放，恢复 / 删除需登录（后端按登录态判定）。
 *
 * 本模块不弹「是否恢复」的确认框 —— 确认属于交互决策，留在组件层，
 * 组件把确认结果作为参数传入，避免逻辑与 UI 耦合。
 */

import { ref, type Ref } from 'vue'
import { ElMessage } from 'element-plus'

import {
  compareHistory as compareHistoryApi,
  deleteHistory as deleteHistoryApi,
  fetchHistory as fetchHistoryApi,
  listHistory as listHistoryApi,
  restoreHistory as restoreHistoryApi,
} from '@/api'
import type { DiffOut, DocumentOut, HistoryBriefOut, HistoryOut } from '@/api/types'

/** 每页条数。 */
export const HISTORY_PAGE_SIZE = 20

/** 历史版本状态。 */
export interface HistoryState {
  /** 版本列表。 */
  items: Ref<HistoryBriefOut[]>
  /** 版本总数。 */
  total: Ref<number>
  /** 当前页码。 */
  page: Ref<number>
  /** 列表加载中。 */
  loading: Ref<boolean>
  /** 列表错误信息。 */
  error: Ref<string>
  /** 差异结果。 */
  diff: Ref<DiffOut | null>
  /** 差异加载中。 */
  diffLoading: Ref<boolean>
  /** 版本详情。 */
  detail: Ref<HistoryOut | null>
  /** 详情加载中。 */
  detailLoading: Ref<boolean>
  /** 恢复中（历史 id）。 */
  restoring: Ref<number | null>
  /** 删除中（历史 id）。 */
  deleting: Ref<number | null>
  /** 加载列表。 */
  load: (key: string, documentId: number, page?: number) => Promise<void>
  /** 加载版本详情。 */
  loadDetail: (key: string, documentId: number, historyId: number) => Promise<void>
  /** 加载与当前内容的差异。 */
  loadDiff: (key: string, documentId: number, historyId: number) => Promise<void>
  /** 关闭差异面板。 */
  closeDiff: () => void
  /** 恢复历史版本，返回恢复后的文档。 */
  restore: (key: string, documentId: number, historyId: number) => Promise<DocumentOut | null>
  /** 删除历史版本。 */
  remove: (key: string, documentId: number, historyId: number) => Promise<boolean>
}

/** 创建历史版本状态。 */
export function useHistory(): HistoryState {
  const items = ref<HistoryBriefOut[]>([])
  const total = ref(0)
  const page = ref(1)
  const loading = ref(false)
  const error = ref('')

  const diff = ref<DiffOut | null>(null)
  const diffLoading = ref(false)

  const detail = ref<HistoryOut | null>(null)
  const detailLoading = ref(false)

  const restoring = ref<number | null>(null)
  const deleting = ref<number | null>(null)

  /** 加载历史版本列表。 */
  async function load(key: string, documentId: number, targetPage = 1): Promise<void> {
    if (!key || !documentId) {
      items.value = []
      total.value = 0
      return
    }
    loading.value = true
    error.value = ''
    try {
      const result = await listHistoryApi(key, documentId, {
        page: targetPage,
        page_size: HISTORY_PAGE_SIZE,
      })
      items.value = result.items ?? []
      total.value = result.total ?? 0
      page.value = result.page ?? targetPage
    } catch (err) {
      error.value = err instanceof Error ? err.message : '历史版本加载失败'
      items.value = []
      total.value = 0
    } finally {
      loading.value = false
    }
  }

  /** 加载版本详情（含 Markdown 与渲染 HTML）。 */
  async function loadDetail(
    key: string,
    documentId: number,
    historyId: number,
  ): Promise<void> {
    detailLoading.value = true
    try {
      detail.value = await fetchHistoryApi(key, documentId, historyId)
    } catch (err) {
      ElMessage.error(err instanceof Error ? err.message : '版本详情加载失败')
      detail.value = null
    } finally {
      detailLoading.value = false
    }
  }

  /** 加载与当前内容的差异。 */
  async function loadDiff(key: string, documentId: number, historyId: number): Promise<void> {
    diffLoading.value = true
    diff.value = null
    try {
      diff.value = await compareHistoryApi(key, documentId, historyId)
    } catch (err) {
      ElMessage.error(err instanceof Error ? err.message : '版本对比失败')
    } finally {
      diffLoading.value = false
    }
  }

  /** 关闭差异面板。 */
  function closeDiff(): void {
    diff.value = null
  }

  /** 恢复历史版本。 */
  async function restore(
    key: string,
    documentId: number,
    historyId: number,
  ): Promise<DocumentOut | null> {
    restoring.value = historyId
    try {
      const doc = await restoreHistoryApi(key, documentId, historyId)
      ElMessage.success('已恢复到该历史版本')
      return doc
    } catch (err) {
      ElMessage.error(err instanceof Error ? err.message : '恢复失败')
      return null
    } finally {
      restoring.value = null
    }
  }

  /** 删除历史版本。 */
  async function remove(key: string, documentId: number, historyId: number): Promise<boolean> {
    deleting.value = historyId
    try {
      await deleteHistoryApi(key, documentId, historyId)
      ElMessage.success('历史版本已删除')
      return true
    } catch (err) {
      ElMessage.error(err instanceof Error ? err.message : '删除失败')
      return false
    } finally {
      deleting.value = null
    }
  }

  return {
    items,
    total,
    page,
    loading,
    error,
    diff,
    diffLoading,
    detail,
    detailLoading,
    restoring,
    deleting,
    load,
    loadDetail,
    loadDiff,
    closeDiff,
    restore,
    remove,
  }
}

/** 操作类型 → 中文文案。 */
const ACTION_LABELS: Record<string, string> = {
  create: '创建',
  modify: '修改',
  restore: '恢复',
}

/** 取操作类型的中文文案；未知类型回退为原始值。 */
export function actionLabel(action: string, actionName?: string | null): string {
  if (actionName) {
    return actionName
  }
  return ACTION_LABELS[action] ?? action
}
