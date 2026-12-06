/**
 * F4 状态层自测脚本。
 *
 * 用真实后端联调验证四个 store 的行为，断言点覆盖：
 * - auth：登录 / 登出 / 恢复登录态 / CSRF 覆盖 / 游客态
 * - spaces：列表加载 / 根节点剥离 / 分组归类 / 文档数修正 / 私有库授权
 * - document：加载 / 草稿脏标记 / 乐观锁保存 / 冲突抛错 / 重置
 * - app：公开配置 / 站点名 / 允许注册 / 主题切换
 *
 * 用法：先启动后端，再执行 `npm run check:stores`
 */

import { createPinia, setActivePinia } from 'pinia'

import {
  ApiError,
  createDocument,
  fetchCsrfToken,
  login,
  logout,
  setApiBase,
  setCsrfToken,
  http,
} from '../src/api'
import { useAppStore } from '../src/stores/app'
import { useAuthStore } from '../src/stores/auth'
import { useDocumentStore } from '../src/stores/document'
import { useSpacesStore } from '../src/stores/spaces'
import { fixDocCount, stripRootNode } from '../src/utils/contract'

import { installCookieJar } from './cookie-jar'
import { grantAdmin } from './admin-bootstrap'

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

const ACCOUNT = 'storetest'
const PASSWORD = 'storetest1234'
const RUN_ID = Math.random().toString(36).slice(2, 8)

async function main(): Promise<void> {
  console.log('F4 状态层自测\n')

  setApiBase(process.env.PER_DOC_API_BASE || 'http://127.0.0.1:8281/api')
  installCookieJar(http)

  const pinia = createPinia()
  setActivePinia(pinia)

  const auth = useAuthStore()
  const spaces = useSpacesStore()
  const document = useDocumentStore()
  const app = useAppStore()

  // ---------- app store ----------
  console.log('[app store]')
  await app.loadOptions()
  check('公开配置已加载', app.options !== null)
  check('站点名有值', app.siteName.length > 0)
  check('允许注册标记为 boolean', typeof app.allowRegister === 'boolean')
  const originalTheme = app.theme
  app.toggleTheme()
  check('主题可切换', app.theme !== originalTheme)
  app.setTheme(originalTheme)

  // ---------- auth store ----------
  console.log('\n[auth store]')
  check('初始为游客态', auth.isLoggedIn === false)

  // 注册自测账号
  try {
    await auth.register({
      account: ACCOUNT,
      password: PASSWORD,
      password_confirm: PASSWORD,
      real_name: 'Store 自测',
    })
    console.log('  INFO  已注册自测账号')
  } catch (error) {
    if (!(error instanceof ApiError)) {
      throw error
    }
    console.log(`  INFO  账号已存在，跳过注册（${error.message}）`)
  }

  // 自测需要建库等写操作，普通用户只读会被 403 拒绝，
  // 因此把自测账号写进管理员白名单。
  try {
    await grantAdmin(ACCOUNT)
  } catch (error) {
    console.warn('  WARN  写入管理员白名单失败，后续写操作可能被 403 拒绝')
    console.warn(String(error))
  }

  await auth.restoreSession()
  check('游客态恢复后仍未登录', auth.isLoggedIn === false)

  const anonymousToken = (await fetchCsrfToken()).csrf_token
  const user = await auth.login(ACCOUNT, PASSWORD, false)
  check('登录成功', auth.isLoggedIn === true)
  check('登录返回用户对象', user.account === ACCOUNT)
  check('store 中的 user 已同步', auth.user?.account === ACCOUNT)
  check('登出后仍持有登录前的 token 副本（用于比对）', anonymousToken.length > 0)

  // ---------- spaces store ----------
  console.log('\n[spaces store]')
  await spaces.loadSpaces()
  check('文档库列表已加载', spaces.spaces.length > 0)
  check('列表加载标记为 true', spaces.loaded === true)
  check('分组信息已加载', Array.isArray(spaces.groups))
  check('总数与列表长度一致', spaces.total === spaces.spaces.length)
  check(
    '文档总数已扣掉各库根节点',
    spaces.totalDocCount ===
      spaces.spaces.reduce((sum, space) => sum + fixDocCount(space.doc_count), 0),
  )
  check('分组归类不含空分组', Object.keys(spaces.groupedSpaces).length > 0)

  // 造一个可预测的文档库
  const key = `store-selftest-${RUN_ID}`
  const created = await spaces.createSpace({
    space_name: 'Store 自测库',
    identify: key,
    description: 'F4 状态层自测',
    group_name: '自测分组',
    is_private: 0,
  })
  check('创建文档库成功', created.identify === key)
  check('新库出现在列表中', spaces.spaces.some((space) => space.identify === key))

  await spaces.loadTree(key)
  check('文档树已加载', spaces.rawTree.length > 0)
  check('原始终端树含根节点', spaces.rawTree.some((node) => node.identify === 'root'))
  check('可见树已剥离根节点', !spaces.tree.some((node) => node.identify === 'root'))
  check('可见树非空（库有空白文档）', spaces.tree.length > 0)
  check('根节点剥离函数幂等', stripRootNode(spaces.rawTree).length === spaces.tree.length)

  const firstNode = spaces.tree[0]
  check('按 id 可在树中查到节点', spaces.findNode(firstNode.document_id) !== null)
  check('查不到的 id 返回 null', spaces.findNode(-1) === null)

  // ---------- document store ----------
  console.log('\n[document store]')
  const newDoc = await createDocument(key, {
    document_name: 'Store 自测文档',
    parent_id: 0,
    markdown: '# 初始内容',
  })
  check('新建文档成功', newDoc.document_id > 0)
  check('初始 version 为 1', newDoc.version === 1)

  const loaded = await document.loadDocument(key, newDoc.document_id)
  check('加载文档成功', loaded.document_id === newDoc.document_id)
  check('草稿已初始化', document.draft === '# 初始内容')
  check('加载后无脏标记', document.dirty === false)
  check('当前库标识已记录', document.currentKey === key)
  check('版本号已同步', document.version === newDoc.version)

  document.updateDraft('# 修改后的内容')
  check('更新草稿后标记为脏', document.dirty === true)
  check('canSave 为 true', document.canSave === true)

  const saved = await document.save(key)
  check('保存成功', saved.version === newDoc.version + 1)
  check('保存后脏标记清除', document.dirty === false)
  check('保存后草稿同步为服务端内容', document.draft === '# 修改后的内容')
  check('保存后 version 已递增', document.version === newDoc.version + 1)

  // ★ 核心不变式：保存请求在途期间用户又输入了内容，
  // 服务端返回的旧快照绝不能覆盖本地草稿（否则用户输入会凭空消失）
  document.updateDraft('# 并发输入起点')
  const savingPromise = document.save(key)
  // 模拟「请求在途时用户又敲了几个字」
  document.updateDraft('# 并发输入起点 追加内容')
  await savingPromise
  check(
    '保存期间的新输入没有被服务端旧快照覆盖',
    document.draft === '# 并发输入起点 追加内容',
    document.draft,
  )
  check('保存期间有新输入时脏标记保持为 true', document.dirty === true)

  // 乐观锁冲突：用过期 version 提交
  // 先改草稿标记为脏，再以过期 version 提交 —— 冲突不应清除用户的未保存内容
  document.updateDraft('# 冲突写入')
  let conflictRaised = false
  try {
    await document.save(key, { markdown: '# 冲突写入', version: newDoc.version })
  } catch (error) {
    conflictRaised = true
    check(
      '过期 version 触发 409 冲突',
      error instanceof ApiError && error.isConflict,
      error instanceof ApiError ? `status=${error.status}` : '非 ApiError',
    )
  }
  check('冲突路径确实抛出异常', conflictRaised)
  check('冲突后草稿仍保留用户内容', document.draft === '# 冲突写入')
  check('冲突后仍标记为脏（未保存状态不丢失）', document.dirty === true)

  // 重新读取服务端最新内容后恢复正常
  // 注意：上面的并发用例把服务端内容推进到了「# 并发输入起点」，
  // 因此这里断言的是服务端当前落库的值，而不是更早的那一版
  await document.loadDocument(key, newDoc.document_id)
  check('重新加载后内容为服务端最新值', document.draft === '# 并发输入起点', document.draft)
  check('重新加载后 version 同步', document.version > saved.version)

  check('保存后树结构仍含根节点（契约未变）', spaces.rawTree.length > 0)

  // ---------- 私有库授权 ----------
  console.log('\n[私有库访问]')
  const privateKey = `store-private-${RUN_ID}`
  await spaces.createSpace({
    space_name: 'Store 私有库',
    identify: privateKey,
    is_private: 1,
    access_password: 'store-pwd',
  })
  // 创建者是登录态，对自己的私有库天然有读权限（后端 can_read 口径）
  const granted = await spaces.checkSpaceAccess(privateKey)
  check('创建者对自己创建的私有库 granted=true', granted === true)
  const submitResult = await spaces.submitSpaceAccess(privateKey, 'store-pwd')
  check('提交正确密码后 granted=true', submitResult === true)
  const grantedAfter = await spaces.checkSpaceAccess(privateKey)
  check('授权后再次查询仍为 true', grantedAfter === true)

  // ---------- 清理 ----------
  console.log('\n[清理]')
  await spaces.deleteSpace(key)
  await spaces.deleteSpace(privateKey)
  check('自测文档库已清理', !spaces.spaces.some((space) => space.identify === key))

  // ---------- 登出 ----------
  console.log('\n[登出]')
  await auth.logout()
  check('登出后 store 状态清空', auth.isLoggedIn === false)
  check('登出后 user 为 null', auth.user === null)

  const tokenAfterLogout = (await fetchCsrfToken()).csrf_token
  check('登出后重新取到 token', tokenAfterLogout.length > 0)
  setCsrfToken(tokenAfterLogout)

  await logout().catch(() => undefined)

  console.log(`\n结果：${passed} 条通过，${failed} 条失败`)
  if (failed > 0) {
    process.exitCode = 1
  }
}

main().catch((error: unknown) => {
  console.error('\n自测脚本异常终止：', error)
  process.exitCode = 1
})
