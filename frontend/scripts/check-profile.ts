/**
 * F15 个人设置页自测脚本。
 *
 * 覆盖 `composables/useProfile.ts` 的全部动作与契约：
 * - 资料加载：字段齐全、无错误、加载标记复位；
 * - 密码强度校验：长度、字母、数字、两次一致、与原密码相同；
 * - 修改密码：成功、原密码错误被拒、弱密码被拒；
 * - 权限边界：游客读资料被拒（401）。
 *
 * 用法：先启动后端，再执行 `npm run check:profile`
 */

import { createPinia, setActivePinia } from 'pinia'

import { setupDom } from './dom-setup'

import {
  ApiError,
  fetchCsrfToken,
  http,
  login,
  logout,
  register,
  setApiBase,
  setCsrfToken,
} from '../src/api'
import { passwordProblems, useProfile } from '../src/composables/useProfile'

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

const ACCOUNT = 'profiletest'
const PASSWORD = 'profiletest1234'
const NEW_PASSWORD = 'profiletest5678'
const RUN_ID = Math.random().toString(36).slice(2, 8)

async function main(): Promise<void> {
  console.log('F15 个人设置自测\n')

  // Element Plus 的消息组件需要 DOM，Node 环境无 DOM 故先垫一层
  setupDom()

  setApiBase(process.env.PER_DOC_API_BASE || 'http://127.0.0.1:8281/api')
  installCookieJar(http)

  const pinia = createPinia()
  setActivePinia(pinia)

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
    await register({
      account: ACCOUNT,
      password: PASSWORD,
      password_confirm: PASSWORD,
      real_name: 'F15 自测',
    })
    await login({ account: ACCOUNT, password: PASSWORD, remember: false })
  }
  check('登录成功', true)

  // ---------- 资料加载 ----------
  console.log('\n[资料加载]')
  const profile = useProfile()
  await profile.loadProfile()
  check('资料加载后无错误', profile.error.value === '', profile.error.value)
  check('资料非空', profile.profile.value !== null)
  check('资料含账号', (profile.profile.value?.account ?? '') === ACCOUNT)
  check('资料含 member_id', (profile.profile.value?.member_id ?? 0) > 0)
  check('资料含状态字段', typeof profile.profile.value?.status === 'number')
  check('资料含注册时间', typeof profile.profile.value?.create_time === 'string')
  check('加载中标记已复位', profile.loading.value === false)

  // ---------- 管理员标记 ----------
  // `is_admin` 由后端按管理员白名单计算后下发（不是用户表的一列），
  // 前端用它决定是否展示「后台管理」入口。
  console.log('\n[管理员标记]')
  check('资料含 is_admin 字段', typeof profile.profile.value?.is_admin === 'boolean')
  check('普通账号 is_admin 为 false', profile.profile.value?.is_admin === false)

  // ---------- 密码强度规则 ----------
  console.log('\n[密码强度规则]')
  check('合格密码无问题', passwordProblems('abc12345').length === 0)
  check('过短的密码被拒', passwordProblems('ab1').length > 0)
  check('纯字母被拒', passwordProblems('abcdefgh').length > 0)
  check('纯数字被拒', passwordProblems('12345678').length > 0)
  check('过长的密码被拒', passwordProblems('a1'.repeat(40)).length > 0)

  // ---------- 前端预校验（不发请求） ----------
  console.log('\n[前端预校验]')
  const weak = await profile.changePassword({
    old_password: PASSWORD,
    new_password: 'abc',
    new_password_confirm: 'abc',
  })
  check('弱密码被前端拦下', weak === false)
  check('弱密码给出错误信息', profile.passwordError.value.length > 0)

  const mismatch = await profile.changePassword({
    old_password: PASSWORD,
    new_password: NEW_PASSWORD,
    new_password_confirm: 'different5678',
  })
  check('两次不一致被前端拦下', mismatch === false)
  check('两次不一致给出错误信息', profile.passwordError.value.includes('不一致'))

  const same = await profile.changePassword({
    old_password: PASSWORD,
    new_password: PASSWORD,
    new_password_confirm: PASSWORD,
  })
  check('与原密码相同被前端拦下', same === false)
  check('与原密码相同给出错误信息', profile.passwordError.value.includes('相同'))

  // ---------- 原密码错误 ----------
  console.log('\n[原密码错误]')
  const wrong = await profile.changePassword({
    old_password: 'wrongpassword123',
    new_password: NEW_PASSWORD,
    new_password_confirm: NEW_PASSWORD,
  })
  check('原密码错误时修改失败', wrong === false)
  check('原密码错误时记录了后端文案', profile.passwordError.value.length > 0, profile.passwordError.value)
  check('写操作标记已复位', profile.busy.value === false)

  // ---------- 修改成功 ----------
  console.log('\n[修改密码]')
  const ok = await profile.changePassword({
    old_password: PASSWORD,
    new_password: NEW_PASSWORD,
    new_password_confirm: NEW_PASSWORD,
  })
  check('修改密码成功', ok === true)
  check('成功后错误信息已清空', profile.passwordError.value === '')
  check('成功标记为 true', profile.changed.value === true)

  // ---------- 用新密码登录 ----------
  console.log('\n[新密码生效]')
  await logout()
  await login({ account: ACCOUNT, password: PASSWORD, remember: false }).then(
    () => check('旧密码已失效', false, '旧密码竟然还能登录'),
    () => check('旧密码已失效', true),
  )
  await login({ account: ACCOUNT, password: NEW_PASSWORD, remember: false }).then(
    () => check('新密码可登录', true),
    (error: unknown) =>
      check('新密码可登录', false, error instanceof Error ? error.message : '未知错误'),
  )

  // ---------- 权限边界 ----------
  console.log('\n[权限边界]')
  await logout()
  const guest = useProfile()
  await guest.loadProfile()
  check('游客读资料被拒绝', guest.profile.value === null)
  check('游客读资料记录了错误', guest.error.value.length > 0)
  const guestStatus = guest.errorStatus.value
  check('游客读资料返回 401', guestStatus === 401, `status=${guestStatus}`)

  // ---------- 清理 ----------
  console.log('\n[清理]')
  // 自测账号不删除（后端无删除用户接口），改回原密码便于下次自测
  await login({ account: ACCOUNT, password: NEW_PASSWORD, remember: false })
  await profile.changePassword({
    old_password: NEW_PASSWORD,
    new_password: PASSWORD,
    new_password_confirm: PASSWORD,
  })
  check('密码已改回原值', profile.changed.value === true)

  console.log(`\n结果：${passed} 条通过，${failed} 条失败`)
  if (failed > 0) {
    process.exitCode = 1
  }
}

main().catch((error: unknown) => {
  console.error('\n自测脚本异常终止：', error)
  process.exitCode = 1
})
