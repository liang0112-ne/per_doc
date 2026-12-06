/**
 * F9 Markdown 渲染管线自测脚本。
 *
 * 覆盖：
 * - 结构化解析（标题 / 列表 / 表格 / 引用 / 任务列表 / 代码块）
 * - XSS 净化（脚本注入、事件属性注入、危险协议）
 * - 数学公式（行内 `$...$` / 块级 `$$...$$`）
 * - 锚点生成与目录提取（重复标题去重、中文标题）
 * - 外部链接属性
 * - 渲染器插件插槽
 *
 * 用法：`npm run check:markdown`
 */

import { registerRenderer, unregisterRenderer } from '../src/plugins/registry'
import { setupDom } from './dom-setup'

// DOMPurify 需要真实 DOM：先装垫片，再动态导入渲染管线
// （静态 import 会在垫片安装前被求值，导致净化器拿到 undefined window）
setupDom()
const { extractToc, renderMarkdown, sanitizeHtml, slugify } = await import('../src/utils/markdown')

let failed = 0
let passed = 0

function check(name: string, condition: boolean, detail?: string): void {
  if (condition) {
    passed += 1
    console.log(`  PASS  ${name}`)
  } else {
    failed += 1
    console.log(`  FAIL  ${name}${detail ? ` —— ${detail}` : ''}`)
  }
}

console.log('\n[slugify]')
check('英文标题转小写短横线', slugify('Hello World') === 'hello-world', slugify('Hello World'))
check('中文标题保留', slugify('用户登录') === '用户登录', slugify('用户登录'))
check('空格折叠为单个短横线', slugify('a   b') === 'a-b', slugify('a   b'))
check('标点被剔除', slugify('Hello, World!') === 'hello-world', slugify('Hello, World!'))
check('首尾短横线被去除', slugify('-a-') === 'a', slugify('-a-'))
check('空串返回空串', slugify('   ') === '')

console.log('\n[基础结构]')
{
  const { html } = renderMarkdown('# 标题')
  check('h1 渲染', html.includes('<h1'), html)
  check('h1 带锚点 id', /<h1[^>]*id="[^"]+"/.test(html), html)
}

{
  const { html } = renderMarkdown('段落一\n\n段落二')
  check('段落渲染为 p', (html.match(/<p>/g) ?? []).length === 2, html)
}

{
  const { html } = renderMarkdown('- 一\n- 二')
  check('无序列表渲染', html.includes('<ul>') && html.includes('<li>'), html)
}

{
  const { html } = renderMarkdown('1. 一\n2. 二')
  check('有序列表渲染', html.includes('<ol>'), html)
}

{
  const { html } = renderMarkdown('> 引用')
  check('引用渲染', html.includes('<blockquote>'), html)
}

{
  const { html } = renderMarkdown('| a | b |\n|---|---|\n| 1 | 2 |')
  check('表格渲染', html.includes('<table>') && html.includes('<th>a</th>'), html)
}

{
  const { html } = renderMarkdown('---')
  check('分割线渲染', html.includes('<hr'), html)
}

{
  const { html } = renderMarkdown('- [ ] 未完成\n- [x] 已完成')
  check('任务列表渲染', html.includes('task-list-item'), html)
  check('已勾选项带 checked', html.includes('checked'), html)
}

console.log('\n[行内元素]')
{
  const { html } = renderMarkdown('使用 `code` 标注')
  check('行内代码渲染', html.includes('<code>code</code>'), html)
}

{
  const { html } = renderMarkdown('**加粗** 与 *斜体*')
  check('加粗渲染', html.includes('<strong>加粗</strong>'), html)
  check('斜体渲染', html.includes('<em>斜体</em>'), html)
}

{
  const { html } = renderMarkdown('[链接](https://example.com)')
  check('链接渲染', html.includes('href="https://example.com"'), html)
  check('外链新窗口打开', html.includes('target="_blank"'), html)
  check('外链断开 opener', html.includes('rel="noopener noreferrer"'), html)
}

{
  const { html } = renderMarkdown('[站内](/s/api-docs)')
  check('站内链接不加 target', !html.includes('target="_blank"'), html)
}

console.log('\n[代码高亮]')
{
  const { html } = renderMarkdown('```python\ndef f():\n    return 1\n```')
  check('代码块带 per-doc-code 类', html.includes('per-doc-code'), html)
  check('代码块带 language 类', html.includes('language-python'), html)
  check('高亮产生 span 标记', html.includes('<span'), html)
}

{
  const { html } = renderMarkdown('```unknownlang\nfoo\n```')
  check('未知语言不报错', html.includes('per-doc-code'), html)
  check('未知语言内容被转义', html.includes('foo'), html)
}

console.log('\n[数学公式]')
{
  const { html } = renderMarkdown('公式 $E=mc^2$ 结束')
  check('行内公式渲染为 katex', html.includes('katex'), html)
  check('行内公式不含原始 $', !html.includes('$E=mc^2$'), html)
}

{
  const { html } = renderMarkdown('$$\n\\int_0^1 x dx\n$$')
  check('块级公式渲染为 katex-display', html.includes('katex-display'), html)
}

{
  // 货币符号不应被误判为公式
  const { html } = renderMarkdown('价格 $100 和 $200')
  check('货币符号不被当作公式', !html.includes('katex'), html)
}

{
  // 空公式不应被当作公式
  const { html } = renderMarkdown('空格 $ $ 结束')
  check('空公式不被当作公式', !html.includes('katex'), html)
}

console.log('\n[XSS 防护]')
{
  // markdown-it 的 html:false 会把原始 HTML 转义为文本，
  // 因此这里不存在可执行标签，只需确认标签未被还原为真实元素。
  const { html } = renderMarkdown('<script>alert(1)</script>')
  check('script 标签未成为真实元素', !html.includes('<script'), html)
  check('script 内容被转义', html.includes('&lt;script&gt;'), html)
}

{
  const { html } = renderMarkdown('<img src=x onerror="alert(1)">')
  check('img 未成为真实元素', !html.includes('<img'), html)
  check('onerror 载荷被转义为文本', html.includes('&lt;img'), html)
}

{
  // markdown-it 的 validateLink 会拒绝 javascript: 协议，链接被降级为纯文本
  const { html } = renderMarkdown('[点我](javascript:alert(1))')
  check('javascript 协议未进入 href', !html.includes('href="javascript:'), html)
  check('javascript 链接降级为纯文本', !html.includes('<a '), html)
}

{
  const { html } = renderMarkdown('<iframe src="https://evil.com"></iframe>')
  check('iframe 未成为真实元素', !html.includes('<iframe'), html)
}

{
  const { html } = renderMarkdown('<div onclick="alert(1)">文本</div>')
  check('div 未成为真实元素', !html.includes('<div'), html)
  check('onclick 载荷被转义', html.includes('&lt;div'), html)
}

{
  // markdown-it 的 html:false 会转义原始 HTML
  const { html } = renderMarkdown('<b>粗体</b>')
  check('原始 HTML 被转义而非执行', html.includes('&lt;b&gt;'), html)
}

{
  // 净化器是第二道防线：即使 HTML 未被转义，script 也必须被剥离。
  // 直接对净化器做验证，绕开 markdown-it 的转义（否则测不到它）。
  const cleaned = sanitizeHtml('<p>正常</p><script>alert(1)</script>')
  check('净化器剥离 script 标签', !cleaned.includes('<script'), cleaned)
  check('净化器保留正常内容', cleaned.includes('正常'), cleaned)
}

{
  // 任务列表的复选框带 checked 属性，净化后必须保留
  const cleaned = sanitizeHtml('<input type="checkbox" checked="checked">')
  check('净化器保留 checked', cleaned.includes('checked'), cleaned)
}

{
  const cleaned = sanitizeHtml('<img src=x onerror="alert(1)">')
  check('净化器剥离 onerror 属性', !cleaned.includes('onerror'), cleaned)
}

{
  const cleaned = sanitizeHtml('<a href="javascript:alert(1)">点</a>')
  check('净化器剥离 javascript 协议', !cleaned.includes('javascript:'), cleaned)
}

{
  const cleaned = sanitizeHtml('<iframe src="https://evil.com"></iframe>')
  check('净化器剥离 iframe', !cleaned.includes('<iframe'), cleaned)
}

{
  const cleaned = sanitizeHtml('<button onclick="x()">按钮</button>')
  check('净化器剥离 button 与 onclick', !cleaned.includes('<button') && !cleaned.includes('onclick'), cleaned)
}

{
  // KaTeX 的 MathML 结构必须被保留，否则公式会退化成纯文本
  const cleaned = sanitizeHtml(
    '<span class="katex"><math xmlns="http://www.w3.org/1998/Math/MathML"><mrow><mi>x</mi></mrow></math></span>',
  )
  check('净化器保留 KaTeX MathML', cleaned.includes('<math') && cleaned.includes('<mi>'), cleaned)
}

{
  const { html } = renderMarkdown('<script>alert(1)</script>\n\n正常段落')
  check('正常段落不受影响', html.includes('正常段落'), html)
}

console.log('\n[目录提取]')
{
  const toc = extractToc('# 一级\n\n## 二级\n\n### 三级\n\n## 另一个二级')
  check('目录项数正确', toc.length === 4, JSON.stringify(toc))
  check('层级正确', toc[0]?.level === 1 && toc[1]?.level === 2 && toc[2]?.level === 3, JSON.stringify(toc))
  check('标题文本正确', toc[1]?.text === '二级', JSON.stringify(toc))
}

{
  const toc = extractToc('# 重复\n\n# 重复')
  check('重复标题 id 去重', toc[0]?.id !== toc[1]?.id, JSON.stringify(toc))
  check('去重后缀为 -2', toc[1]?.id === '重复-2', JSON.stringify(toc))
}

{
  const toc = extractToc('# 中文标题')
  check('中文标题 id 保留中文', toc[0]?.id === '中文标题', JSON.stringify(toc))
}

{
  const toc = extractToc('没有标题的正文')
  check('无标题时目录为空', toc.length === 0, JSON.stringify(toc))
}

console.log('\n[目录与正文 id 一致]')
{
  const source = '# 一级标题\n\n## 二级标题'
  const { html, toc } = renderMarkdown(source)
  for (const item of toc) {
    check(
      `目录项 ${item.id} 在正文中存在对应 id`,
      html.includes(`id="${String(item.id)}"`),
      html,
    )
  }
}

console.log('\n[空输入]')
{
  const { html, toc } = renderMarkdown('')
  check('空串渲染为空', html.trim() === '', html)
  check('空串目录为空', toc.length === 0)
}

{
  const { html } = renderMarkdown('   \n  \n')
  check('纯空白渲染为空', html.trim() === '', html)
}

console.log('\n[渲染器插件插槽]')
{
  registerRenderer({
    meta: { name: 'test-upper', version: '1.0.0', description: '测试插件' },
    transform: (html) => html.replace('注入点', '<span class="from-plugin">已注入</span>'),
  })
  const { html } = renderMarkdown('注入点')
  check('插件 transform 生效', html.includes('from-plugin'), html)
  unregisterRenderer('test-upper')
}

{
  // 插件注册后应立即生效，注销后不应再生效
  const { html } = renderMarkdown('注入点')
  check('插件注销后不再生效', !html.includes('from-plugin'), html)
}

console.log('\n[插件上下文]')
{
  registerRenderer({
    meta: { name: 'test-ctx', version: '1.0.0', description: '测试上下文' },
    transform: (html, ctx) =>
      ctx.documentId === 42 ? html.replace('CTX', '<span data-id="42"></span>') : html,
  })
  const { html } = renderMarkdown('CTX', { source: 'CTX', documentId: 42 })
  check('插件收到 documentId 上下文', html.includes('data-id="42"'), html)
  unregisterRenderer('test-ctx')
}

console.log(`\n最终结果：${passed} 条通过，${failed} 条失败`)
if (failed > 0) {
  process.exitCode = 1
}
