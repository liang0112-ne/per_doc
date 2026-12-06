/**
 * 文档状态：当前打开的文档、编辑态、自动保存。
 *
 * 乐观锁约定（§6.5.3 / 后端 B7）：
 * 保存必须携带 `version`，后端比对不一致时返回 409。
 * 本 store 把 409 抛给调用方，由编辑页弹「内容已被其他会话修改」提示，
 * 而不是在这里静默重试 —— 静默重试会覆盖掉别人的修改。
 *
 * ★ 本地草稿优先原则（编辑体验的核心不变式）：
 * 服务端返回的内容**永远不能覆盖用户正在编辑的草稿**。
 * 保存请求发出后用户可能又敲了几个字，若把响应里的旧快照写回草稿，
 * 用户刚输入的字符会凭空消失（表现为「写入后自动清除」「回车被撤销」）。
 * 因此本 store 用 `revision`（本地修订号）判定「保存期间用户是否又改过」：
 * - 没改过 → 接受服务端内容并清脏标记；
 * - 改过 → 只更新版本号，保留本地草稿，脏标记保持不变。
 */

import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import {
  createDocument as createDocumentApi,
  deleteDocument as deleteDocumentApi,
  fetchDocument as fetchDocumentApi,
  moveDocument as moveDocumentApi,
  publishDocument as publishDocumentApi,
  updateDocument as updateDocumentApi,
  updateDocumentLite as updateDocumentLiteApi,
  type DocumentCreate,
  type DocumentMove,
  type DocumentOut,
  type DocumentUpdate,
} from '@/api'
import { resolveDraftSync } from '@/utils/draft-sync'

/**
 * 自动保存的静默间隔（毫秒）—— 距上次输入超过该时长才真正发请求。
 *
 * 与防抖定时器并存的原因：防抖依赖「用户持续输入」，一旦用户停下就必然触发；
 * 静默定时器则覆盖「防抖窗口内又发生大量编辑导致防抖被不断推迟」的情况，
 * 保证即使一直打字也会定期落盘，不会无限推迟保存。
 */
export const AUTOSAVE_IDLE_MS = 30_000

/**
 * 自动保存的防抖间隔（毫秒）—— 停止输入该时长后触发一次保存。
 *
 * 取 1500ms 而非更短的值：过短的防抖会让保存请求频繁在途，
 * 既拖慢打字（响应回来要解析整篇文档），又让「保存期间又输入」的窗口变长。
 */
export const AUTOSAVE_DEBOUNCE_MS = 1_500

/** 文档 store。 */
export const useDocumentStore = defineStore('document', () => {
  /** 当前打开的文档详情。 */
  const current = ref<DocumentOut | null>(null)

  /**
   * 当前文档所属的文档库标识（字符串）。
   *
   * 接口路径用的是标识而非数字 id，因此保存 / 发布都需要它；
   * 不能用 `current.space_id` 代替 —— 那是数字。
   */
  const currentKey = ref('')

  /** 编辑器中的 Markdown 文本（未保存的草稿）。 */
  const draft = ref('')

  /** 是否处于编辑模式。 */
  const editing = ref(false)

  /** 是否存在未保存的改动。 */
  const dirty = ref(false)

  /** 加载中。 */
  const loading = ref(false)

  /** 保存中。 */
  const saving = ref(false)

  /** 上次保存时间（毫秒时间戳）。 */
  const lastSavedAt = ref<number | null>(null)

  /**
   * 本地修订号 —— 每次用户编辑内容 +1。
   *
   * 用途：保存请求发出时记下当时的修订号，响应回来时比对。
   * 若修订号变了，说明用户在等待期间又输入了内容，
   * 此时绝不能用服务端返回的旧内容覆盖本地草稿。
   */
  const revision = ref(0)

  /** 自动保存定时器句柄。 */
  let debounceTimer: number | undefined

  /** 静默保存定时器句柄。 */
  let idleTimer: number | undefined

  /** 当前文档的 version —— 乐观锁依据。 */
  const version = computed(() => current.value?.version ?? 0)

  /** 是否可编辑（有内容且未在保存中）。 */
  const canSave = computed(() => current.value !== null && dirty.value && !saving.value)

  /** 加载文档详情。 */
  async function loadDocument(key: string, documentId: number): Promise<DocumentOut> {
    loading.value = true
    try {
      const doc = await fetchDocumentApi(key, documentId)
      current.value = doc
      currentKey.value = key
      draft.value = doc.markdown ?? ''
      dirty.value = false
      // 换文档等于换了一篇内容，修订号重新计数
      revision.value = 0
      // 保存时间属于「当前文档」的状态，切换文档后不能沿用上一个文档的时间
      lastSavedAt.value = null
      return doc
    } finally {
      loading.value = false
    }
  }

  /** 新建文档。 */
  async function createDocument(key: string, payload: DocumentCreate): Promise<DocumentOut> {
    return createDocumentApi(key, payload)
  }

  /** 删除文档。 */
  async function deleteDocument(key: string, documentId: number): Promise<number> {
    const result = await deleteDocumentApi(key, documentId)
    if (current.value?.document_id === documentId) {
      reset()
    }
    return result.removed
  }

  /** 移动 / 排序文档。 */
  async function moveDocument(key: string, documentId: number, payload: DocumentMove): Promise<DocumentOut> {
    return moveDocumentApi(key, documentId, payload)
  }

  /** 重新渲染并发布文档。 */
  async function publishDocument(key: string, documentId: number): Promise<void> {
    await publishDocumentApi(key, documentId)
  }

  /**
   * 保存文档。
   *
   * ★ 关键约束：响应回来时**不能无条件**把服务端 markdown 写回草稿。
   * 请求发出后用户可能又输入了内容，此时服务端返回的是旧快照，
   * 写回会抹掉用户刚敲的字。因此用修订号判定：
   * 期间没有新输入才接受服务端内容；否则只更新版本号，保留本地草稿。
   *
   * @param key 文档库标识；省略时用当前文档所属的库
   * @param patch 需要修改的字段；不传 markdown 时保存当前草稿
   * @param lite 是否使用轻量响应（自动保存用，省去正文与渲染 HTML 的传输）
   * @returns 保存后的文档（含新的 version）
   */
  async function save(
    key?: string,
    patch?: Partial<DocumentUpdate>,
    lite = false,
  ): Promise<DocumentOut> {
    if (!current.value) {
      throw new Error('没有正在编辑的文档')
    }
    const spaceKey = key ?? currentKey.value
    if (!spaceKey) {
      throw new Error('缺少文档库标识，无法保存')
    }
    saving.value = true
    // 记下本次请求发出时的修订号，响应回来时据此判断用户是否又改过
    const sentRevision = revision.value
    try {
      const payload: DocumentUpdate = {
        ...(patch ?? {}),
        markdown: patch?.markdown ?? draft.value,
        // 允许调用方显式传入 version（用于测试冲突路径）；
        // 正常保存一律用当前文档的版本号。
        version: patch?.version ?? current.value.version,
      }
      if (lite) {
        // 轻量响应：只回传版本号等必要字段，不含正文与渲染 HTML。
        // 自动保存走这条路，避免长文档每次都把全文传回浏览器做 JSON 解析。
        const brief = await updateDocumentLiteApi(
          spaceKey,
          current.value.document_id,
          payload,
        )
        current.value = { ...current.value, version: brief.version }
        const synced = resolveDraftSync({
          sentRevision,
          currentRevision: revision.value,
          // 轻量响应没有正文，服务端不会改动用户的原文 —— 保留本地草稿
          serverMarkdown: null,
          localDraft: draft.value,
        })
        draft.value = synced.draft
        dirty.value = synced.isDirty
        lastSavedAt.value = Date.now()
        return current.value
      }

      const doc = await updateDocumentApi(spaceKey, current.value.document_id, payload)
      current.value = doc
      const synced = resolveDraftSync({
        sentRevision,
        currentRevision: revision.value,
        serverMarkdown: doc.markdown,
        localDraft: draft.value,
      })
      draft.value = synced.draft
      dirty.value = synced.isDirty
      lastSavedAt.value = Date.now()
      return doc
    } finally {
      saving.value = false
    }
  }

  /** 设置编辑态。 */
  function setEditing(value: boolean): void {
    editing.value = value
  }

  /**
   * 更新草稿并标记为「有改动」。
   *
   * 同时触发防抖保存与静默保存两个定时器（前端规则 §9）。
   */
  function updateDraft(value: string): void {
    draft.value = value
    // 修订号递增：用于识别「保存请求在途期间用户又改了内容」
    revision.value += 1
    dirty.value = true
    scheduleAutosave()
  }

  /** 安排自动保存。 */
  function scheduleAutosave(): void {
    clearTimers()
    debounceTimer = setTimeout(() => {
      debounceTimer = undefined
      void runAutosave()
    }, AUTOSAVE_DEBOUNCE_MS) as unknown as number

    idleTimer = setTimeout(() => {
      idleTimer = undefined
      void runAutosave()
    }, AUTOSAVE_IDLE_MS) as unknown as number
  }

  /** 执行自动保存；失败静默（错误由手动保存路径提示）。 */
  async function runAutosave(): Promise<void> {
    if (!current.value || !dirty.value || saving.value) {
      return
    }
    try {
      // 自动保存走轻量响应：正文不回传，避免长文档每次都做全文 JSON 解析
      await save(currentKey.value, undefined, true)
    } catch {
      // 自动保存失败不打扰用户：静默保存的语义是「尽力而为」，
      // 用户下次手动保存或离开页面时会得到真正的错误提示
    }
  }

  /**
   * 用服务端内容整体替换草稿。
   *
   * 用于「加载最新版本」「恢复历史版本」这类**用户明确要求丢弃本地草稿**的场景。
   * 与 `updateDraft` 的区别：这里会推进修订号，
   * 使在途的保存响应回来时判定为「期间有新变更」，不会用旧快照覆盖新内容。
   *
   * @param markdown 服务端返回的 Markdown 源码
   */
  function replaceDraftFromServer(markdown: string | null | undefined): void {
    draft.value = markdown ?? ''
    // 修订号推进：让在途的保存响应识别出「内容已被外部替换」，不覆盖草稿
    revision.value += 1
    dirty.value = false
  }

  /**
   * 同步「外部改名」的结果到当前编辑态。
   *
   * 场景：用户在文档树上给一篇**正开着编辑页**的文档改了名。
   * 后端改名会自增 version，而本 store 缓存的还是旧 version ——
   * 不同步的话，用户接着保存正文就会带着过期 version 撞 409，
   * 表现为「刚改完名字，正文就存不进去了」。
   *
   * 注意：**不动草稿**。改名不影响正文，用户正在写的内容必须原样保留。
   *
   * @param documentId 被改名的文档 id
   * @param documentName 新名称
   * @param version 服务端改名后的新版本号
   */
  function applyRenamed(documentId: number, documentName: string, version: number): void {
    if (!current.value || current.value.document_id !== documentId) {
      return
    }
    current.value = { ...current.value, document_name: documentName, version }
  }

  /** 清理定时器。 */
  function clearTimers(): void {
    if (debounceTimer !== undefined) {
      clearTimeout(debounceTimer)
      debounceTimer = undefined
    }
    if (idleTimer !== undefined) {
      clearTimeout(idleTimer)
      idleTimer = undefined
    }
  }

  /** 重置全部状态。 */
  function reset(): void {
    clearTimers()
    current.value = null
    currentKey.value = ''
    draft.value = ''
    editing.value = false
    dirty.value = false
    saving.value = false
    lastSavedAt.value = null
  }

  return {
    current,
    currentKey,
    draft,
    editing,
    dirty,
    loading,
    saving,
    lastSavedAt,
    version,
    canSave,
    loadDocument,
    createDocument,
    deleteDocument,
    moveDocument,
    publishDocument,
    save,
    setEditing,
    updateDraft,
    replaceDraftFromServer,
    applyRenamed,
    clearTimers,
    reset,
  }
})
