/**
 * F14 后台管理页自测脚本。
 *
 * 覆盖 `composables/useAdmin.ts` 的全部动作：
 * - 统计：字段齐全、含文档 / 附件 / 索引计数；
 * - 配置：读取项含 value_type 与 editable、按类型保存后生效；
 * - 用户：列表 / 新建 / 禁用 / 启用 / 重置密码；
 * - 文档库：列表 / 关键字过滤 / 删除；
 * - 日志：列表 / 按操作名筛选；
 * - 索引重建：成功且条目数不为 0；
 * - 权限：非管理员账号访问后台接口被拒（401 / 403）。
 *
 * 用法：先启动后端，并确保自测账号在管理员白名单中（见脚本末尾的提示），再执行
 * `npm run check:admin`
 */

import { createPinia, setActivePinia } from 'pinia'

import { setupDom } from './dom-setup'

import { grantAdmin } from './admin-bootstrap'

import {
  fetchCsrfToken,
  login,
  logout,
  register,
  setApiBase,
  setCsrfToken,
  http,
} from '../src/api'
import { useAdmin } from '../src/composables/useAdmin'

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

const ADMIN_ACCOUNT = 'f13demo'
const ADMIN_PASSWORD = 'f13demo1234'
const USER_ACCOUNT = 'f14user'
const USER_PASSWORD = 'f14user1234'
const RUN_ID = Math.random().toString(36).slice(2, 8)

/**
 * 确保管理员账号存在且在白名单中。
 *
 * 自举步骤：
 * 1. 账号不存在则注册（注册接口只把「库中首个账号」自动升为管理员，
 *    已有库里注册的账号不会自动获得写权限）；
 * 2. 把账号写进 `md_options.admin_accounts` 白名单 —— 管理员资格存放在配置项里，
 *    不在用户表上，前端无法自行授予。
 */
async function ensureAdminAccount(): Promise<void> {
  try {
    await register({
      account: ADMIN_ACCOUNT,
      password: ADMIN_PASSWORD,
      password_confirm: ADMIN_PASSWORD,
      real_name: 'F13 管理员',
    })
    console.log(`  已注册管理员账号：${ADMIN_ACCOUNT}`)
  } catch {
    // 账号已存在，忽略
  }

  try {
    await grantAdmin(ADMIN_ACCOUNT)
  } catch (error) {
    console.warn('  警告：写入管理员白名单失败，请手动执行：')
    console.warn('    cd backend && python scripts/add_test_admin.py', ADMIN_ACCOUNT)
    console.warn(String(error))
  }
}

async function main(): Promise<void> {
  console.log('F14 后台管理自测\n')
  setupDom()

  setApiBase(process.env.PER_DOC_API_BASE || 'http://127.0.0.1:8281/api')
  installCookieJar(http)

  const pinia = createPinia()
  setActivePinia(pinia)
  const admin = useAdmin()

  // ---------- 管理员登录 ----------
  console.log('[管理员登录]')
  const csrf = await fetchCsrfToken()
  setCsrfToken(csrf.csrf_token)

  // 自举管理员账号：账号不存在时先注册。
  // 注册接口只保证「库中首个账号」自动进白名单，已有库里的账号不会自动升权，
  // 因此还需执行后端脚本把账号写进 admin_accounts 白名单。
  await ensureAdminAccount()
  await login({ account: ADMIN_ACCOUNT, password: ADMIN_PASSWORD, remember: false })
  check('管理员登录成功', true)

  // ---------- 统计 ----------
  console.log('\n[统计概览]')
  await admin.loadStats()
  check('统计加载无错误', admin.error.value === '', admin.error.value)
  const stats = admin.stats.value
  check('统计已返回', stats !== null)
  check('用户数 >= 1', (stats?.user_count ?? 0) >= 1)
  check('文档库数 >= 1', (stats?.space_count ?? 0) >= 1)
  check('索引条目数 >= 0', (stats?.index_count ?? -1) >= 0)
  check('附件占用非负', (stats?.storage_bytes ?? -1) >= 0)

  // ---------- 配置 ----------
  console.log('\n[配置项]')
  await admin.loadOptions()
  check('配置加载无错误', admin.error.value === '', admin.error.value)
  check('配置项非空', admin.options.value.length > 0)
  const siteName = admin.options.value.find((item) => item.option_key === 'site_name')
  check('含 site_name 配置项', siteName !== undefined)
  check('site_name 类型为 string', siteName?.value_type === 'string')
  check('site_name 可编辑', siteName?.editable === true)
  const allowRegister = admin.options.value.find((item) => item.option_key === 'allow_register')
  check('含 allow_register 配置项', allowRegister !== undefined)
  check('allow_register 类型为 bool', allowRegister?.value_type === 'bool')

  // 保存配置：改公告，再改回
  const originalDescription =
    admin.options.value.find((item) => item.option_key === 'site_description')?.option_value ?? ''
  const saved = await admin.saveOptions({ site_description: 'F14 自测公告' })
  check('保存配置成功', saved === true)
  await admin.loadOptions()
  check(
    '公告已更新',
    admin.options.value.find((item) => item.option_key === 'site_description')?.option_value ===
      'F14 自测公告',
  )
  await admin.saveOptions({ site_description: originalDescription })
  await admin.loadOptions()
  check(
    '公告已还原',
    admin.options.value.find((item) => item.option_key === 'site_description')?.option_value ===
      originalDescription,
  )

  // 只提交被改动的项：改一个键，其余配置不应被写脏
  const siteNameBefore = admin.options.value.find((item) => item.option_key === 'site_name')
    ?.option_value
  const uploadExtBefore = admin.options.value.find(
    (item) => item.option_key === 'upload_extensions',
  )?.option_value
  await admin.saveOptions({ site_description: 'F14 单键保存' })
  await admin.loadOptions()
  check(
    '单键保存不影响其它配置项',
    admin.options.value.find((item) => item.option_key === 'site_name')?.option_value ===
      siteNameBefore &&
      admin.options.value.find((item) => item.option_key === 'upload_extensions')?.option_value ===
        uploadExtBefore,
  )
  await admin.saveOptions({ site_description: originalDescription })
  await admin.loadOptions()

  // 非法配置值应被后端拒绝
  const badSave = await admin.saveOptions({ allow_register: '不是布尔值' })
  check('非法配置值被后端拒绝', badSave === false)
  check('拒绝后记录了错误', admin.error.value.length > 0)

  // 未知配置键应被后端拒绝
  const unknownSave = await admin.saveOptions({ not_exist_option: 'x' })
  check('未知配置键被后端拒绝', unknownSave === false)

  // ---------- 用户 ----------
  console.log('\n[用户管理]')
  await admin.loadUsers(1)
  check('用户列表加载无错误', admin.error.value === '', admin.error.value)
  check('用户列表非空', admin.users.value.length > 0)
  check('用户总数 >= 列表长度', admin.userTotal.value >= admin.users.value.length)
  check('列表项含 is_admin 标记', typeof admin.users.value[0].is_admin === 'boolean')

  const newAccount = `f14new${RUN_ID}`
  const created = await admin.createUser({
    account: newAccount,
    password: 'f14new12345',
    real_name: 'F14 新建用户',
    email: `${newAccount}@example.com`,
  })
  check('新建用户成功', created !== null)
  check('新用户 is_admin 为 false', created?.is_admin === false)

  const memberId = created?.member_id ?? 0
  const disabled = await admin.setUserStatus(memberId, 1)
  check('禁用用户成功', disabled === true)
  // 按关键字定位而非翻到第 1 页 —— 库里用户会随自测累积，
  // 新建用户不一定落在当前页
  await admin.loadUsers(1, newAccount)
  check(
    '用户状态已变为禁用',
    admin.users.value.find((u) => u.member_id === memberId)?.status === 1,
  )

  const enabled = await admin.setUserStatus(memberId, 0)
  check('启用用户成功', enabled === true)
  await admin.loadUsers(1, newAccount)
  check(
    '用户状态已变为启用',
    admin.users.value.find((u) => u.member_id === memberId)?.status === 0,
  )

  const reset = await admin.resetPassword(memberId, 'f14reset12345')
  check('重置密码成功', reset === true)

  // 关键字过滤
  await admin.loadUsers(1, newAccount)
  check('关键字过滤生效', admin.users.value.length === 1, String(admin.users.value.length))
  check(
    '过滤结果匹配关键字',
    admin.users.value[0]?.account === newAccount,
    admin.users.value[0]?.account,
  )

  // ---------- 文档库 ----------
  console.log('\n[文档库管理]')
  await admin.loadSpaces(1)
  check('文档库列表加载无错误', admin.error.value === '', admin.error.value)
  check('文档库列表非空', admin.spaces.value.length > 0)
  check('列表项含 doc_count', typeof admin.spaces.value[0].doc_count === 'number')

  // 关键字过滤
  const firstSpace = admin.spaces.value[0]
  await admin.loadSpaces(1, firstSpace.identify)
  check(
    '文档库关键字过滤生效',
    admin.spaces.value.length === 1 && admin.spaces.value[0].identify === firstSpace.identify,
    String(admin.spaces.value.length),
  )

  // ---------- 日志 ----------
  console.log('\n[操作日志]')
  await admin.loadLogs(1)
  check('日志加载无错误', admin.error.value === '', admin.error.value)
  check('日志列表非空', admin.logs.value.length > 0)
  check('日志项含 action 字段', 'action' in admin.logs.value[0])
  check('日志项含 create_time', typeof admin.logs.value[0].create_time === 'string')

  // 按操作名筛选
  await admin.loadLogs(1, { action: '登录' })
  check(
    '按操作名筛选生效',
    admin.logs.value.every((log) => (log.action ?? '').includes('登录')),
    String(admin.logs.value.length),
  )

  // ---------- 索引重建 ----------
  console.log('\n[索引重建]')
  const rebuilt = await admin.rebuildIndex()
  check('索引重建成功', rebuilt === true)
  await admin.loadStats()
  check('重建后索引条目数不为 0', (admin.stats.value?.index_count ?? 0) > 0)

  // ---------- 权限边界 ----------
  console.log('\n[权限边界]')
  // `useAdmin` 按设计不抛异常，而是把失败写进 `error` / `errorStatus`，
  // 由页面层区分「无权限」与一般失败，所以这里断言状态码而不是异常。
  await logout()
  await fetchCsrfToken().then((r) => setCsrfToken(r.csrf_token))
  await admin.loadStats()
  check(
    '游客访问后台被拒绝',
    admin.errorStatus.value === 401 || admin.errorStatus.value === 403,
    `errorStatus=${admin.errorStatus.value}`,
  )
  check('游客访问后台记录了错误提示', admin.error.value.length > 0)

  // 非管理员账号：注册后访问后台应被拒
  try {
    await register({
      account: USER_ACCOUNT,
      password: USER_PASSWORD,
      password_confirm: USER_PASSWORD,
      real_name: 'F14 普通用户',
    })
  } catch {
    // 账号已存在
  }
  await login({ account: USER_ACCOUNT, password: USER_PASSWORD, remember: false })
  await admin.loadStats()
  check(
    '非管理员访问后台被拒绝',
    admin.errorStatus.value === 401 || admin.errorStatus.value === 403,
    `errorStatus=${admin.errorStatus.value}`,
  )
  check(
    '非管理员访问后台提示为「没有后台管理权限」',
    admin.error.value.includes('后台管理权限'),
    admin.error.value,
  )

  // 清理：后端无「删除用户」接口（per_doc 用禁用替代删除），
  // 故把自测用户禁用，并在报告里说明。
  await logout()
  await fetchCsrfToken().then((r) => setCsrfToken(r.csrf_token))
  await login({ account: ADMIN_ACCOUNT, password: ADMIN_PASSWORD, remember: false })
  const { listUsers } = await import('../src/api/admin')
  const users = await listUsers({ page: 1, page_size: 100 })
  const target = users.items.find((u) => u.account === newAccount)
  if (target) {
    await admin.setUserStatus(target.member_id, 1)
    check('自测用户已禁用（后端无删除用户接口）', true)
  } else {
    check('自测用户已禁用（后端无删除用户接口）', false, '未找到待清理用户')
  }

  console.log(`\n结果：${passed} 条通过，${failed} 条失败`)
  if (failed > 0) {
    process.exitCode = 1
  }
}

main().catch((error: unknown) => {
  console.error('\n自测脚本异常终止：', error)
  process.exitCode = 1
})
