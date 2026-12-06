/**
 * 审批参数差异的前端计算（编辑中的**实时** diff）。
 *
 * **为什么前端也要算一遍**：审批单**待决**时，服务端还没有「after」——
 * 用户正在输入框里改参数，还没有提交。只有服务端才知道最终落库用了什么。
 * 但用户在提交**之前**就该看到「我改了什么」—— 等提交完再看已经晚了
 * （那时按钮已经点下去了）。
 *
 * **为什么规则必须与服务端一致**（`agent/app/approvals/diff.py`）：
 * 服务端在审批单落库时会存一份权威 diff，前端在提交前算的是**预览**。
 * 两处口径若不一致，用户会看到「预览说改了 3 项，提交后说改了 5 项」。
 * 因此字段标签、长文本阈值、缺失/空值的区分都与服务端逐条对齐。
 *
 * **只做展示，不做裁决**：这个模块不决定「能不能批准」——
 * 那由后端的审批闭环负责（规则 A10）。
 */

/** 长文本的阈值 —— 与服务端 `LONG_TEXT_THRESHOLD` 一致。 */
const LONG_TEXT_THRESHOLD = 120

/** 长文本的展示上限 —— 与服务端 `LONG_TEXT_PREVIEW` 一致。 */
const LONG_TEXT_PREVIEW = 80

/** 字段名 → 人话标签 —— 与服务端 `FIELD_LABELS` 一致。 */
const FIELD_LABELS: Record<string, string> = {
  space: '文档库',
  document_id: '目标文档',
  document_name: '文档名称',
  markdown: '正文',
  parent_id: '父节点',
  target_parent_id: '目标父节点',
  version: '版本号',
  title: '标题',
  content: '内容',
  name: '名称',
}

/** 差异条目。 */
export interface ApprovalDiffItem {
  /** 原始字段名 */
  field: string
  /** 人话标签 */
  label: string
  /** 原值展示文本 */
  before: string
  /** 新值展示文本 */
  after: string
  /** 改动性质 */
  kind: 'added' | 'removed' | 'changed' | 'text'
  /** 长文本的体量差异描述 */
  delta?: string
}

/**
 * 取字段的人话标签。
 *
 * @param field 字段名
 * @returns 人话标签；未登记的字段回落到原字段名
 */
export function diffLabel(field: string): string {
  return FIELD_LABELS[field] ?? field
}

/**
 * 把参数值渲染成给人看的一行文本。
 *
 * @param value 参数值
 * @returns 展示文本
 */
export function diffFormatValue(value: unknown): string {
  if (value === null || value === undefined) {
    return '（无）'
  }
  if (typeof value === 'boolean') {
    return value ? '是' : '否'
  }
  if (typeof value === 'string') {
    const text = value.trim()
    if (!text) {
      return '（空）'
    }
    if (text.length > LONG_TEXT_THRESHOLD) {
      return `${text.slice(0, LONG_TEXT_PREVIEW)}…（共 ${text.length} 字）`
    }
    return text
  }
  if (typeof value === 'number') {
    return String(value)
  }
  if (Array.isArray(value)) {
    return `（${value.length} 项的列表）`
  }
  if (typeof value === 'object') {
    return `（${Object.keys(value as Record<string, unknown>).length} 个字段的对象）`
  }
  return String(value)
}

/**
 * 判定一次改动的性质。
 *
 * **判据顺序与服务端 `app/approvals/diff.py` 一致**：先判「有无」，
 * 再判「是不是文本」。先判文本的话，「新增一个字符串字段」会被判成
 * `text` —— 但它明明是**新增**（没有前值可比）。
 *
 * @param before 原值
 * @param after 新值
 * @returns 改动性质
 */
function changeKind(before: unknown, after: unknown): ApprovalDiffItem['kind'] {
  if (before === null || before === undefined) {
    return 'added'
  }
  if (after === null || after === undefined) {
    return 'removed'
  }
  if (typeof before === 'string' || typeof after === 'string') {
    return 'text'
  }
  return 'changed'
}

/**
 * 按行切分文本（跨平台一致的切法）。
 *
 * **为什么不用 `String.prototype.split('\n')`**：Windows 的换行是
 * `\r\n`，直接按 `\n` 切会留下一堆行尾 `\r`。这里显式处理三种换行符，
 * 与服务端 `app/approvals/diff.py` 的 `_split_lines` 逐字对齐。
 *
 * @param text 文本
 * @returns 行列表
 */
function splitLines(text: string): string[] {
  if (!text) {
    return []
  }
  return text.replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n')
}

/**
 * 计算两段文本的体量差异描述。
 *
 * **按行计数而不是按字计数**：审批人关心的是「改了几段」，
 * 按行更贴近直觉。按字的话「改了 180 个字」反而更难判断量级。
 *
 * @param before 原文本
 * @param after 新文本
 * @returns 差异描述；无差异时返回空串
 */
function textDelta(before: unknown, after: unknown): string {
  const beforeText = typeof before === 'string' ? before : ''
  const afterText = typeof after === 'string' ? after : ''
  // 按去空白后的行做匹配 —— 纯空白差异不该被报成「改了 1 行」。
  // 切分规则与服务端 `app/approvals/diff.py` 的 `_split_lines` 逐字对齐。
  const beforeLines = splitLines(beforeText).map((line) => line.trim())
  const afterLines = splitLines(afterText).map((line) => line.trim())

  // 逐行做最长公共子序列匹配 —— 与服务端的 difflib.SequenceMatcher 同源。
  // 行数在审批场景下通常只有几十行，直接用 O(n*m) 的 DP 就够，
  // 引入完整的 LCS 回溯算法反而是过度设计。
  const rows = beforeLines.length
  const cols = afterLines.length
  const table: number[][] = Array.from({ length: rows + 1 }, () =>
    new Array<number>(cols + 1).fill(0),
  )
  for (let i = rows - 1; i >= 0; i -= 1) {
    for (let j = cols - 1; j >= 0; j -= 1) {
      table[i][j] =
        beforeLines[i] === afterLines[j]
          ? table[i + 1][j + 1] + 1
          : Math.max(table[i + 1][j], table[i][j + 1])
    }
  }

  let added = 0
  let removed = 0
  let i = 0
  let j = 0
  while (i < rows && j < cols) {
    if (beforeLines[i] === afterLines[j]) {
      i += 1
      j += 1
      continue
    }
    if (table[i + 1][j] >= table[i][j + 1]) {
      removed += 1
      i += 1
    } else {
      added += 1
      j += 1
    }
  }
  added += cols - j
  removed += rows - i

  if (added === 0 && removed === 0) {
    return '（仅空白差异）'
  }
  const parts: string[] = []
  if (added > 0) {
    parts.push(`+${added} 行`)
  }
  if (removed > 0) {
    parts.push(`-${removed} 行`)
  }
  return parts.join('，')
}

/**
 * 计算两组参数的字段级差异。
 *
 * @param before 原参数
 * @param after 修改后的参数
 * @returns 差异列表；无差异时返回空数组
 */
export function computeApprovalDiff(
  before: Record<string, unknown>,
  after: Record<string, unknown>,
): ApprovalDiffItem[] {
  const keys = Array.from(new Set([...Object.keys(before), ...Object.keys(after)])).sort()
  const changes: ApprovalDiffItem[] = []

  for (const key of keys) {
    const old = before[key]
    const now = after[key]
    if (Object.is(old, now)) {
      continue
    }
    const item: ApprovalDiffItem = {
      field: key,
      label: diffLabel(key),
      before: diffFormatValue(old),
      after: diffFormatValue(now),
      kind: changeKind(old, now),
    }
    if (item.kind === 'text') {
      const delta = textDelta(old, now)
      if (delta) {
        item.delta = delta
      }
    }
    changes.push(item)
  }

  return changes
}
