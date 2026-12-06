/**
 * 文档库管理 —— 阅读页与编辑页共用的组合式函数。
 *
 * 为什么抽出来：
 * 阅读页与编辑页都需要「编辑文档库 / 导出整库 / 删除文档库」这三个动作，
 * 两处各写一遍必然漂移（尤其是删除后的善后逻辑：阅读页回首页、编辑页也要回首页）。
 * 本模块把这套编排收敛到一处，页面只负责挂载对话框与传参。
 *
 * 与 `useSpaceWrite.ts` 的分工：
 * - `useSpaceWrite.ts` 是**底层动作**（发请求、弹确认框），不含页面路由；
 * - 本模块是**页面编排**（对话框开关、删除后跳转、刷新树）。
 */

import { ref, type Ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import { useSpaceWrite } from '@/composables/useSpaceWrite'
import { useSpacesStore } from '@/stores/spaces'

/** 文档库管理状态。 */
export interface SpaceManagementState {
  /** 编辑文档库对话框是否打开。 */
  editVisible: Ref<boolean>
  /** 文档库级写操作（删除 / 整库导出）。 */
  writer: ReturnType<typeof useSpaceWrite>
  /** 打开文档库编辑对话框。 */
  openEdit: () => void
  /** 导出整库为 PDF。 */
  exportSpace: (identify: string, name: string) => void
  /** 删除文档库；成功后回到首页。 */
  removeSpace: (identify: string) => Promise<void>
  /** 文档库编辑成功后的回调（刷新树，让库名同步）。 */
  onSaved: () => Promise<void>
}

/**
 * 创建文档库管理状态。
 *
 * @param spaceKey 当前文档库标识（刷新树时用）
 */
export function useSpaceManagement(spaceKey: Ref<string>): SpaceManagementState {
  const router = useRouter()
  const spacesStore = useSpacesStore()
  const writer = useSpaceWrite()

  /** 编辑文档库对话框是否打开。 */
  const editVisible = ref(false)

  /** 打开文档库编辑对话框。 */
  function openEdit(): void {
    editVisible.value = true
  }

  /** 导出整库为 PDF。 */
  function exportSpace(identify: string, name: string): void {
    void writer.exportSpace(identify, name)
  }

  /**
   * 删除文档库。
   *
   * 删除后当前页面已无内容可读 —— 回到首页比停在空白的页面更合理。
   */
  async function removeSpace(identify: string): Promise<void> {
    const space = spacesStore.currentSpace
    if (!space || space.identify !== identify) {
      ElMessage.error('文档库信息加载失败，无法删除')
      return
    }
    const removed = await writer.removeSpace(space)
    if (removed) {
      void router.push({ name: 'home' })
    }
  }

  /**
   * 文档库编辑成功后的回调。
   *
   * 改名后重新拉树 —— 树接口会带回库名，刷新后侧栏与面包屑才同步。
   */
  async function onSaved(): Promise<void> {
    await spacesStore.loadTree(spaceKey.value)
  }

  return {
    editVisible,
    writer,
    openEdit,
    exportSpace,
    removeSpace,
    onSaved,
  }
}
