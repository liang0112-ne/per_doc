/**
 * 阅读页的读操作 —— 组合式函数。
 *
 * 与 `useReaderWrite.ts` 的分工：
 * - 本模块管「读」（加载库、打开文档、目录、访问授权）；
 * - `useReaderWrite.ts` 管「写」（新建 / 删除 / 移动 / 导出）。
 *
 * 拆开的原因：读写两套逻辑关注点不同，合并后单文件超过 300 行的上限
 * （前端规则 §13）。
 *
 * 组件不直接调 API 的规则仍然适用：本模块是 store 与 api 的编排者，
 * 它不是组件，但同样遵守「错误经 ElMessage 提示」。
 */

import { ref, type Ref } from 'vue'
import { ElMessage } from 'element-plus'

import { fetchDocument } from '@/api'
import type { DocumentOut, SpaceOut } from '@/api/types'
import { useSpacesStore } from '@/stores/spaces'
import type { TocEntry } from '@/utils/markdown'

/** 阅读页的读状态。 */
export interface ReaderState {
  /** 当前打开的文档。 */
  currentDoc: Ref<DocumentOut | null>
  /** 当前文档 id。 */
  activeId: Ref<number>
  /** 正文加载中。 */
  docLoading: Ref<boolean>
  /** 是否需要密码遮罩。 */
  needPassword: Ref<boolean>
  /** 密码校验中。 */
  passwordLoading: Ref<boolean>
  /** 密码错误信息。 */
  passwordError: Ref<string>
  /** 目录项。 */
  toc: Ref<TocEntry[]>
  /** 加载文档库与初始文档。 */
  loadSpace: (key: string, initialDocId?: number) => Promise<void>
  /** 打开指定文档。 */
  openDocument: (key: string, documentId: number) => Promise<void>
  /** 提交访问密码。 */
  submitPassword: (key: string, password: string) => Promise<void>
}

/**
 * 创建阅读页的读状态。
 *
 * @param onDocOpened 文档打开后的回调（用于同步地址栏）
 * @param onDocClosed 文档关闭后的回调（用于清理地址栏参数）
 */
export function useReader(onDocOpened?: (id: number) => void, onDocClosed?: () => void): ReaderState {
  const spacesStore = useSpacesStore()

  const currentDoc = ref<DocumentOut | null>(null)
  const activeId = ref(0)
  const docLoading = ref(false)
  const needPassword = ref(false)
  const passwordLoading = ref(false)
  const passwordError = ref('')
  const toc = ref<TocEntry[]>([])

  /** 打开指定文档。 */
  async function openDocument(key: string, documentId: number): Promise<void> {
    if (!key) {
      return
    }
    activeId.value = documentId
    docLoading.value = true
    try {
      const detail = await fetchDocument(key, documentId)
      currentDoc.value = detail
      onDocOpened?.(documentId)
    } catch {
      ElMessage.error('文档加载失败')
      currentDoc.value = null
      onDocClosed?.()
    } finally {
      docLoading.value = false
    }
  }

  /**
   * 载入文档库名（用于密码遮罩的标题）。
   *
   * 未授权时 `GET /spaces/{key}` 返回 403（后端刻意不泄露私有库信息），
   * 公开列表 `GET /spaces` 里也不含私有库 —— 因此遮罩标题会回退为默认文案。
   * 授权后库名由树的 `space` 字段补齐。
   */
  async function loadSpaceName(key: string): Promise<void> {
    try {
      if (!spacesStore.loaded) {
        await spacesStore.loadSpaces()
      }
      const brief = spacesStore.spaces.find((item) => item.identify === key)
      if (brief && !spacesStore.currentSpace) {
        spacesStore.currentSpace = {
          ...(spacesStore.currentSpace ?? ({} as SpaceOut)),
          space_id: brief.space_id,
          space_name: brief.space_name,
          identify: brief.identify,
          description: brief.description,
        }
      }
    } catch {
      // 列表拉取失败时遮罩标题退化为默认文案，不影响功能
    }
  }

  /** 加载文档库与初始文档。 */
  async function loadSpace(key: string, initialDocId = 0): Promise<void> {
    if (!key) {
      return
    }

    // 先查访问授权状态：私有库未授权时不再请求树
    try {
      const granted = await spacesStore.checkSpaceAccess(key)
      needPassword.value = !granted
      if (!granted) {
        spacesStore.clearCurrent()
        await loadSpaceName(key)
        return
      }
    } catch {
      // 访问状态查询失败（404 等）不直接判定为需要密码，
      // 交给下面的树请求给出真实错误
      needPassword.value = false
    }

    try {
      await spacesStore.loadTree(key)
    } catch {
      ElMessage.error('文档库不存在或无权访问')
      return
    }

    // 初始文档：优先取指定 id，其次取树中第一个可见节点
    const first = spacesStore.tree[0]
    if (initialDocId) {
      await openDocument(key, initialDocId)
    } else if (first) {
      await openDocument(key, first.document_id)
    }
  }

  /** 提交访问密码。 */
  async function submitPassword(key: string, password: string): Promise<void> {
    passwordLoading.value = true
    passwordError.value = ''
    try {
      const granted = await spacesStore.submitSpaceAccess(key, password)
      if (!granted) {
        passwordError.value = '密码不正确'
        return
      }
      needPassword.value = false
      await loadSpace(key)
    } catch {
      passwordError.value = '密码不正确'
    } finally {
      passwordLoading.value = false
    }
  }

  return {
    currentDoc,
    activeId,
    docLoading,
    needPassword,
    passwordLoading,
    passwordError,
    toc,
    loadSpace,
    openDocument,
    submitPassword,
  }
}
