/**
 * 草稿同步判定自测脚本。
 *
 * 覆盖保存响应写回草稿的各种时序：
 * - 期间无新输入 → 接受服务端内容并清脏；
 * - 期间有新输入 → 保留本地草稿，脏标记保持为 true；
 * - 服务端未回传正文 → 保留本地草稿；
 * - 连续多次保存（版本号推进）后仍不丢字。
 *
 * 用法：`npm run check:draft-sync`
 */

import { resolveDraftSync } from '../src/utils/draft-sync'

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

console.log('\n[保存期间无新输入]')
{
  const result = resolveDraftSync({
    sentRevision: 3,
    currentRevision: 3,
    serverMarkdown: '# 标题',
    localDraft: '# 标题',
  })
  check('接受服务端内容', result.draft === '# 标题', result.draft)
  check('清除脏标记', result.isDirty === false)
}

console.log('\n[保存期间有新输入 —— 核心场景]')
{
  // 用户输入 "abc" 触发保存，请求在途时又输入了 "d"
  const result = resolveDraftSync({
    sentRevision: 3,
    currentRevision: 4,
    serverMarkdown: 'abc',
    localDraft: 'abcd',
  })
  check('保留本地草稿（不丢用户新输入的字符）', result.draft === 'abcd', result.draft)
  check('脏标记保持为 true（新内容仍需保存）', result.isDirty === true)
}

console.log('\n[服务端未回传正文]')
{
  const result = resolveDraftSync({
    sentRevision: 1,
    currentRevision: 1,
    serverMarkdown: null,
    localDraft: '本地内容',
  })
  check('保留本地草稿', result.draft === '本地内容', result.draft)
  check('清除脏标记', result.isDirty === false)
}

console.log('\n[保存期间有新输入且服务端未回传]')
{
  const result = resolveDraftSync({
    sentRevision: 1,
    currentRevision: 5,
    serverMarkdown: null,
    localDraft: '本地内容',
  })
  check('保留本地草稿', result.draft === '本地内容', result.draft)
  check('脏标记保持为 true', result.isDirty === true)
}

console.log('\n[连续多次保存的时序模拟]')
{
  // 模拟：rev=1 保存发出 → rev=2 新输入 → 响应1 回来（丢弃）
  //      → rev=3 再保存发出 → 响应2 回来
  let draft = 'a'
  let revision = 1
  const sent1 = revision
  draft = 'ab'
  revision = 2
  const r1 = resolveDraftSync({
    sentRevision: sent1,
    currentRevision: revision,
    serverMarkdown: 'a',
    localDraft: draft,
  })
  draft = r1.draft
  check('第一次响应未覆盖草稿', draft === 'ab', draft)

  const sent2 = revision
  draft = 'abc'
  revision = 3
  const r2 = resolveDraftSync({
    sentRevision: sent2,
    currentRevision: revision,
    serverMarkdown: 'ab',
    localDraft: draft,
  })
  draft = r2.draft
  check('第二次响应仍未覆盖草稿', draft === 'abc', draft)
  check('草稿始终保持最新', draft === 'abc')
}

console.log(`\n结果：${passed} 通过 / ${failed} 失败\n`)
if (failed > 0) {
  process.exit(1)
}
