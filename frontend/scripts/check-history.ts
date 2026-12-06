/**
 * F13 历史版本抽屉自测脚本。
 *
 * 覆盖 `composables/useHistory.ts` 的全部动作与契约：
 * - 列表：分页结构、快照条数、操作类型与操作人字段；
 * - 详情：含 Markdown 与渲染 HTML；
 * - 对比：行级差异、insert / delete 方向；
 * - 恢复：版本号递增、内容回到该快照；
 * - 删除：条目数减少。
 *
 * 用法：先启动后端，再执行 `npm run check:history`
 */

import { createPinia, setActivePinia } from 'pinia'

import { setupDom } from './dom-setup'

import { grantAdmin } from './admin-bootstrap'

import {
  ApiError,
  createDocument,
  deleteDocument,
  fetchDocument,
  login,
  logout,
  setApiBase,
  setCsrfToken,
  updateDocument,
  fetchCsrfToken,
  http,
} from '../src/api'
import { useHistory } from '../src/composables/useHistory'
import { useSpacesStore } from '../src/stores/spaces'

import { installCookieJar } from './cookie-jar'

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

const ACCOUNT = 'historytest'
const PASSWORD = 'historytest1234'
const RUN_ID = Math.random().toString(36).slice(2, 8)

async function main(): Promise<void> {
  console.log('F13 历史版本自测\n')

  // Element Plus 的消息组件需要 DOM，Node 环境无 DOM 故先垫一层
  setupDom()

  setApiBase(process.env.PER_DOC_API_BASE || 'http://127.0.0.1:8281/api')
  installCookieJar(http)

  const pinia = createPinia()
  setActivePinia(pinia)
  const spaces = useSpacesStore()

  // ---------- 登录 ----------
  console.log('[登录]')
  const csrf = await fetchCsrfToken()
  setCsrfToken(csrf.csrf_token)
  try {
    await login({ account: ACCOUNT, password: PASSWORD, remember: false })
  } catch (error) {
    if (!(error instanceof ApiError)) {
      throw error
    }
    // 账号不存在时先注册（allow_register 默认开启）
    const { register } = await import('../src/api')
    await register({
      account: ACCOUNT,
      password: PASSWORD,
      password_confirm: PASSWORD,
      real_name: 'F13 自测',
    })
    await login({ account: ACCOUNT, password: PASSWORD, remember: false })
  }
  check('登录成功', true)

  // 自测需要建库 / 建文档 / 改内容 / 恢复历史等写操作，
  // 普通用户只读会被 403 拒绝，因此把自测账号写进管理员白名单。
  try {
    await grantAdmin(ACCOUNT)
  } catch (error) {
    console.warn('  WARN  写入管理员白名单失败，后续写操作可能被 403 拒绝')
    console.warn(String(error))
  }

  // ---------- 准备数据 ----------
  console.log('\n[准备数据]')
  const key = `history-selftest-${RUN_ID}`
  await spaces.createSpace({
    space_name: 'F13 自测库',
    identify: key,
    group_name: '自测分组',
    is_private: 0,
  })
  check('自测库已创建', spaces.spaces.some((space) => space.identify === key))

  const doc = await createDocument(key, {
    document_name: 'F13 自测文档',
    parent_id: 0,
    markdown: '第一版\n\n原始内容',
  })
  check('文档已创建', doc.document_id > 0)

  // 改一次内容，产生第二条快照
  const updated = await updateDocument(key, doc.document_id, {
    markdown: '第二版\n\n修改后的内容',
    version: doc.version,
  })
  check('文档已更新，版本号递增', updated.version === doc.version + 1)

  // ---------- 历史状态 ----------
  console.log('\n[历史列表]')
  const history = useHistory()
  await history.load(key, doc.document_id)
  check('列表加载后无错误', history.error.value === '', history.error.value)
  check('列表非空', history.items.value.length >= 2, String(history.items.value.length))
  check('总数与后端一致', history.total.value >= 2, String(history.total.value))
  check('列表项含操作类型', history.items.value.every((item) => item.action.length > 0))
  check('列表项含版本号', history.items.value.every((item) => item.version >= 0))
  check('列表按时间倒序（最新的在前）', history.items.value[0].history_id > history.items.value[1].history_id)
  check('加载中标记已复位', history.loading.value === false)

  // ---------- 详情 ----------
  console.log('\n[历史详情]')
  // 取最早的一条快照作为恢复目标：它的内容是「第一版」，
  // 恢复后应与该快照的 markdown 逐字相同。
  const target = history.items.value[history.items.value.length - 1]
  await history.loadDetail(key, doc.document_id, target.history_id)
  check('详情已加载', history.detail.value !== null)
  check('详情含 Markdown', typeof history.detail.value?.markdown === 'string')
  check('详情含渲染 HTML', typeof history.detail.value?.content === 'string')
  check('详情加载中标记已复位', history.detailLoading.value === false)
  const targetMarkdown = history.detail.value?.markdown ?? ''

  // ---------- 对比 ----------
  console.log('\n[版本对比]')
  await history.loadDiff(key, doc.document_id, target.history_id)
  const diff = history.diff.value
  check('差异已加载', diff !== null)
  check('差异行非空', (diff?.lines.length ?? 0) > 0, String(diff?.lines.length))
  check('差异含 insert 行', (diff?.lines ?? []).some((line) => line.kind === 'insert'))
  check('差异含 delete 行', (diff?.lines ?? []).some((line) => line.kind === 'delete'))
  check('added 计数与 insert 行数一致', diff?.added === diff?.lines.filter((l) => l.kind === 'insert').length)
  check('removed 计数与 delete 行数一致', diff?.removed === diff?.lines.filter((l) => l.kind === 'delete').length)
  check('对比加载中标记已复位', history.diffLoading.value === false)

  history.closeDiff()
  check('closeDiff 清空差异', history.diff.value === null)

  // ---------- 恢复 ----------
  console.log('\n[恢复版本]')
  const restored = await history.restore(key, doc.document_id, target.history_id)
  check('恢复成功并返回文档', restored !== null)
  check('恢复后版本号递增', (restored?.version ?? 0) > updated.version, String(restored?.version))
  const afterRestore = await fetchDocument(key, doc.document_id)
  check('恢复后内容回到该快照', afterRestore.markdown === targetMarkdown, afterRestore.markdown ?? '')
  check('恢复后版本号与服务端一致', afterRestore.version === restored?.version)

  // ---------- 删除 ----------
  console.log('\n[删除版本]')
  // 恢复动作本身会新增一条快照，故先重新加载列表再取基准总数
  await history.load(key, doc.document_id)
  const beforeRemove = history.total.value
  const toRemove = history.items.value[0]
  const removed = await history.remove(key, doc.document_id, toRemove.history_id)
  check('删除成功', removed === true)
  await history.load(key, doc.document_id)
  check('删除后总数减少', history.total.value === beforeRemove - 1, `${beforeRemove} → ${history.total.value}`)
  check('删除中标记已复位', history.deleting.value === null)

  // ---------- 游客只读 ----------
  console.log('\n[游客只读]')
  await logout()
  // 默认配置要求登录（PER_DOC_REQUIRE_LOGIN=true），游客读取内容应被拒绝
  await fetchDocument(key, doc.document_id).then(
    () => check('游客读取文档被拒绝', false, '竟然成功了'),
    (error: unknown) =>
      check(
        '游客读取文档被拒绝',
        error instanceof ApiError && (error.status === 401 || error.status === 403),
        error instanceof ApiError ? `status=${error.status}` : '非 ApiError',
      ),
  )
  try {
    await deleteHistoryAsGuest(key, doc.document_id, 1)
    check('游客删除历史版本被拒绝', false, '竟然成功了')
  } catch (error) {
    check(
      '游客删除历史版本被拒绝',
      error instanceof ApiError && (error.status === 401 || error.status === 403),
      error instanceof ApiError ? `status=${error.status}` : '非 ApiError',
    )
  }

  // ---------- 清理 ----------
  console.log('\n[清理]')
  // 清理是写操作，需重新登录（游客态下后台写操作会被拒绝）
  await login({ account: ACCOUNT, password: PASSWORD, remember: false })
  await deleteDocument(key, doc.document_id).catch(() => undefined)
  await spaces.deleteSpace(key).catch(() => undefined)
  check('自测库已清理', !spaces.spaces.some((space) => space.identify === key))

  console.log(`\n结果：${passed} 条通过，${failed} 条失败`)
  if (failed > 0) {
    process.exitCode = 1
  }
}

/** 游客尝试删除历史版本（用于验证权限边界）。 */
async function deleteHistoryAsGuest(
  key: string,
  documentId: number,
  historyId: number,
): Promise<void> {
  const { del } = await import('../src/api/http')
  await del(`/spaces/${encodeURIComponent(key)}/documents/${documentId}/history/${historyId}`)
}

main().catch((error: unknown) => {
  console.error('\n自测脚本异常终止：', error)
  process.exitCode = 1
})
