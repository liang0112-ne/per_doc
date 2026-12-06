/**
 * 编辑页的业务逻辑 —— 组合式函数（F12）。
 *
 * 与 `useReader.ts` / `useReaderWrite.ts` 的分工：
 * 本模块管「编辑态」—— 加载文档、编辑草稿、保存、冲突处理、自动保存接线。
 *
 * 关键契约（§6.5.3 / 后端 B7 乐观锁）：
 * - 保存必须携带 `version`，后端比对不一致时返回 409；
 * - 409 时**保留用户的未保存内容**（草稿与脏标记都不清），
 *   并弹出「内容已被其他会话修改，是否加载最新版本？」；
 * - 用户选择「加载最新版本」时丢弃本地草稿并重新拉取文档。
 *
 * 自动保存（前端规则 §9）：
 * 由 `document` store 内部的「500ms 防抖 + 30s 静默」定时器驱动，
 * 本模块只负责把草稿变更喂给 store，不重复实现定时逻辑。
 */

import { computed, ref, watch, type Ref, type WritableComputedRef } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { ApiError, fetchDocument } from '@/api'
import type { DocumentOut } from '@/api/types'
import { useDocumentStore } from '@/stores/document'

/** 编辑页状态。 */
export interface EditorState {
  /** 当前文档。 */
  currentDoc: Ref<DocumentOut | null>
  /** 当前草稿内容（可写，供编辑器 v-model 绑定）。 */
  draft: WritableComputedRef<string>
  /** 文档名（可编辑）。 */
  docName: Ref<string>
  /** 是否存在内容改动。 */
  dirty: Ref<boolean>
  /** 加载中。 */
  loading: Ref<boolean>
  /** 保存中。 */
  saving: Ref<boolean>
  /** 上次保存时间。 */
  lastSavedAt: Ref<number | null>
  /** 是否有改动（含改名）。 */
  hasChange: Ref<boolean>
  /** 加载文档。 */
  loadDocument: (key: string, documentId: number) => Promise<void>
  /** 更新文档名。 */
  updateName: (value: string) => void
  /** 手动保存。 */
  save: () => Promise<void>
  /** 加载最新版本（冲突后用户选择放弃本地内容时调用）。 */
  reloadLatest: () => Promise<void>
  /** 静默刷新文档（恢复历史版本后调用，不弹提示、不覆盖未保存标记以外的内容）。 */
  refresh: () => Promise<void>
  /** 发布（重新渲染）。 */
  publish: () => Promise<void>
  /** 离开页面前的未保存提醒。 */
  confirmLeave: () => Promise<boolean>
}

/**
 * 创建编辑页状态。
 *
 * @param spaceKey 文档库标识（由路由参数提供）
 * @param onSaved 保存成功后的回调（用于刷新左侧文档树，§5.4 A-2）
 */
export function useEditor(spaceKey: Ref<string>, onSaved?: () => void | Promise<void>): EditorState {
  const documentStore = useDocumentStore()

  const currentDoc = computed(() => documentStore.current)
  const dirty = computed(() => documentStore.dirty)
  const loading = computed(() => documentStore.loading)
  const saving = computed(() => documentStore.saving)
  const lastSavedAt = computed(() => documentStore.lastSavedAt)

  /** 草稿：写入即走 store 的防抖 / 静默自动保存。 */
  const draft = computed({
    get: () => documentStore.draft,
    set: (value: string) => documentStore.updateDraft(value),
  })

  /**
   * 文档名（本地副本，改名与保存一起提交）。
   *
   * 与 store 的 `current.document_name` 保持同步：
   * 用户在文档树上给**当前正打开**的文档改名后，
   * 顶栏的文档名输入框必须跟着变 —— 否则会出现
   * 「树上叫新名字、顶栏还叫旧名字」，而且用户点保存时
   * 会把旧名字又写回去（因为 `nameChanged` 为 false，不会带 name 提交，
   * 但界面上的旧名字会让人以为改名没生效）。
   */
  const docName = ref('')

  /** 名称是否被改动。 */
  const nameChanged = ref(false)

  /**
   * 跟随「外部改名」更新顶栏文档名。
   *
   * 场景：用户在文档树上给当前正打开的文档改名。
   * `documentStore.applyRenamed` 会改写 `current.document_name`，
   * 这里把它同步到顶栏输入框 —— 否则会出现
   * 「树上叫新名字、顶栏还叫旧名字」，
   * 用户会以为改名没生效，甚至手动点保存把旧名字覆盖回去。
   *
   * 只在「用户自己没有正在编辑名字」时同步：
   * 用户手动改到一半（`nameChanged` 为 true）时不能被外部值覆盖。
   */
  watch(
    () => currentDoc.value?.document_name,
    (nextName) => {
      if (nextName === undefined || nextName === docName.value) {
        return
      }
      if (nameChanged.value) {
        // 用户正在编辑名字，不覆盖
        return
      }
      docName.value = nextName
    },
  )

  /** 是否有改动（含改名）。 */
  const hasChange = computed(() => dirty.value || nameChanged.value)

  /** 加载文档。 */
  async function loadDocument(key: string, documentId: number): Promise<void> {
    try {
      const doc = await documentStore.loadDocument(key, documentId)
      docName.value = doc.document_name
      nameChanged.value = false
    } catch {
      ElMessage.error('文档加载失败')
    }
  }

  /** 更新文档名。 */
  function updateName(value: string): void {
    docName.value = value
    nameChanged.value = value !== (currentDoc.value?.document_name ?? '')
  }

  /**
   * 同步左侧文档树。
   *
   * 树的节点名即文档名，保存 / 改名之后必须刷新，否则左侧会显示旧名字。
   */
  async function syncTree(): Promise<void> {
    try {
      await onSaved?.()
    } catch {
      // 刷新树失败不影响编辑内容，忽略即可
    }
  }

  /**
   * 手动保存。
   *
   * 冲突（409）时弹确认框：
   * - 确认 → 加载最新版本，丢弃本地内容；
   * - 取消 → 保留本地内容，用户可自行复制后再保存。
   */
  async function save(): Promise<void> {
    const doc = currentDoc.value
    if (!doc) {
      return
    }
    const renaming = nameChanged.value
    // 记下本次保存提交的名字：请求在途期间用户可能又改了名，
    // 此时不能把「改名」标记清掉，否则这次改名会丢失
    const submittedName = docName.value
    try {
      await documentStore.save(spaceKey.value, {
        markdown: draft.value,
        ...(renaming
          ? { document_name: submittedName.trim() || doc.document_name }
          : {}),
      })
      // 只有当名字没有被再次改动时，才认为这次改名已经落库
      if (renaming && docName.value === submittedName) {
        nameChanged.value = false
        // 改名会影响树上的节点名，需刷新树；仅改正文时树不变，不必刷新
        await syncTree()
      }
      ElMessage.success('已保存')
    } catch (error) {
      if (error instanceof ApiError && error.isConflict) {
        await handleConflict()
        return
      }
      ElMessage.error(error instanceof Error ? error.message : '保存失败')
    }
  }

  /**
   * 处理乐观锁冲突。
   *
   * 关键：冲突时不动草稿与脏标记 —— 用户的编辑内容必须留在编辑器里，
   * 否则一次冲突就丢稿（前端规则 §6.2）。
   *
   * 「保留我的修改」分支会**刷新版本号但保留草稿**：
   * 若不刷新，用户再次保存仍会带上过期 version 而永远 409，
   * 就没有任何办法把自己的内容写进去了。刷新后用户再点保存即为「覆盖」，
   * 符合「我确认要保留我的内容」这一明确意图。
   */
  async function handleConflict(): Promise<void> {
    try {
      await ElMessageBox.confirm(
        '内容已被其他会话修改。是否加载最新版本？加载后将放弃你本地的未保存修改。',
        '保存冲突',
        {
          confirmButtonText: '加载最新版本',
          cancelButtonText: '保留我的修改',
          type: 'warning',
        },
      )
    } catch {
      // 用户选择保留本地修改：草稿仍在编辑器里，只刷新版本号以便再次保存
      const refreshed = await refreshVersion()
      if (refreshed) {
        ElMessage.warning('已保留本地修改，再次点击「保存」将覆盖对方的版本')
      }
      return
    }
    await reloadLatest()
  }

  /**
   * 只刷新版本号，保留本地草稿。
   *
   * @returns 是否刷新成功
   */
  async function refreshVersion(): Promise<boolean> {
    const doc = currentDoc.value
    if (!doc) {
      return false
    }
    try {
      const latest = await fetchDocument(spaceKey.value, doc.document_id)
      if (documentStore.current) {
        documentStore.current.version = latest.version
      }
      return true
    } catch {
      ElMessage.error('获取最新版本号失败，请刷新页面后重试')
      return false
    }
  }

  /** 加载最新版本（丢弃本地草稿）。 */
  async function reloadLatest(): Promise<void> {
    const doc = currentDoc.value
    if (!doc) {
      return
    }
    try {
      const latest = await fetchDocument(spaceKey.value, doc.document_id)
      documentStore.current = latest
      // 用 store 的专用入口替换草稿：推进修订号，
      // 避免在途的保存响应回来时用旧快照覆盖这份新内容
      documentStore.replaceDraftFromServer(latest.markdown)
      docName.value = latest.document_name
      nameChanged.value = false
      ElMessage.success('已加载最新版本')
    } catch {
      ElMessage.error('加载最新版本失败')
    }
  }

  /**
   * 静默刷新文档内容。
   *
   * 与 `reloadLatest` 的区别：不弹提示。用于「恢复历史版本」之后 ——
   * 恢复动作本身已经提示过成功，此处只需把服务端的新内容同步到编辑器，
   * 避免用户看到「已加载最新版本」这种与操作不符的文案。
   *
   * 注意：会丢弃本地未保存的草稿，调用方需先确认用户意图。
   */
  async function refresh(): Promise<void> {
    const doc = currentDoc.value
    if (!doc) {
      return
    }
    try {
      const latest = await fetchDocument(spaceKey.value, doc.document_id)
      documentStore.current = latest
      // 同 reloadLatest：推进修订号，避免在途的保存响应覆盖新内容
      documentStore.replaceDraftFromServer(latest.markdown)
      docName.value = latest.document_name
      nameChanged.value = false
    } catch {
      ElMessage.error('刷新文档失败')
    }
  }

  /** 发布文档（重新渲染后端 HTML）。 */
  async function publish(): Promise<void> {
    const doc = currentDoc.value
    if (!doc) {
      return
    }
    try {
      await documentStore.publishDocument(spaceKey.value, doc.document_id)
      ElMessage.success('已发布')
    } catch {
      ElMessage.error('发布失败')
    }
  }

  /**
   * 离开页面前的确认。
   *
   * 有未保存改动时弹确认框；用户确认放弃则返回 true。
   */
  async function confirmLeave(): Promise<boolean> {
    if (!hasChange.value) {
      return true
    }
    try {
      await ElMessageBox.confirm('有未保存的修改，确定要离开吗？', '离开编辑页', {
        confirmButtonText: '放弃修改并离开',
        cancelButtonText: '继续编辑',
        type: 'warning',
      })
      return true
    } catch {
      return false
    }
  }

  return {
    currentDoc,
    draft,
    docName,
    dirty,
    loading,
    saving,
    lastSavedAt,
    hasChange,
    loadDocument,
    updateName,
    save,
    reloadLatest,
    refresh,
    publish,
    confirmLeave,
  }
}
