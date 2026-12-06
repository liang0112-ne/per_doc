/**
 * 组合式函数：首页「最近更新」。
 *
 * 抽出来单独成文件的原因：加载逻辑（含并发请求、去重、排序）与
 * 展示无关，留在页面里会让页面脚本过长且难测。
 *
 * 后端没有「最近更新文档」的接口，只能用各库的文档列表凑。
 * 为控制请求数，只拉修改时间最近的若干个库，再合并后按文档修改时间排序。
 */

import { ref } from 'vue'

import { listDocuments } from '@/api'
import { isRootNode } from '@/utils/contract'
import type { SpaceBrief } from '@/api/types'

/** 最近更新条目。 */
export interface RecentItem {
  documentId: number
  documentName: string
  spaceIdentify: string
  spaceName: string
  modifyTime: string | null
}

/** 参与「最近更新」候选的库数量。 */
const CANDIDATE_SPACE_COUNT = 3

/** 展示的条目数量。 */
const RECENT_LIMIT = 8

/**
 * 加载最近更新。
 *
 * @param spaces 全部可见文档库
 * @returns 最近更新条目（按修改时间倒序）
 */
export async function loadRecentDocuments(spaces: SpaceBrief[]): Promise<RecentItem[]> {
  const candidates = [...spaces]
    .filter((space) => space.doc_count > 0)
    .sort((a, b) => {
      const timeA = a.modify_time ? new Date(a.modify_time).getTime() : 0
      const timeB = b.modify_time ? new Date(b.modify_time).getTime() : 0
      return timeB - timeA
    })
    .slice(0, CANDIDATE_SPACE_COUNT)

  if (candidates.length === 0) {
    return []
  }

  const collected: RecentItem[] = []
  await Promise.all(
    candidates.map(async (space) => {
      try {
        const documents = await listDocuments(space.identify)
        for (const doc of documents) {
          // 根节点是真实文档，但不应出现在「最近更新」里（§6.5.4 陷阱二）
          if (isRootNode(doc)) {
            continue
          }
          collected.push({
            documentId: doc.document_id,
            documentName: doc.document_name,
            spaceIdentify: space.identify,
            spaceName: space.space_name,
            modifyTime: doc.modify_time,
          })
        }
      } catch {
        // 单个库加载失败不影响其它库，直接忽略
      }
    }),
  )

  collected.sort((a, b) => {
    const timeA = a.modifyTime ? new Date(a.modifyTime).getTime() : 0
    const timeB = b.modifyTime ? new Date(b.modifyTime).getTime() : 0
    return timeB - timeA
  })
  return collected.slice(0, RECENT_LIMIT)
}

/** 最近更新状态（供页面用 ref 持有）。 */
export function useRecentDocuments() {
  const items = ref<RecentItem[]>([])
  const loading = ref(false)

  /** 重新加载。 */
  async function reload(spaces: SpaceBrief[]): Promise<void> {
    loading.value = true
    try {
      items.value = await loadRecentDocuments(spaces)
    } finally {
      loading.value = false
    }
  }

  return { items, loading, reload }
}
