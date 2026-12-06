/**
 * 编辑页的文档树逻辑 —— 组合式函数。
 *
 * 从 `EditorView.vue` 拆出来的原因（前端规则 §13）：
 * 树的「新建 / 删除 / 移动 / 选中」四个动作各有分支与副作用，
 * 与页面布局无关，留在页面里会让文件逼近 300 行上限。
 *
 * 与 `useTreeWrite.ts` 的分工：
 * - `useTreeWrite.ts` 管「怎么调接口」（新建 / 删除 / 移动的请求与提示）；
 * - 本模块管「在编辑页里，这些动作之后页面该怎么走」（切文档、离开页面）。
 */

import { computed, ref, type ComputedRef, type Ref } from 'vue'
import type { Router } from 'vue-router'

import { useTreeWrite } from '@/composables/useTreeWrite'

/** 编辑页树交互的状态。 */
export interface EditorTreeState {
  /** 当前选中的树节点 id。 */
  activeTreeId: Ref<number>
  /** 有未保存修改的节点 id（0 表示没有脏节点）。 */
  dirtyId: ComputedRef<number>
  /** 选中节点：跳到该文档的编辑页。 */
  onSelect: (id: number) => void
  /** 新建子文档。 */
  onCreate: (payload: { parentId: number }) => Promise<void>
  /** 重命名文档。 */
  onRename: (payload: { id: number; name: string }) => Promise<void>
  /** 删除文档。 */
  onRemove: (payload: { id: number; name: string; descendants: number }) => Promise<void>
  /** 移动 / 排序文档。 */
  onMove: (payload: { id: number; parentId: number; order: number | null }) => void
}

/**
 * 创建编辑页的树交互。
 *
 * @param spaceKey 文档库标识
 * @param documentId 当前编辑的文档 id
 * @param isDirty 当前文档是否有未保存修改
 * @param mobileTreeOpen 移动端抽屉的开关（选中 / 建完新文档后要收起）
 * @param router 路由实例（用于跳转）
 * @param onLeaveCurrent 删除当前文档后的回调（回到阅读页）
 */
export function useEditorTree(
  spaceKey: Ref<string>,
  documentId: Ref<number>,
  isDirty: Ref<boolean>,
  mobileTreeOpen: Ref<boolean>,
  router: Router,
  onLeaveCurrent: () => void,
): EditorTreeState {
  const treeWrite = useTreeWrite()

  /** 当前选中的树节点 id。 */
  const activeTreeId = ref<number>(documentId.value)

  /** 有未保存修改的节点 id（§5.4 A-3）。 */
  const dirtyId = computed(() => (isDirty.value ? documentId.value : 0))

  /** 选中节点：跳到该文档的编辑页。 */
  function onSelect(id: number): void {
    if (id === documentId.value) {
      return
    }
    activeTreeId.value = id
    mobileTreeOpen.value = false
    void router.push({ name: 'editor', params: { key: spaceKey.value, id } })
  }

  /**
   * 新建子文档（§5.4 A-1）。
   *
   * 新建后自动切到新文档 —— 用户刚建完文档，意图显然是去写它，
   * 停在旧文档上等于多一次点击。
   */
  async function onCreate(payload: { parentId: number }): Promise<void> {
    const createdId = await treeWrite.createDoc(spaceKey.value, payload.parentId)
    if (createdId === null) {
      return
    }
    activeTreeId.value = createdId
    mobileTreeOpen.value = false
    await router.push({ name: 'editor', params: { key: spaceKey.value, id: createdId } })
  }

  /**
   * 重命名文档（§5.4 A-1）。
   *
   * 改名会自增文档版本号，`useTreeWrite.renameDoc` 内部已同步
   * `document store` 的 version —— 否则当前打开的文档接着保存正文
   * 会带着过期 version 撞 409。
   */
  async function onRename(payload: { id: number; name: string }): Promise<void> {
    await treeWrite.renameDoc(spaceKey.value, payload.id, payload.name)
  }

  /**
   * 删除文档（§5.4 A-1）。
   *
   * 删除的若是当前正在编辑的文档，必须离开编辑页 ——
   * 文档已经不存在了，编辑器里还留着它的草稿会误导用户。
   */
  async function onRemove(payload: { id: number; name: string; descendants: number }): Promise<void> {
    const isCurrent = payload.id === documentId.value
    await treeWrite.removeDoc(spaceKey.value, payload.id, payload.name, payload.descendants)
    if (!isCurrent) {
      return
    }
    onLeaveCurrent()
  }

  /**
   * 移动 / 排序文档（§5.4 A-1）。
   *
   * 若移动的是当前正在编辑的文档，编辑器的路由参数不变，
   * 但服务端结构已变 —— 重新拉一次树即可，无需重载文档。
   */
  function onMove(payload: { id: number; parentId: number; order: number | null }): void {
    void treeWrite.moveDoc(spaceKey.value, payload.id, payload.parentId, payload.order)
  }

  return {
    activeTreeId,
    dirtyId,
    onSelect,
    onCreate,
    onRename,
    onRemove,
    onMove,
  }
}
