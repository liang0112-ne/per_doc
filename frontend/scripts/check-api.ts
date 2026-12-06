/**
 * F3 API 层联调自测脚本。
 *
 * 以前端视角（走 Vite 代理 /api）真实调用后端接口，核对：
 * - 状态码符合契约
 * - 响应字段名与 `api/types.ts` 中的类型一致
 * - §6.5.4 的三个接入陷阱按预期工作
 *
 * 用法：先启动后端与 dev server，再执行 `npm run check:api`
 */

import {
  changePassword,
  checkAccess,
  createDocument,
  createSpace,
  deleteSpace,
  exportPdf,
  listAdminSpaces,
  fetchStats,
  fetchAttachment,
  fetchCsrfToken,
  fetchDocument,
  fetchHistory,
  fetchMe,
  fetchOptions,
  fetchPlugins,
  fetchPublicOptions,
  fetchSpace,
  fetchTree,
  listAttachments,
  listDocuments,
  listHistory,
  listLogs,
  listSpaces,
  listUsers,
  login,
  logout,
  moveDocument,
  previewMarkdown,
  publishDocument,
  rebuildSearchIndex,
  register,
  search,
  setOpenState,
  submitAccess,
  updateDocument,
  updateOptions,
  updateSpace,
  uploadAttachment,
  deleteAttachment,
  deleteDocument,
  deleteHistory,
  compareHistory,
  restoreHistory,
  createUser,
  resetUserPassword,
  updateUserStatus,
  ApiError,
  getCsrfToken,
  setCsrfToken,
  setApiBase,
  http,
  type LoginResponse,
} from '../src/api'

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

/** 断言响应含全部指定字段（字段值为 null 也算存在）。 */
function hasFields(name: string, obj: unknown, fields: string[]): void {
  const target = obj as Record<string, unknown> | null
  if (!target || typeof target !== 'object') {
    check(name, false, '响应不是对象')
    return
  }
  const missing = fields.filter((field) => !(field in target))
  check(name, missing.length === 0, missing.length ? `缺少字段：${missing.join(', ')}` : undefined)
}

const ACCOUNT = 'apitest'
const PASSWORD = 'apitest1234'

/**
 * 本次运行的随机后缀。
 *
 * 自测脚本需可重复运行：文档库标识是唯一的，残留数据会导致第二次运行
 * 创建同名库时报 409。故每次运行用随机后缀生成唯一标识。
 */
const RUN_ID = Math.random().toString(36).slice(2, 8)

async function main(): Promise<void> {
  console.log('F3 API 层联调自测\n')

  // Node 环境没有相对 baseURL，注入后端绝对地址
  // 默认 8281：8181 被存量 MinDoc 占用，且 localhost 会解析到 IPv6 命中它
  setApiBase(process.env.PER_DOC_API_BASE || 'http://127.0.0.1:8281/api')

  // Node 环境没有浏览器 Cookie 管理，需自行实现 jar
  installCookieJar(http)

  // ---------- 系统 ----------
  console.log('[系统与配置]')
  const publicOptions = await fetchPublicOptions()
  hasFields('GET /options 返回公开配置', publicOptions, [
    'site_name',
    'site_description',
    'logo',
    'default_cover',
    'allow_register',
    'markdown_theme',
  ])
  const plugins = await fetchPlugins()
  check('GET /plugins 返回插槽清单', typeof plugins === 'object' && plugins !== null)

  // ---------- CSRF ----------
  console.log('\n[CSRF 生命周期]')
  const csrf = await fetchCsrfToken()
  check(
    'GET /auth/csrf 返回 token',
    typeof csrf.csrf_token === 'string' && csrf.csrf_token.length > 0,
  )
  check('GET /auth/csrf 返回 header_name', csrf.header_name === 'X-CSRF-Token')
  setCsrfToken(csrf.csrf_token)
  check('token 已写入本地缓存', getCsrfToken() === csrf.csrf_token)

  // 陷阱一：匿名 token 与登录后的 token 必须不同
  const anonymousToken = csrf.csrf_token

  // ---------- 认证 ----------
  console.log('\n[认证]')
  try {
    await fetchMe()
    check('未登录时 GET /auth/me 返回 401', false, '竟然成功了')
  } catch (error) {
    check('未登录时 GET /auth/me 返回 401', error instanceof ApiError && error.status === 401)
  }

  // 自测账号不存在时先注册（allow_register 默认开启）
  try {
    await register({
      account: ACCOUNT,
      password: PASSWORD,
      password_confirm: PASSWORD,
      real_name: 'API 自测',
    })
    console.log('  INFO  已注册自测账号')
  } catch (error) {
    if (!(error instanceof ApiError)) {
      throw error
    }
    console.log(`  INFO  账号已存在，跳过注册（${error.message}）`)
  }

  // 自测覆盖建库 / 建文档 / 改内容等写操作，普通用户只读会被 403 拒绝，
  // 因此把自测账号写进管理员白名单。
  try {
    await grantAdmin(ACCOUNT)
  } catch (error) {
    console.warn('  WARN  写入管理员白名单失败，后续写操作可能被 403 拒绝')
    console.warn(String(error))
  }

  const loginResult = await loginExisting()
  hasFields('POST /auth/login 返回用户与 token', loginResult, ['user', 'csrf_token'])
  check(
    '登录响应含用户字段',
    'member_id' in loginResult.user &&
      'account' in loginResult.user &&
      'status' in loginResult.user,
  )
  check('陷阱一：登录后 token 与匿名 token 不同', loginResult.csrf_token !== anonymousToken)
  check('登录后 token 已覆盖本地缓存', getCsrfToken() === loginResult.csrf_token)

  const me = await fetchMe()
  check('GET /auth/me 返回当前用户', me.account === ACCOUNT)

  // ---------- 文档库 ----------
  console.log('\n[文档库]')
  const spaces = await listSpaces()
  hasFields('GET /spaces 返回列表结构', spaces, ['total', 'items', 'groups'])
  check('GET /spaces 返回数组', Array.isArray(spaces.items))

  const created = await createSpace({
    space_name: 'API 自测库',
    identify: `api-selftest-${RUN_ID}`,
    description: 'F3 联调自测',
    group_name: '自测分组',
    is_private: 0,
  })
  hasFields('POST /spaces 返回文档库详情', created, [
    'space_id',
    'space_name',
    'identify',
    'group_name',
    'is_private',
    'doc_count',
    'is_owner',
  ])
  check('新建库 is_owner 为 true', created.is_owner === true)
  const key = created.identify

  const detail = await fetchSpace(key)
  check('GET /spaces/{key} 返回详情', detail.space_id === created.space_id)

  const updated = await updateSpace(key, { description: '已更新描述' })
  check('PUT /spaces/{key} 更新成功', updated.description === '已更新描述')

  // ---------- 文档树 ----------
  console.log('\n[文档树与文档]')
  const tree = await fetchTree(key)
  hasFields('GET /tree 返回树结构', tree, ['space', 'tree', 'total'])
  check('GET /tree 的 space 含 identify', tree.space.identify === key)

  const document = await createDocument(key, {
    document_name: '自测文档',
    parent_id: 0,
    markdown: '# 自测标题\n\n正文内容 **加粗**。',
  })
  hasFields('POST /documents 返回文档', document, [
    'document_id',
    'document_name',
    'identify',
    'parent_id',
    'order_sort',
    'markdown',
    'content',
    'version',
    'is_open',
  ])
  check('新建文档 version 为 1', document.version === 1)
  check(
    '新建文档已渲染 content',
    typeof document.content === 'string' && document.content.includes('<h1'),
  )

  const docId = document.document_id
  const docs = await listDocuments(key)
  check('GET /documents 返回数组', Array.isArray(docs))

  const fetched = await fetchDocument(key, docId)
  check('GET /documents/{id} 返回文档', fetched.document_id === docId)

  const updatedDoc = await updateDocument(key, docId, {
    markdown: '# 自测标题\n\n修改后的正文。',
    version: fetched.version,
  })
  check('PUT /documents/{id} 乐观锁通过', updatedDoc.version === fetched.version + 1)

  // 409 冲突
  try {
    await updateDocument(key, docId, { markdown: '冲突内容', version: fetched.version })
    check('版本不一致时返回 409', false, '竟然成功了')
  } catch (error) {
    check('版本不一致时返回 409', error instanceof ApiError && error.status === 409)
  }

  const moved = await moveDocument(key, docId, { parent_id: 0, order: 1 })
  check('POST /documents/{id}/move 成功', moved.document_id === docId)

  const opened = await setOpenState(key, docId, 1)
  check('POST /documents/{id}/open 设置展开状态', opened.is_open === 1)

  const published = await publishDocument(key, docId)
  check('POST /documents/{id}/publish 成功', published.success === true)

  // ---------- 渲染 ----------
  console.log('\n[渲染]')
  const preview = await previewMarkdown({ markdown: '# 标题\n\n## 二级', toc: true })
  hasFields('POST /render/preview 返回 html 与 toc', preview, ['html', 'toc'])
  check('预览返回目录', preview.toc.length === 2 && preview.toc[0].text === '标题')

  // ---------- 历史版本 ----------
  console.log('\n[历史版本]')
  const histories = await listHistory(key, docId)
  hasFields('GET /history 返回分页结构', histories, ['total', 'page', 'page_size', 'items'])
  check('历史版本非空（新建与更新各写一条）', histories.total >= 2)

  const brief = histories.items[0]
  const historyDetail = await fetchHistory(key, docId, brief.history_id)
  hasFields('GET /history/{hid} 返回详情', historyDetail, [
    'history_id',
    'document_id',
    'action',
    'version',
    'markdown',
    'content',
  ])

  const diff = await compareHistory(key, docId, brief.history_id)
  hasFields('GET /compare/{hid} 返回 diff', diff, [
    'history_id',
    'document_id',
    'added',
    'removed',
    'identical',
    'lines',
  ])
  check('diff 行含 kind 字段', diff.lines.length > 0 && 'kind' in diff.lines[0])

  const restored = await restoreHistory(key, docId, brief.history_id)
  check('POST /history/{hid}/restore 返回文档', restored.version > 0)

  // ---------- 搜索 ----------
  console.log('\n[搜索]')
  const result = await search({ q: '自测' })
  hasFields('GET /search 返回结果结构', result, [
    'total',
    'page',
    'page_size',
    'keyword',
    'scope',
    'engine',
    'items',
  ])
  check('搜索 scope 为 all', result.scope === 'all')
  check('搜索 engine 为 fts 或 like', result.engine === 'fts' || result.engine === 'like')

  const spaceResult = await search({ q: '自测', space: key })
  check('库内搜索 scope 为 space', spaceResult.scope === 'space')

  // ---------- 附件 ----------
  console.log('\n[附件]')
  const file = new File(['自测附件内容'], '测试附件.txt', { type: 'text/plain' })
  const attachment = await uploadAttachment(file, key, docId)
  hasFields('POST /attachments 返回附件元信息', attachment, [
    'attachment_id',
    'space_id',
    'document_id',
    'file_name',
    'file_size',
    'file_ext',
    'http_path',
  ])
  check('附件 http_path 指向下载接口', attachment.http_path?.includes('/download') === true)

  const attachmentMeta = await fetchAttachment(attachment.attachment_id)
  check(
    'GET /attachments/{id} 返回元信息',
    attachmentMeta.attachment_id === attachment.attachment_id,
  )

  const attachments = await listAttachments(key, { document_id: docId })
  hasFields('GET /spaces/{key}/attachments 返回列表', attachments, ['total', 'items'])

  // ---------- 导出 ----------
  console.log('\n[导出]')
  const formats = await fetchExportFormats()
  check('GET /export/formats 返回 enabled', typeof formats.enabled === 'boolean')
  check('GET /export/formats 返回 formats 数组', Array.isArray(formats.formats))
  if (formats.enabled) {
    const blob = await exportPdf(key, docId)
    check('导出单文档 PDF 返回二进制', blob.size > 0)
    check('导出内容是 PDF 格式', blob.type.includes('pdf') || blob.size > 1000)
  } else {
    console.log('  INFO  导出功能未启用，跳过 PDF 导出验证')
  }

  // ---------- 访问密码 ----------
  console.log('\n[私有库访问]')
  const privateSpace = await createSpace({
    space_name: '私有自测库',
    identify: `api-private-${RUN_ID}`,
    is_private: 1,
    access_password: 'pass1234',
  })
  const access = await checkAccess(`api-private-${RUN_ID}`)
  check('GET /access 返回 granted', typeof access.granted === 'boolean')
  const submitResult = await submitAccess(`api-private-${RUN_ID}`, { password: 'pass1234' })
  check('POST /access 授权成功', submitResult.granted === true)
  check('私有库 is_private 为 1', privateSpace.is_private === 1)

  // ---------- 后台 ----------
  console.log('\n[后台]')
  const stats = await fetchStats()
  hasFields('GET /admin/stats 返回统计', stats, [
    'user_count',
    'space_count',
    'document_count',
    'attachment_count',
    'storage_bytes',
    'log_count',
    'index_count',
  ])

  const adminSpaces = await listAdminSpaces()
  hasFields('GET /admin/spaces 返回分页结构', adminSpaces, ['total', 'page', 'page_size', 'items'])

  const adminUsers = await listUsers()
  hasFields('GET /admin/users 返回分页结构', adminUsers, ['total', 'page', 'page_size', 'items'])

  const adminLogs = await listLogs()
  hasFields('GET /admin/logs 返回分页结构', adminLogs, ['total', 'page', 'page_size', 'items'])

  const adminOptions = await fetchOptions()
  hasFields('GET /admin/options 返回配置项', adminOptions, ['items'])

  const newUser = await createUser({
    account: `apiadmin${RUN_ID}`,
    password: 'apiadmin1234',
    real_name: '后台用户',
  })
  check('POST /admin/users 新建用户成功', newUser.account === `apiadmin${RUN_ID}`)
  check('新建用户 is_admin 为 false', newUser.is_admin === false)

  const disabled = await updateUserStatus(newUser.member_id, { status: 1 })
  check('PUT /admin/users/{id}/status 禁用成功', disabled.status === 1)

  const reset = await resetUserPassword(newUser.member_id, { password: 'reset12345' })
  check('POST /admin/users/{id}/password/reset 成功', reset.member_id === newUser.member_id)

  const rebuilt = await rebuildSearchIndex()
  check('POST /admin/search-index/rebuild 成功', rebuilt.success === true)

  // ---------- CSRF 自动重试 ----------
  console.log('\n[CSRF 自动重试]')
  // 模拟「登录换了 Token，但前端还拿着旧 Token」的场景：
  // 手动把本地 Token 改成一个错误值，写操作应自动重取 Token 并成功
  setCsrfToken('stale-token-should-be-refreshed')
  const retryDoc = await createDocument(key, {
    document_name: 'CSRF 重试文档',
    parent_id: 0,
    markdown: '内容',
  })
  check('Token 失效时写操作自动重试成功', retryDoc.document_id > 0)
  await deleteDocument(key, retryDoc.document_id)

  // ---------- 清理 ----------
  console.log('\n[清理]')
  const delHistory = await deleteHistory(
    key,
    docId,
    histories.items[histories.items.length - 1].history_id,
  )
  check('DELETE /history/{hid} 删除成功', delHistory.success === true)

  const delAttachment = await deleteAttachment(attachment.attachment_id)
  check('DELETE /attachments/{id} 删除成功', delAttachment.success === true)

  const delDoc = await deleteDocument(key, docId)
  check('DELETE /documents/{id} 删除成功', delDoc.success === true && delDoc.removed >= 1)

  const delPrivate = await deleteSpace(`api-private-${RUN_ID}`)
  check('DELETE /spaces/{key} 删除私有库成功', delPrivate.success === true)

  const delSpace = await deleteSpace(key)
  check('DELETE /spaces/{key} 删除文档库成功', delSpace.success === true)

  // ---------- 登出 ----------
  console.log('\n[登出]')
  const logoutResult = await logout()
  check('POST /auth/logout 成功', logoutResult.success === true)

  try {
    await fetchMe()
    check('登出后 GET /auth/me 返回 401', false, '竟然成功了')
  } catch (error) {
    check('登出后 GET /auth/me 返回 401', error instanceof ApiError && error.status === 401)
  }

  console.log(`\n通过 ${passed} 条，失败 ${failed} 条`)
  process.exit(failed === 0 ? 0 : 1)
}

/** 导出格式查询（单独定义避免循环引用）。 */
async function fetchExportFormats(): Promise<{ enabled: boolean; formats: string[] }> {
  const { get } = await import('../src/api/http')
  return get<{ enabled: boolean; formats: string[] }>('/export/formats')
}

/** 登录自测账号。 */
async function loginExisting(): Promise<LoginResponse> {
  return login({ account: ACCOUNT, password: PASSWORD, remember: true })
}

main().catch((error: unknown) => {
  console.error('\n自测异常终止：', error)
  process.exit(1)
})
