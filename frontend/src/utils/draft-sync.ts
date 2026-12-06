/**
 * 草稿同步判定 —— 保存响应能否写回本地草稿的纯函数。
 *
 * 背景（编辑体验的核心不变式）：
 * 保存请求发出后用户可能又敲了几个字，服务端响应里带的是**请求发出那一刻**
 * 的内容快照。若无条件写回，用户刚输入的字符会凭空消失
 * （表现为「写入后自动清除」「回车后又被撤销」）。
 *
 * 判定依据是**本地修订号**：
 * - 发出请求时记下 `sentRevision`；
 * - 响应回来时读 `currentRevision`；
 * - 两者相等 → 期间没有新输入，可接受服务端内容；
 * - 不等 → 期间有新输入，保留本地草稿。
 *
 * 抽成纯函数的原因：这段判定是整个编辑体验的关键不变式，
 * 需要能在不启动浏览器与后端的情况下被断言（见 `scripts/check-draft-sync.ts`）。
 */

/** 同步判定的输入。 */
export interface DraftSyncInput {
  /** 请求发出时的本地修订号。 */
  sentRevision: number
  /** 响应到达时的本地修订号。 */
  currentRevision: number
  /** 服务端返回的 Markdown 内容；为空表示服务端未回传正文。 */
  serverMarkdown: string | null | undefined
  /** 本地当前草稿。 */
  localDraft: string
}

/** 同步判定的结果。 */
export interface DraftSyncResult {
  /** 应用后的草稿内容。 */
  draft: string
  /** 应用后是否仍有未保存的改动。 */
  isDirty: boolean
}

/**
 * 判定保存响应如何影响本地草稿。
 *
 * @param input 同步判定的输入
 * @returns 应用后的草稿与脏标记
 */
export function resolveDraftSync(input: DraftSyncInput): DraftSyncResult {
  const hasNewerLocalEdit = input.currentRevision !== input.sentRevision

  if (hasNewerLocalEdit) {
    // 用户在保存期间又输入了内容 —— 保留本地草稿，脏标记保持为 true，
    // 让后续的防抖保存把这批新内容也提交上去
    return { draft: input.localDraft, isDirty: true }
  }

  // 期间没有新输入 —— 接受服务端内容（服务端可能做过规范化）
  const serverMarkdown = input.serverMarkdown
  return {
    draft: serverMarkdown ?? input.localDraft,
    isDirty: false,
  }
}
