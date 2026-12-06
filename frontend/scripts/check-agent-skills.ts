/**
 * M3.5 Skills 管理自测脚本。
 *
 * 覆盖 `composables/useAgentSkills.ts` 的全部动作：
 * - 列表：能看到系统 Skill 与用户私有 Skill；
 * - 新建：非法名被拒、合法名成功；
 * - 详情：正文能读回；
 * - 修改：正文改动生效；
 * - 删除：记录消失；
 * - 安装 / 校验：agent 服务不可达时**优雅失败**（不是崩溃）；
 * - 权限边界：游客与非管理员访问被拒（401 / 403）。
 *
 * 用法：先启动后端，确保自测账号在管理员白名单中，再执行
 * `npm run check:agent-skills`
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
import { useAgentSkills } from '../src/composables/useAgentSkills'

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

const ADMIN_ACCOUNT = 'm35admin'
const ADMIN_PASSWORD = 'm35admin1234'
const USER_ACCOUNT = 'm35user'
const USER_PASSWORD = 'm35user1234'
const RUN_ID = Math.random().toString(36).slice(2, 8)

/** 自测用的 Skill 名 —— 每次运行都带随机后缀，避免撞上已有记录。 */
const SKILL_NAME = `m35-selftest-${RUN_ID}`

/** 确保管理员账号存在且在白名单中。 */
async function ensureAdminAccount(): Promise<void> {
  try {
    await register({
      account: ADMIN_ACCOUNT,
      password: ADMIN_PASSWORD,
      password_confirm: ADMIN_PASSWORD,
      real_name: 'M3.5 管理员',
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
  console.log('M3.5 Skills 管理自测\n')
  setupDom()

  setApiBase(process.env.PER_DOC_API_BASE || 'http://127.0.0.1:8281/api')
  installCookieJar(http)

  const pinia = createPinia()
  setActivePinia(pinia)
  const skills = useAgentSkills()

  // ---------- 管理员登录 ----------
  console.log('[管理员登录]')
  const csrf = await fetchCsrfToken()
  setCsrfToken(csrf.csrf_token)

  await ensureAdminAccount()
  await login({ account: ADMIN_ACCOUNT, password: ADMIN_PASSWORD, remember: false })
  check('管理员登录成功', true)

  // ---------- 列表 ----------
  console.log('\n[列表]')
  await skills.loadSkills()
  check('列表加载无错误', skills.error.value === '', skills.error.value)
  check('列表非空', skills.skills.value.length > 0, `长度=${skills.skills.value.length}`)

  // ---------- 新建 ----------
  console.log('\n[新建]')
  const invalid = await skills.createSkill({
    name: 'Bad Name',
    description: '非法名',
    body: '',
    allowed_tools: [],
    version: '1.0.0',
  })
  check('非法名被拒绝', invalid === false)
  check('拒绝后记录了错误', skills.error.value.length > 0)

  const created = await skills.createSkill({
    name: SKILL_NAME,
    description: '自测技能：验证 CRUD 通路',
    body: '# 自测技能\n\n这是正文。\n',
    allowed_tools: ['search_chunks'],
    version: '1.0.0',
  })
  check('新建成功', created === true, skills.error.value)

  await skills.loadSkills()
  const found = skills.skills.value.find((item) => item.name === SKILL_NAME)
  check('新 Skill 出现在列表中', found !== undefined)
  check('标记为用户私有', found?.is_user === true)
  check('描述已保存', found?.description === '自测技能：验证 CRUD 通路')

  // ---------- 详情 ----------
  console.log('\n[详情]')
  const opened = await skills.openSkill(SKILL_NAME)
  check('打开详情成功', opened === true, skills.error.value)
  check('详情含正文', (skills.editing.value?.body ?? '').includes('这是正文'))

  // ---------- 修改 ----------
  console.log('\n[修改]')
  const updated = await skills.updateSkill(SKILL_NAME, {
    name: SKILL_NAME,
    description: '自测技能：已修改',
    body: '# 自测技能\n\n修改后的正文。\n',
    allowed_tools: ['search_chunks', 'get_document'],
    version: '1.1.0',
  })
  check('修改成功', updated === true, skills.error.value)

  await skills.loadSkills()
  const afterUpdate = skills.skills.value.find((item) => item.name === SKILL_NAME)
  check('描述已更新', afterUpdate?.description === '自测技能：已修改')
  check('工具白名单已更新', (afterUpdate?.allowed_tools ?? []).length === 2)

  // ---------- 安装 / 校验（agent 不可达时应优雅失败）----------
  console.log('\n[安装与校验]')
  const validated = await skills.validate('https://example.invalid/skill.zip')
  check('校验调用有明确结果', validated !== null)
  if (validated === null) {
    check('agent 不可达时记录了错误', skills.error.value.length > 0)
  } else {
    check('校验结果含 ok 字段', typeof validated.ok === 'boolean')
  }

  const installed = await skills.install(
    'https://example.invalid/skill.zip',
    'common',
    false,
  )
  check('安装失败时返回 false 而不是抛错', installed === false)
  check('安装失败后记录了错误', skills.error.value.length > 0)

  // ---------- 删除 ----------
  console.log('\n[删除]')
  const removed = await skills.removeSkill(SKILL_NAME)
  check('删除成功', removed === true, skills.error.value)
  await skills.loadSkills()
  check(
    '已从列表中消失',
    skills.skills.value.every((item) => item.name !== SKILL_NAME),
  )

  // ---------- 权限边界 ----------
  console.log('\n[权限边界]')
  await logout()
  await fetchCsrfToken().then((r) => setCsrfToken(r.csrf_token))
  await skills.loadSkills()
  check(
    '游客访问被拒绝',
    skills.errorStatus.value === 401 || skills.errorStatus.value === 403,
    `errorStatus=${skills.errorStatus.value}`,
  )

  try {
    await register({
      account: USER_ACCOUNT,
      password: USER_PASSWORD,
      password_confirm: USER_PASSWORD,
      real_name: 'M3.5 普通用户',
    })
  } catch {
    // 账号已存在
  }
  await login({ account: USER_ACCOUNT, password: USER_PASSWORD, remember: false })
  await skills.loadSkills()
  check(
    '非管理员访问被拒绝',
    skills.errorStatus.value === 401 || skills.errorStatus.value === 403,
    `errorStatus=${skills.errorStatus.value}`,
  )

  console.log(`\n结果：${passed} 条通过，${failed} 条失败`)
  if (failed > 0) {
    process.exitCode = 1
  }
}

main().catch((error: unknown) => {
  console.error('\n自测脚本异常终止：', error)
  process.exitCode = 1
})
