/**
 * 文档库级写操作 —— 组合式函数。
 *
 * 与 `useTreeWrite.ts` / `useReaderWrite.ts` 的分工：
 * - `useTreeWrite.ts` 管「文档树结构变更」（新建 / 重命名 / 删除 / 移动）；
 * - `useReaderWrite.ts` 管「单篇文档的导出」；
 * - 本模块管「文档库本身」的管理动作（删除 / 整库导出 PDF）。
 *
 * 为什么单独抽出来：
 * 删除文档库与导出整库要在三个页面出现 —— 首页卡片、阅读页工具栏、编辑页顶栏。
 * 三处各写一份必然漂移（尤其是删除确认文案里的文档数口径），
 * 因此统一收敛到本模块，页面只负责「打开编辑对话框」这类纯 UI 状态。
 *
 * 依赖方向：本模块 → api + spaces store，不反向依赖任何页面。
 */

import { ref, type Ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { exportPdf, fetchExportFormats } from '@/api'
import { useSpacesStore } from '@/stores/spaces'

/** 删除确认所需的信息（`SpaceBrief` 与 `SpaceOut` 都满足该结构）。 */
export interface SpaceDeleteTarget {
  /** 文档库标识。 */
  identify: string
  /** 文档库名称。 */
  space_name: string
  /** 文档数（含根节点，展示时需减 1）。 */
  doc_count: number
}

/** 文档库写操作状态。 */
export interface SpaceWriteState {
  /** 正在导出的文档库标识；空串表示无导出进行中。 */
  exportingKey: Ref<string>
  /** 是否支持导出（后端导出开关）。 */
  exportEnabled: Ref<boolean>
  /** 正在删除的文档库标识；空串表示无删除进行中。 */
  removingKey: Ref<string>
  /** 删除文档库（含二次确认）。 */
  removeSpace: (target: SpaceDeleteTarget) => Promise<boolean>
  /** 导出整库为 PDF。 */
  exportSpace: (key: string, name: string) => Promise<void>
  /** 查询后端导出能力（决定是否显示导出入口）。 */
  loadExportCapability: () => Promise<void>
}

/** 创建文档库写操作集合。 */
export function useSpaceWrite(): SpaceWriteState {
  const spacesStore = useSpacesStore()

  const exportingKey = ref('')
  const exportEnabled = ref(false)
  const removingKey = ref('')

  /**
   * 删除文档库。
   *
   * 删除是**不可恢复**的操作：库内的文档、历史版本、附件、索引一并清除。
   * 因此确认文案必须把影响面说清楚，并提示不可恢复。
   *
   * 文档数口径：`doc_count` 含根节点，展示时减 1（§6.5.4 陷阱二）。
   *
   * @returns 是否删除成功（用户取消返回 false）
   */
  async function removeSpace(target: SpaceDeleteTarget): Promise<boolean> {
    removingKey.value = target.identify
    try {
      const docCount = Math.max(0, target.doc_count - 1)
      const impact =
        docCount > 0
          ? `其中的 ${docCount} 篇文档、历史版本与附件都会一并删除，共 ${docCount} 篇文档受影响，且无法恢复。`
          : '该文档库目前没有文档，删除后无法恢复。'
      try {
        await ElMessageBox.confirm(
          `确定要删除文档库「${target.space_name}」吗？${impact}`,
          '删除文档库',
          { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' },
        )
      } catch {
        // 用户取消
        return false
      }

      try {
        await spacesStore.deleteSpace(target.identify)
        ElMessage.success('文档库已删除')
        return true
      } catch {
        ElMessage.error('删除失败')
        return false
      }
    } finally {
      removingKey.value = ''
    }
  }

  /**
   * 导出整库为 PDF。
   *
   * 导出能力由后端开关控制（`GET /export/formats` 的 `enabled`），
   * 关闭时导出接口返回 400，因此必须先查一次再决定是否显示入口（§6.5.6）。
   */
  async function exportSpace(key: string, name: string): Promise<void> {
    if (!exportEnabled.value || exportingKey.value) {
      return
    }
    exportingKey.value = key
    try {
      const blob = await exportPdf(key)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `${name}.pdf`
      link.click()
      URL.revokeObjectURL(url)
    } catch (error) {
      ElMessage.error(error instanceof Error ? error.message : '导出失败')
    } finally {
      exportingKey.value = ''
    }
  }

  /** 查询导出能力。 */
  async function loadExportCapability(): Promise<void> {
    try {
      const result = await fetchExportFormats()
      exportEnabled.value = result.enabled && result.formats.includes('pdf')
    } catch {
      exportEnabled.value = false
    }
  }

  return {
    exportingKey,
    exportEnabled,
    removingKey,
    removeSpace,
    exportSpace,
    loadExportCapability,
  }
}
