/**
 * 数学公式渲染 —— Markdown 管线的组成部分。
 *
 * 单独成文件的原因：公式规则（markdown-it 的 inline / block 规则）与
 * KaTeX 调用有 150 余行，混在管线主文件里会让主文件超过 300 行的上限。
 *
 * 与后端的口径对齐（§6.5 遗留待办）：
 * 后端 `dollarmath_plugin` 只输出 `.math.inline` / `.math.block` 标记，
 * 交由前端 KaTeX 完成排版。本模块就是这层「前端 KaTeX 排版」。
 *
 * 规则设计：
 * - 行内：`$...$`，内容首尾不能有空白（否则会误判普通文本，如货币符号 `$100`）；
 * - 块级：`$$...$$`，可跨行，收尾标记必须存在（否则整块按普通文本处理）。
 */

import katex from 'katex'
import type { StateBlock, StateInline } from 'markdown-it'

/** 转义 HTML 特殊字符（KaTeX 渲染失败时的回退方案）。 */
export function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

/**
 * 用 KaTeX 渲染公式。
 *
 * 渲染失败时不抛错（`throwOnError: false`），KaTeX 会把错误信息渲染成红色文字；
 * 极端情况（KaTeX 自身异常）回退为转义文本，保证整篇文档不会因一个公式而白屏。
 *
 * @param content 公式源码（TeX）
 * @param displayMode 是否为块级公式
 * @returns KaTeX 生成的 HTML
 */
export function renderMath(content: string, displayMode: boolean): string {
  try {
    return katex.renderToString(content, {
      displayMode,
      throwOnError: false,
      output: 'htmlAndMathml',
      strict: 'ignore',
    })
  } catch {
    return escapeHtml(content)
  }
}

/**
 * 行内数学公式规则：匹配 `$...$`。
 *
 * @param state markdown-it 行内解析状态
 * @param silent 仅探测不消费（markdown-it 的标准约定）
 * @returns 是否命中
 */
export function mathInline(state: StateInline, silent: boolean): boolean {
  const src = state.src
  const start = state.pos
  if (src[start] !== '$' || src[start + 1] === '$') {
    return false
  }

  let pos = start + 1
  let found = -1
  while (pos < state.posMax) {
    const ch = src[pos]
    if (ch === '\\') {
      // 转义字符，跳过下一个字符
      pos += 2
      continue
    }
    if (ch === '$') {
      found = pos
      break
    }
    pos += 1
  }

  if (found < 0 || found === start + 1) {
    return false
  }

  const content = src.slice(start + 1, found)
  // 首尾空白会让公式失效（也可能是普通货币符号），此时按普通文本处理
  if (/^\s|\s$/.test(content)) {
    return false
  }

  if (silent) {
    return true
  }

  const token = state.push('math_inline', 'math', 0)
  token.content = content
  token.markup = '$'
  token.meta = { displayMode: false }
  state.pos = found + 1
  return true
}

/**
 * 块级数学公式规则：匹配 `$$...$$`。
 *
 * @param state markdown-it 块级解析状态
 * @param startLine 起始行号
 * @param endLine 结束行号
 * @param silent 仅探测不消费（markdown-it 的标准约定）
 * @returns 是否命中
 */
export function mathBlock(
  state: StateBlock,
  startLine: number,
  endLine: number,
  silent: boolean,
): boolean {
  const start = state.bMarks[startLine] + state.tShift[startLine]
  const max = state.eMarks[startLine]
  if (state.src.slice(start, start + 2) !== '$$') {
    return false
  }
  if (silent) {
    return true
  }

  const firstRest = state.src.slice(start + 2, max)
  const inlineClose = firstRest.indexOf('$$')

  let content: string
  if (inlineClose >= 0) {
    // 收尾的 `$$` 与起始在同一行
    content = firstRest.slice(0, inlineClose)
    state.line = startLine + 1
  } else {
    // 跨行：逐行累积直到遇到收尾的 `$$`
    content = firstRest
    let nextLine = startLine + 1
    let closed = false
    while (nextLine < endLine) {
      const lineStart = state.bMarks[nextLine] + state.tShift[nextLine]
      const line = state.src.slice(lineStart, state.eMarks[nextLine])
      const closeIndex = line.indexOf('$$')
      if (closeIndex >= 0) {
        content += `\n${line.slice(0, closeIndex)}`
        state.line = nextLine + 1
        closed = true
        break
      }
      content += `\n${line}`
      nextLine += 1
    }
    if (!closed) {
      // 没有收尾标记，不是块级公式
      return false
    }
  }

  const token = state.push('math_block', 'math', 0)
  token.content = content.trim()
  token.block = true
  token.markup = '$$'
  token.meta = { displayMode: true }
  return true
}
