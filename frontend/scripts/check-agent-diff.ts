/**
 * M7 自测脚本：审批 diff 计算 / 智能体能力徽标。
 *
 * 覆盖 `src/utils/agent-diff.ts` 的全部纯逻辑：
 * - 值的人话化（缺失 vs 空值 vs 布尔 vs 容器 vs 长文本）；
 * - 字段标签（登记过的翻译、未登记的回落）；
 * - 改动性质（新增 / 删除 / 文本 / 一般变更）；
 * - 长文本的行级体量差异（含「仅空白差异」）。
 *
 * **为什么重点测「与服务端一致」**：前端的 diff 是**预览**，
 * 服务端的 diff 是**权威**（落库的那一份）。两边口径不一致时，
 * 用户会看到「预览说改了 3 项，提交后说改了 5 项」——
 * 这会让人完全不敢点批准。因此这里把服务端的判定口径逐条对齐断言。
 *
 * 用法：`npm run check:agent-diff`
 */

import {
  computeApprovalDiff,
  diffFormatValue,
  diffLabel,
  type ApprovalDiffItem,
} from '../src/utils/agent-diff'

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

/** 取出第一个差异项。 */
function first(before: Record<string, unknown>, after: Record<string, unknown>): ApprovalDiffItem {
  const items = computeApprovalDiff(before, after)
  if (items.length === 0) {
    throw new Error('预期有差异项，实际为空')
  }
  return items[0]
}

console.log('\n[值的人话化]')
{
  check('缺失显示「（无）」', diffFormatValue(null) === '（无）')
  check('undefined 显示「（无）」', diffFormatValue(undefined) === '（无）')
  check('空串显示「（空）」', diffFormatValue('') === '（空）')
  check('纯空白显示「（空）」', diffFormatValue('   ') === '（空）')
  check('true 显示「是」', diffFormatValue(true) === '是')
  check('false 显示「否」', diffFormatValue(false) === '否')
  check('数字原样显示', diffFormatValue(42) === '42')
  check('小数原样显示', diffFormatValue(3.5) === '3.5')
  check('对象只报字段数', diffFormatValue({ a: 1, b: 2 }).includes('2 个字段'))
  check('数组只报项数', diffFormatValue([1, 2]).includes('2 项'))
  check('短文本原样显示', diffFormatValue('部署手册') === '部署手册')
}

{
  const long = '字'.repeat(170)
  const formatted = diffFormatValue(long)
  check('长文本被截断', formatted.includes('…'), formatted)
  check('长文本保留总字数', formatted.includes('共 170 字'), formatted)
  check('长文本比原文短', formatted.length < long.length)
}

console.log('\n[字段标签]')
{
  check('document_name 有中文标签', diffLabel('document_name') === '文档名称')
  check('target_parent_id 有中文标签', diffLabel('target_parent_id') === '目标父节点')
  check('未登记字段回落原名', diffLabel('some_new_field') === 'some_new_field')
}

console.log('\n[改动性质]')
{
  check('无改动则无差异项', computeApprovalDiff({ a: 1 }, { a: 1 }).length === 0)

  const added = first({}, { document_name: '手册' })
  check('新增字段标记为 added', added.kind === 'added', added.kind)
  check('新增字段原值为「（无）」', added.before === '（无）', added.before)

  const removed = first({ document_name: '手册' }, {})
  check('删除字段标记为 removed', removed.kind === 'removed', removed.kind)
  check('删除字段新值为「（无）」', removed.after === '（无）', removed.after)

  const changed = first({ document_id: 1 }, { document_id: 2 })
  check('数字变更标记为 changed', changed.kind === 'changed', changed.kind)

  const text = first({ document_name: '旧名' }, { document_name: '新名' })
  check('字符串变更标记为 text', text.kind === 'text', text.kind)
  check('字符串变更带前后值', text.before === '旧名' && text.after === '新名')
}

console.log('\n[差异条目结构]')
{
  const item = first({ document_name: '旧名' }, { document_name: '新名' })
  check('条目含原始字段名', item.field === 'document_name')
  check('条目含人话标签', item.label === '文档名称')
}

{
  const items = computeApprovalDiff(
    { document_name: '旧名', markdown: '旧正文' },
    { document_name: '新名', markdown: '新正文' },
  )
  check('多字段改动全部列出', items.length === 2, `实际 ${items.length} 项`)
  check('字段按名称排序', items[0].field === 'document_name', items[0].field)
}

console.log('\n[长文本体量差异]')
{
  const before = Array.from({ length: 30 }, (_, i) => `旧行 ${i}`).join('\n')
  const after = Array.from({ length: 40 }, (_, i) => `新行 ${i}`).join('\n')
  const item = first({ markdown: before }, { markdown: after })
  check('长文本带 delta', typeof item.delta === 'string' && item.delta.length > 0, item.delta)
  check('delta 报增行数', (item.delta ?? '').includes('+'), item.delta)
  check('delta 报删行数', (item.delta ?? '').includes('-'), item.delta)
}

{
  // 仅空白差异 —— 不该被报成「改了 1 行」
  const text = Array.from({ length: 30 }, (_, i) => `行 ${i}`).join('\n')
  const item = first({ markdown: text }, { markdown: `${text}  ` })
  check('仅空白差异标记为「（仅空白差异）」', item.delta === '（仅空白差异）', item.delta)
}

{
  // Windows 换行 —— 与服务端切行规则一致，不该误报行数变化
  const before = '行1\r\n行2\r\n行3'
  const after = '行1\n行2\n行3'
  const item = first({ markdown: before }, { markdown: after })
  check('换行符差异不误报行数', item.delta === '（仅空白差异）', item.delta)
}

console.log(`\n结果：${passed} 条通过，${failed} 条失败`)
if (failed > 0) {
  process.exitCode = 1
}
