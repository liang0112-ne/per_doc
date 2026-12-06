/**
 * Markdown 渲染管线 —— 前端唯一的渲染入口（前端规则 §8）。
 *
 * 阅读页与编辑页预览共用本模块，保证「所见即所得」。
 *
 * 职责划分：
 * - `markdown-it` 负责结构化解析（标题、列表、表格、引用、代码块）；
 * - `highlight.js` 负责代码语法高亮；
 * - `KaTeX` 负责数学公式（行内 `$...$` / 块级 `$$...$$`）；
 * - `DOMPurify` 负责 XSS 净化（`markdown-it` 已关 `html`，这里是第二道防线）；
 * - `plugins/registry.ts` 的渲染器插槽在管线末尾追加自定义处理。
 *
 * 安全口径：
 * - `markdown-it` 的 `html: false` 会转义 Markdown 中的原始 HTML；
 * - DOMPurify 额外剥离 `script` / `iframe` 等危险标签；
 * - 附件链接走相对 URL，指向带鉴权的下载接口（§6.5.5）。
 */

import DOMPurify from 'dompurify'
import hljs from 'highlight.js/lib/common'
import MarkdownIt, {
  type Env,
  type MarkdownIt as MarkdownItInstance,
} from 'markdown-it'
import taskLists from 'markdown-it-task-lists'

import { allRenderers } from '@/plugins/registry'
import type { RenderContext } from '@/plugins/base'
import { escapeHtml, mathBlock, mathInline, renderMath } from './markdown-math'

/** 目录项（与后端 `TocItem` 形状一致，便于统一消费）。 */
export interface TocEntry {
  /** 标题层级，1 表示 h1 */
  level: number
  /** 标题纯文本 */
  text: string
  /** 锚点 id，与正文标题的 id 一致 */
  id: string
}

/** 渲染结果。 */
export interface RenderOutput {
  /** 净化并增强后的 HTML */
  html: string
  /** 标题目录 */
  toc: TocEntry[]
}

/** DOMPurify 白名单补充项。 */
const PURIFY_CONFIG = {
  // KaTeX 的 MathML 结构需要保留，否则公式会退化成纯文本
  ADD_TAGS: [
    'math',
    'semantics',
    'mrow',
    'mi',
    'mo',
    'mn',
    'mspace',
    'mtext',
    'msup',
    'msub',
    'mfrac',
    'msqrt',
    'mroot',
    'mstyle',
    'merror',
    'mpadded',
    'mphantom',
    'menclose',
    'munder',
    'mover',
    'munderover',
    'mtable',
    'mtr',
    'mtd',
    'annotation',
    'annotation-xml',
  ],
  // KaTeX 用 style 定位公式基线；target 用于外链新窗口打开
  ADD_ATTR: ['target', 'style', 'class', 'aria-hidden', 'encoding', 'xmlns'],
  // 注意：不能禁用 input —— 任务列表的复选框是 input 元素，
  // 禁掉它会让 `- [x]` 的勾选状态消失。
  // 真正需要防的是「表单提交」与「脚本执行」，故禁用 form / script 等。
  //
  // button 也不能解禁 —— 防止用户正文里伪造按钮伪装成站点控件
  // （如「立即下载」这类钓鱼按钮）。代码块的「复制」按钮因此
  // 用 `span[role=button]` 实现，见 `utils/markdown.ts` 的 fence 规则。
  FORBID_TAGS: ['script', 'style', 'iframe', 'object', 'embed', 'form', 'textarea', 'select', 'button'],
  FORBID_ATTR: [
    'onerror',
    'onload',
    'onclick',
    'onmouseover',
    'onfocus',
    'onblur',
    'formaction',
    'action',
  ],
}

/**
 * 生成标题锚点 id。
 *
 * 规则与后端 `anchors_plugin` 的默认 slug 保持一致（保留中文，小写，空格转短横线），
 * 这样「后端导出的 PDF 目录」与「前端阅读页目录」的锚点形态一致。
 *
 * @param text 标题文本
 * @returns 锚点 id；文本为空时返回空串
 */
export function slugify(text: string): string {
  return text
    .trim()
    .toLowerCase()
    .replace(/\s+/g, '-')
    .replace(/[^\p{Letter}\p{Number}-]/gu, '')
    .replace(/-{2,}/g, '-')
    .replace(/^-+|-+$/g, '')
}

/** 渲染时挂在 env 上的目录收集器。 */
interface RenderEnv {
  toc: TocEntry[]
  /** 已用过的锚点 id，用于去重 */
  usedIds: Set<string>
  /** 允许任意键，满足 markdown-it 的 Env 索引签名要求 */
  [key: string]: unknown
  [key: symbol]: unknown
}

/** 创建并配置 markdown-it 实例（单例，配置较重）。 */
function createMarkdownIt(): MarkdownItInstance {
  const md = new MarkdownIt({
    html: false,
    linkify: false,
    typographer: false,
    breaks: false,
  })

  // 任务列表：`- [ ]` / `- [x]`
  md.use(taskLists, { enabled: true, label: true, labelAfter: false })

  // 代码块：交给 highlight.js 高亮
  md.renderer.rules.fence = (tokens, index): string => {
    const token = tokens[index]
    const info = token.info.trim()
    const language = info.split(/\s+/)[0] ?? ''
    let highlighted: string
    if (language && hljs.getLanguage(language)) {
      highlighted = hljs.highlight(token.content, { language, ignoreIllegals: true }).value
    } else {
      highlighted = escapeHtml(token.content)
    }
    const cls = language ? ` class="language-${escapeHtml(language)}"` : ''
    // 复制按钮（前端规则 §8：代码块需支持一键复制）。
    // 按钮放在 `<pre>` 之外、包裹层之内，由 `MarkdownViewer.vue`
    // 通过事件委托统一处理，避免每个代码块都绑定一次监听。
    //
    // 这里用 `span[role=button]` 而不是 `<button>`：
    // DOMPurify 的净化配置把 `button` 列在 FORBID_TAGS 里
    // （防止用户伪造按钮伪装成站点控件），若此处真用 `<button>`，
    // 渲染管线末尾的净化步骤会把它整个删掉。
    // 用 span + role + tabindex 既能过净化，又保留可访问性。
    const label = language ? `复制 ${escapeHtml(language)} 代码` : '复制代码'
    return [
      `<div class="per-doc-code-wrap">`,
      `<span class="per-doc-code-copy" role="button" tabindex="0" data-copy-code aria-label="${label}" title="${label}">`,
      `<span class="per-doc-code-copy-text">复制</span>`,
      `</span>`,
      `<pre class="per-doc-code"><code${cls}>${highlighted}</code></pre>`,
      `</div>\n`,
    ].join('')
  }

  // 行内代码：沿用默认高亮，但去掉多余标记
  md.renderer.rules.code_inline = (tokens, index): string =>
    `<code>${escapeHtml(tokens[index].content)}</code>`

  // 数学公式
  md.inline.ruler.after('escape', 'math_inline', mathInline)
  md.block.ruler.after('blockquote', 'math_block', mathBlock, {
    alt: ['paragraph', 'reference', 'blockquote', 'list'],
  })
  md.renderer.rules.math_inline = (tokens, index): string =>
    renderMath(tokens[index].content, false)
  md.renderer.rules.math_block = (tokens, index): string =>
    `${renderMath(tokens[index].content, true)}\n`

  // 标题：生成锚点 id 并收集目录
  md.renderer.rules.heading_open = (tokens, index, options, env, self): string => {
    const inline = tokens[index + 1]
    const text = (inline?.content ?? '').trim()
    const renderEnv = env as Env | undefined as RenderEnv | undefined
    if (text && renderEnv && renderEnv.usedIds instanceof Set) {
      const base = slugify(text) || 'section'
      let id = base
      let seq = 1
      while (renderEnv.usedIds.has(id)) {
        seq += 1
        id = `${base}-${seq}`
      }
      renderEnv.usedIds.add(id)
      renderEnv.toc.push({
        level: Number.parseInt(tokens[index].tag.slice(1), 10),
        text,
        id,
      })
      tokens[index].attrSet('id', id)
    }
    return self.renderToken(tokens, index, options)
  }

  // 外部链接：新窗口打开并断开 opener
  const defaultLinkOpen =
    md.renderer.rules.link_open ??
    ((tokens, index, options, _env, self) => self.renderToken(tokens, index, options))
  md.renderer.rules.link_open = (tokens, index, options, env, self): string => {
    const raw = tokens[index].attrGet('href')
    const href = raw === null ? '' : String(raw)
    if (/^https?:\/\//i.test(href)) {
      tokens[index].attrSet('target', '_blank')
      tokens[index].attrSet('rel', 'noopener noreferrer')
    }
    return defaultLinkOpen(tokens, index, options, env, self)
  }

  return md
}

/** markdown-it 单例。 */
const md = createMarkdownIt()

/**
 * 净化 HTML（XSS 防护的第二道防线）。
 *
 * 第一道防线是 markdown-it 的 `html: false`（原始 HTML 被转义为文本）；
 * 这一道用于兜住「渲染器插件插入了带危险属性的 HTML」的情况。
 *
 * 单独导出是为了能直接对它做单元测试 —— 若只在渲染流程里测，
 * 第一道防线就会掩盖第二道防线失效的问题。
 *
 * @param html 待净化的 HTML
 * @returns 净化后的 HTML
 */
export function sanitizeHtml(html: string): string {
  return DOMPurify.sanitize(html, PURIFY_CONFIG)
}

/**
 * 渲染 Markdown。
 *
 * @param source Markdown 源码
 * @param context 渲染上下文，供渲染器插件判断来源
 * @returns 净化后的 HTML 与标题目录
 */
export function renderMarkdown(source: string, context?: RenderContext): RenderOutput {
  const env: RenderEnv = { toc: [], usedIds: new Set<string>() }
  let html = md.render(source ?? '', env)

  // 渲染器插件插槽：在内置渲染之后追加自定义处理
  const ctx: RenderContext = context ?? { source: source ?? '' }
  for (const plugin of allRenderers()) {
    html = plugin.transform(html, ctx)
  }

  // XSS 净化（第二道防线；markdown-it 的 html:false 是第一道）
  html = sanitizeHtml(html)

  return { html, toc: env.toc }
}

/**
 * 从 Markdown 源码提取标题目录（不产出正文 HTML）。
 *
 * 用于「只想要目录」的场景（如编辑页侧边目录实时跟随）。
 *
 * @param source Markdown 源码
 * @returns 目录项列表
 */
export function extractToc(source: string): TocEntry[] {
  return renderMarkdown(source).toc
}
