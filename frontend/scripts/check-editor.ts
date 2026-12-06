/**
 * F11 编辑器动作自测脚本。
 *
 * 覆盖：
 * - 行内包裹（加粗 / 斜体 / 行内代码）：包裹与解包；
 * - 行首前缀（引用 / 无序 / 有序 / 任务列表）：多行处理与序号递增；
 * - 插入类动作（分隔线 / 代码块 / 表格 / 链接 / 图片）；
 * - 内置动作表的完整性（key 唯一、图标名存在、动作可执行）。
 *
 * 用法：`npm run check:editor`
 */

import {
  BUILTIN_ACTIONS,
  insertCodeBlock,
  insertHorizontalRule,
  insertImage,
  insertLink,
  insertTable,
  prefixLines,
  wrapInline,
} from '../src/utils/editor-actions'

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

console.log('\n[行内包裹]')
{
  const result = wrapInline('文字', '**')
  check('粗体包裹', result.text === '**文字**', result.text)
  check('光标落在内容末尾', result.cursor === 4, String(result.cursor))
}
{
  const result = wrapInline('**文字**', '**')
  check('已包裹内容被解包', result.text === '文字', result.text)
}
{
  const result = wrapInline('', '**')
  check('空选区插入一对标记', result.text === '****', result.text)
  check('空选区光标落在中间', result.cursor === 2, String(result.cursor))
}
{
  const result = wrapInline('文字', '`')
  check('行内代码包裹', result.text === '`文字`', result.text)
}

console.log('\n[行首前缀]')
{
  const result = prefixLines('一\n二', '- ')
  check('多行加前缀', result.text === '- 一\n- 二', result.text)
}
{
  const result = prefixLines('一\n二\n三', (_line, index) => `${index + 1}. `)
  check('有序列表序号递增', result.text === '1. 一\n2. 二\n3. 三', result.text)
}
{
  const result = prefixLines('任务', '- [ ] ')
  check('任务列表前缀', result.text === '- [ ] 任务', result.text)
}
{
  const result = prefixLines('', '> ')
  check('空选区只插入前缀', result.text === '> ', result.text)
}

console.log('\n[插入类动作]')
{
  const result = insertHorizontalRule()
  check('分割线内容', result.text.includes('---'), result.text)
}
{
  const result = insertCodeBlock('bash')
  check('代码块带语言标记', result.text.startsWith('```bash'), result.text)
  check('代码块闭合', result.text.endsWith('```'), result.text)
}
{
  const result = insertTable(2, 3)
  const lines = result.text.split('\n')
  check('表格行数 = 表头 + 分隔 + 数据', lines.length === 4, String(lines.length))
  check('表头列数正确', lines[0].split('|').filter((c) => c.trim()).length === 3, lines[0])
  check('分隔行存在', lines[1].includes('---'), lines[1])
}
{
  const result = insertTable(0, 0)
  check('非法行列数被兜底为 1×1', result.text.split('\n').length === 3, result.text)
}
{
  const result = insertLink('文字', 'https://a.com')
  check('链接格式', result.text === '[文字](https://a.com)', result.text)
  check('链接光标落在 URL 内', result.cursor === 5, String(result.cursor))
}
{
  const result = insertImage('图', '/api/x.png')
  check('图片格式', result.text === '![图](/api/x.png)', result.text)
}

console.log('\n[内置动作表]')
{
  const keys = BUILTIN_ACTIONS.map((action) => action.key)
  check('key 唯一', new Set(keys).size === keys.length, keys.join(','))
  check('动作数量 >= 12', BUILTIN_ACTIONS.length >= 12, String(BUILTIN_ACTIONS.length))
  check(
    '每个动作都有图标与提示',
    BUILTIN_ACTIONS.every((action) => action.icon.length > 0 && action.tooltip.length > 0),
  )
  check(
    '每个动作都可执行且产出文本',
    BUILTIN_ACTIONS.every((action) => {
      const edit = action.compute('样本')
      return typeof edit.text === 'string' && edit.cursor >= 0
    }),
  )
  check(
    '动作分组取值合法',
    BUILTIN_ACTIONS.every((action) =>
      ['format', 'block', 'insert'].includes(action.group),
    ),
  )
}

console.log(`\n结果：${passed} 通过 / ${failed} 失败\n`)
if (failed > 0) {
  process.exit(1)
}
