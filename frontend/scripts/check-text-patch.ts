/**
 * 文本增量更新自测脚本。
 *
 * 验证 `applyChanges` 的增量拼接结果与 CodeMirror 的全量文本一致：
 * - 单处插入 / 删除 / 替换；
 * - 多处变更（一次按键触发多处修改）；
 * - 空插入（纯删除）与空区间（纯插入）；
 * - 异常变更（重叠 / 越界）时安全退化。
 *
 * 用法：`npm run check:text-patch`
 */

import { applyChanges, type InsertedText, type TextChangeSet } from '../src/utils/text-patch'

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

/** 把插入内容包装成与 CodeMirror `Text` 一致的形状。 */
function inserted(text: string): InsertedText {
  return { toString: () => text }
}

/** 构造一个变更集。 */
function changeSet(
  items: { from: number; to: number; insert: string }[],
): TextChangeSet {
  return {
    iterChanges: (callback) => {
      for (const item of items) {
        callback(item.from, item.to, item.from, item.from + item.insert.length, inserted(item.insert))
      }
    },
  }
}

console.log('\n[单处插入]')
{
  const result = applyChanges('abc', changeSet([{ from: 1, to: 1, insert: 'X' }]))
  check('中间插入', result === 'aXbc', result)
}
{
  const result = applyChanges('abc', changeSet([{ from: 3, to: 3, insert: 'X' }]))
  check('末尾插入', result === 'abcX', result)
}
{
  const result = applyChanges('abc', changeSet([{ from: 0, to: 0, insert: 'X' }]))
  check('开头插入', result === 'Xabc', result)
}

console.log('\n[删除与替换]')
{
  const result = applyChanges('abcde', changeSet([{ from: 1, to: 3, insert: '' }]))
  check('删除中间两字符', result === 'ade', result)
}
{
  const result = applyChanges('abcde', changeSet([{ from: 1, to: 3, insert: 'XY' }]))
  check('替换两字符', result === 'aXYde', result)
}
{
  const result = applyChanges('abc', changeSet([{ from: 0, to: 3, insert: '' }]))
  check('清空全文', result === '', result)
}

console.log('\n[多处变更]')
{
  const result = applyChanges(
    'abcdef',
    changeSet([
      { from: 0, to: 0, insert: '1' },
      { from: 3, to: 3, insert: '2' },
    ]),
  )
  check('两处插入按位置生效', result === '1abc2def', result)
}
{
  const result = applyChanges(
    'abcdef',
    changeSet([
      { from: 0, to: 1, insert: 'X' },
      { from: 4, to: 5, insert: 'Y' },
    ]),
  )
  check('两处替换按位置生效', result === 'XbcdYf', result)
}

console.log('\n[边界输入]')
{
  const result = applyChanges('', changeSet([{ from: 0, to: 0, insert: 'abc' }]))
  check('空文档插入', result === 'abc', result)
}
{
  const result = applyChanges('abc', changeSet([]))
  check('无变更返回原文', result === 'abc', result)
}
{
  const result = applyChanges('abc', changeSet([{ from: 1, to: 1, insert: '' }]))
  check('空插入不改变内容', result === 'abc', result)
}

console.log('\n[异常变更安全退化]')
{
  const result = applyChanges('abc', changeSet([{ from: 2, to: 2, insert: 'X' }]))
  check('正常变更不受影响', result === 'abXc', result)
}
{
  // 越界变更：to 超出原文长度
  const result = applyChanges('abc', changeSet([{ from: 1, to: 99, insert: 'X' }]))
  check('越界变更退化为原文', result === 'abc', result)
}
{
  // 倒序变更：from > to
  const result = applyChanges('abc', changeSet([{ from: 2, to: 1, insert: 'X' }]))
  check('倒序变更退化为原文', result === 'abc', result)
}

console.log(`\n结果：${passed} 通过 / ${failed} 失败\n`)
if (failed > 0) {
  process.exit(1)
}
