/**
 * 阅读页的写操作 —— 组合式函数。
 *
 * 与 `useReader.ts` 的分工：
 * - `useReader.ts` 管「读」（加载库、打开文档、目录、授权状态）；
 * - 本模块管「写」。
 *
 * 与 `useTreeWrite.ts` 的分工（**重要**）：
 * 树的写操作（新建 / 重命名 / 删除 / 移动）在阅读页与编辑页**完全一致** ——
 * 同样的接口、同样的提示文案、同样的「写完重拉树」逻辑。
 * 复制一份必然漂移（改了一处忘了另一处），因此这里**直接复用** `useTreeWrite`，
 * 本模块只额外负责「导出 PDF」这一阅读页独有的能力。
 *
 * 拆开的原因：读写两套逻辑关注点不同，合并后单文件超过 300 行的上限
 * （前端规则 §13）。
 */

import { ref, type Ref } from 'vue'
import { ElMessage } from 'element-plus'

import { exportPdf } from '@/api'
import type { DocumentOut } from '@/api/types'
import { useTreeWrite } from '@/composables/useTreeWrite'

/** 写操作状态。 */
export interface ReaderWriteState {
  /** 导出中。 */
  exporting: Ref<boolean>
  /** 是否显示导出按钮（后端导出开关）。 */
  exportEnabled: Ref<boolean>
  /** 新建文档。 */
  createDoc: (key: string, parentId: number) => Promise<void>
  /** 重命名文档。 */
  renameDoc: (key: string, id: number, name: string) => Promise<void>
  /** 删除文档。 */
  removeDoc: (key: string, id: number, name: string, descendants?: number) => Promise<void>
  /** 移动 / 排序文档。 */
  moveDoc: (key: string, id: number, parentId: number, order: number | null) => Promise<void>
  /** 导出当前文档为 PDF。 */
  exportCurrent: (key: string, doc: DocumentOut | null) => Promise<void>
  /** 查询导出能力（决定是否显示导出按钮）。 */
  loadExportCapability: () => Promise<void>
}

/**
 * 创建阅读页的写操作集合。
 */
export function useReaderWrite(): ReaderWriteState {
  // 树的写操作统一由 useTreeWrite 提供，阅读页与编辑页共用同一份实现
  const treeWrite = useTreeWrite()

  const exporting = ref(false)
  const exportEnabled = ref(false)

  /** 新建文档。 */
  async function createDoc(key: string, parentId: number): Promise<void> {
    await treeWrite.createDoc(key, parentId)
  }

  /** 重命名文档。 */
  async function renameDoc(key: string, id: number, name: string): Promise<void> {
    await treeWrite.renameDoc(key, id, name)
  }

  /** 删除文档。 */
  async function removeDoc(
    key: string,
    id: number,
    name: string,
    descendants = 0,
  ): Promise<void> {
    await treeWrite.removeDoc(key, id, name, descendants)
  }

  /** 移动 / 排序文档。 */
  async function moveDoc(
    key: string,
    id: number,
    parentId: number,
    order: number | null,
  ): Promise<void> {
    await treeWrite.moveDoc(key, id, parentId, order)
  }

  /** 导出当前文档为 PDF。 */
  async function exportCurrent(key: string, doc: DocumentOut | null): Promise<void> {
    if (!exportEnabled.value || !doc) {
      return
    }
    exporting.value = true
    try {
      const blob = await exportPdf(key, doc.document_id)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `${doc.document_name}.pdf`
      link.click()
      URL.revokeObjectURL(url)
    } catch (error) {
      ElMessage.error(error instanceof Error ? error.message : '导出失败')
    } finally {
      exporting.value = false
    }
  }

  /**
   * 查询导出能力。
   *
   * 后端 `enable_export` 默认关闭，此时导出接口返回 400，
   * 因此必须先查 `formats`，为 false 时不显示导出按钮（§6.5.6）。
   */
  async function loadExportCapability(): Promise<void> {
    try {
      const { fetchExportFormats } = await import('@/api')
      const formats = await fetchExportFormats()
      exportEnabled.value = formats.enabled && formats.formats.includes('pdf')
    } catch {
      exportEnabled.value = false
    }
  }

  return {
    exporting,
    exportEnabled,
    createDoc,
    renameDoc,
    removeDoc,
    moveDoc,
    exportCurrent,
    loadExportCapability,
  }
}
