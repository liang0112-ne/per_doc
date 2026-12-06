/**
 * 文本增量更新 —— 把 CodeMirror 的变更集作用到字符串上。
 *
 * 背景（编辑性能）：
 * CodeMirror 的 `doc.toString()` 每次调用都是一次 O(n) 的全量拷贝。
 * 长文档（数万字）里每次按键都取一次全文，会把主线程占满，
 * 用户表现为「打字卡顿、按键延迟」。
 *
 * 解决：用 `update.changes`（ChangeSet）里的变更片段增量拼接，
 * 每键的成本从 O(文档长度) 降到 O(本次改动的长度)。
 *
 * 抽成独立纯函数的原因：这段逻辑有边界情况（多处变更、替换区间、
 * 空插入），需要能脱离浏览器被断言（见 `scripts/check-text-patch.ts`）。
 */

/** 变更集中的插入内容（与 CodeMirror 的 `Text` 接口一致）。 */
export interface InsertedText {
  /** 取插入的字符串。 */
  toString(): string
}

/** 变更集合（与 CodeMirror 的 `ChangeSet` 接口一致）。 */
export interface TextChangeSet {
  /**
   * 遍历变更。
   *
   * @param callback 回调，参数为「原文区间起点、原文区间终点、新文区间起点、新文区间终点、插入内容」
   */
  iterChanges: (
    callback: (
      fromA: number,
      toA: number,
      fromB: number,
      toB: number,
      inserted: InsertedText,
    ) => void,
  ) => void
}

/**
 * 把变更集作用到原文本上，返回新文本。
 *
 * 变更的 `fromA` / `toA` 是**原文坐标**，因此可以按位置升序依次拼接。
 * 遇到重叠或倒序的异常变更时退化为「直接返回原文」——
 * 宁可少一次优化，也不能算错内容。
 *
 * @param source 原文本
 * @param changes 变更集
 * @returns 应用变更后的文本
 */
export function applyChanges(source: string, changes: TextChangeSet): string {
  const segments: string[] = []
  /** 原文本中尚未消费部分的起点。 */
  let cursor = 0
  /** 是否有异常变更（重叠 / 倒序）。 */
  let invalid = false

  changes.iterChanges((fromA, toA, _fromB, _toB, inserted) => {
    if (invalid) {
      return
    }
    if (fromA < cursor || toA < fromA || toA > source.length) {
      // 变更区间与已消费部分重叠或越界 —— 无法安全地增量拼接
      invalid = true
      return
    }
    segments.push(source.slice(cursor, fromA))
    segments.push(inserted.toString())
    cursor = toA
  })

  if (invalid) {
    return source
  }

  segments.push(source.slice(cursor))
  return segments.join('')
}
