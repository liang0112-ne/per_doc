/**
 * 文档库状态。
 *
 * 持有：文档库列表（含分组）、当前文档库详情、当前文档树。
 *
 * 关键契约（§6.5.4 陷阱二）：
 * 后端的文档树是「根节点 → 顶层文档」两层结构，根节点是真实文档，
 * 会计入 `doc_count` / `total`，但不应作为可见条目展示。
 * 本 store 用 `utils/contract.ts` 的纯函数统一处理，前端各处不再各写一遍。
 *
 * 展开态放在本地（`expandedIds`）而非改写树节点：
 * 后端虽有 `is_open` 字段与展开接口，但那是「跨会话的阅读偏好」，
 * 本地保存足以满足交互需求，且避免每次展开都发一次写请求。
 */

import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import {
  checkAccess,
  createSpace as createSpaceApi,
  deleteSpace as deleteSpaceApi,
  fetchSpace as fetchSpaceApi,
  fetchTree as fetchTreeApi,
  listSpaces as listSpacesApi,
  submitAccess as submitAccessApi,
  updateSpace as updateSpaceApi,
  type SpaceBrief,
  type SpaceCreate,
  type SpaceListOut,
  type SpaceOut,
  type SpaceUpdate,
  type TreeNodeOut,
} from '@/api'
import { findTreeNode, fixDocCount, stripRootNode } from '@/utils/contract'

/** 文档库 store。 */
export const useSpacesStore = defineStore('spaces', () => {
  /** 文档库列表原始数据。 */
  const spaces = ref<SpaceBrief[]>([])

  /** 列表接口返回的分组名。 */
  const groups = ref<string[]>([])

  /** 当前打开的文档库详情。 */
  const currentSpace = ref<SpaceOut | null>(null)

  /** 当前文档库的原始终端树（含根节点）。 */
  const rawTree = ref<TreeNodeOut[]>([])

  /** 列表加载中。 */
  const loading = ref(false)

  /** 文档树加载中。 */
  const treeLoading = ref(false)

  /** 列表已加载过（用于避免重复请求）。 */
  const loaded = ref(false)

  /**
   * 可见的顶层文档节点（已剥离根节点）。
   *
   * 树组件直接消费这个 computed，不直接用 rawTree。
   */
  const tree = computed<TreeNodeOut[]>(() => stripRootNode(rawTree.value))

  /** 文档库总数。 */
  const total = computed(() => spaces.value.length)

  /** 全部文档的总数（已扣掉各库的根节点）。 */
  const totalDocCount = computed(() =>
    spaces.value.reduce((sum, space) => sum + fixDocCount(space.doc_count), 0),
  )

  /** 按分组归类的文档库。 */
  const groupedSpaces = computed<Record<string, SpaceBrief[]>>(() => {
    const result: Record<string, SpaceBrief[]> = {}
    for (const space of spaces.value) {
      const key = space.group_name || DEFAULT_GROUP_NAME
      if (!result[key]) {
        result[key] = []
      }
      result[key].push(space)
    }
    return result
  })

  /**
   * 拉取文档库列表。
   *
   * @param keyword 名称 / 标识关键字过滤
   * @param groupName 分组过滤
   */
  async function loadSpaces(params?: { keyword?: string; group_name?: string }): Promise<void> {
    loading.value = true
    try {
      const result: SpaceListOut = await listSpacesApi(params)
      spaces.value = result.items ?? []
      groups.value = result.groups ?? []
      loaded.value = true
    } finally {
      loading.value = false
    }
  }

  /** 拉取文档库详情。 */
  async function loadSpace(key: string): Promise<SpaceOut> {
    const space = await fetchSpaceApi(key)
    currentSpace.value = space
    return space
  }

  /** 拉取文档树。 */
  async function loadTree(key: string): Promise<void> {
    treeLoading.value = true
    try {
      const result = await fetchTreeApi(key)
      rawTree.value = result.tree ?? []
      // 树接口已带空间基本信息；若详情尚未加载则用它补齐，避免额外请求
      if (!currentSpace.value || currentSpace.value.identify !== result.space.identify) {
        currentSpace.value = {
          ...(currentSpace.value ?? ({} as SpaceOut)),
          space_id: result.space.space_id,
          space_name: result.space.space_name,
          identify: result.space.identify,
          description: result.space.description,
        }
      }
    } finally {
      treeLoading.value = false
    }
  }

  /** 新建文档库。 */
  async function createSpace(payload: SpaceCreate): Promise<SpaceOut> {
    const space = await createSpaceApi(payload)
    await loadSpaces()
    return space
  }

  /** 更新文档库。 */
  async function updateSpace(key: string, payload: SpaceUpdate): Promise<SpaceOut> {
    const space = await updateSpaceApi(key, payload)
    await loadSpaces()
    if (currentSpace.value?.identify === key) {
      currentSpace.value = space
    }
    return space
  }

  /** 删除文档库。 */
  async function deleteSpace(key: string): Promise<void> {
    await deleteSpaceApi(key)
    if (currentSpace.value?.identify === key) {
      clearCurrent()
    }
    await loadSpaces()
  }

  /** 查询私有库的访问授权状态。 */
  async function checkSpaceAccess(key: string): Promise<boolean> {
    const result = await checkAccess(key)
    return result.granted
  }

  /** 提交私有库的访问密码。 */
  async function submitSpaceAccess(key: string, password: string): Promise<boolean> {
    const result = await submitAccessApi(key, { password })
    return result.granted
  }

  /** 在可见树中按 id 查找节点。 */
  function findNode(documentId: number): TreeNodeOut | null {
    return findTreeNode(tree.value, documentId)
  }

  /** 清空当前文档库与树（切换文档库时调用）。 */
  function clearCurrent(): void {
    currentSpace.value = null
    rawTree.value = []
  }

  return {
    spaces,
    groups,
    currentSpace,
    /** 原始终端树（含根节点）。组件应消费 `tree`，此字段仅供调试与契约核对。 */
    rawTree,
    tree,
    loading,
    treeLoading,
    loaded,
    total,
    totalDocCount,
    groupedSpaces,
    loadSpaces,
    loadSpace,
    loadTree,
    createSpace,
    updateSpace,
    deleteSpace,
    checkSpaceAccess,
    submitSpaceAccess,
    findNode,
    clearCurrent,
  }
})

/** 未归类的文档库归入的默认分组名。 */
export const DEFAULT_GROUP_NAME = '默认分组'
