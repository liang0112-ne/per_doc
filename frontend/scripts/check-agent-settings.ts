/**
 * AG15 / M1 智能体管理页自测脚本。
 *
 * 覆盖 `composables/useAgentSettings.ts` 的全部动作：
 * - 模型档案：新增 / 读取 / 修改 / 删除；
 * - **Key 脱敏**：读取与保存的响应里都不含明文 Key；
 * - **Key 保留**：`api_key` 传空或传脱敏值 → 后端保留原 Key；
 * - 连通性测试：用一个必然失败的端点，验证返回结构与失败提示；
 * - 分组配置：读取 / 保存 / 类型校验 / 未知键被拒；
 * - 权限边界：游客与非管理员访问被拒（401 / 403）。
 *
 * 用法：先启动后端，确保自测账号在管理员白名单中，再执行
 * `npm run check:agent-settings`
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
import { useAgentSettings } from '../src/composables/useAgentSettings'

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

const ADMIN_ACCOUNT = 'm1admin'
const ADMIN_PASSWORD = 'm1admin1234'
const USER_ACCOUNT = 'm1user'
const USER_PASSWORD = 'm1user1234'
const RUN_ID = Math.random().toString(36).slice(2, 8)

/** 自测用的假 Key —— 只用于验证「不落明文 / 不回显」，不会真实调用任何端点。 */
const FAKE_KEY = 'sk-m1-selftest-key-0000'

/** 确保管理员账号存在且在白名单中。 */
async function ensureAdminAccount(): Promise<void> {
  try {
    await register({
      account: ADMIN_ACCOUNT,
      password: ADMIN_PASSWORD,
      password_confirm: ADMIN_PASSWORD,
      real_name: 'M1 管理员',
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
  console.log('AG15 / M1 智能体管理自测\n')
  setupDom()

  setApiBase(process.env.PER_DOC_API_BASE || 'http://127.0.0.1:8281/api')
  installCookieJar(http)

  const pinia = createPinia()
  setActivePinia(pinia)
  const agent = useAgentSettings()

  // ---------- 管理员登录 ----------
  console.log('[管理员登录]')
  const csrf = await fetchCsrfToken()
  setCsrfToken(csrf.csrf_token)

  await ensureAdminAccount()
  await login({ account: ADMIN_ACCOUNT, password: ADMIN_PASSWORD, remember: false })
  check('管理员登录成功', true)

  // ---------- 模型档案 ----------
  console.log('\n[模型档案]')
  await agent.loadProfiles()
  check('档案列表加载无错误', agent.error.value === '', agent.error.value)

  const profileName = `M1 自测档案 ${RUN_ID}`
  const saved = await agent.saveProfile({
    name: profileName,
    base_url: 'https://api.example.invalid/v1',
    model: 'm1-test-model',
    api_key: FAKE_KEY,
    provider: 'openai_compat',
    temperature: 0.3,
    max_tokens: 2048,
    timeout: 30,
    supports_tools: true,
    is_default: false,
    is_active: true,
  })
  check('保存档案成功', saved === true, agent.error.value)

  await agent.loadProfiles()
  const profile = agent.profiles.value.find((item) => item.name === profileName)
  check('档案已出现在列表中', profile !== undefined)
  check('档案带 id', typeof profile?.id === 'string' && (profile?.id.length ?? 0) > 0)
  check('档案标记为已配置 Key', profile?.has_api_key === true)

  // 脱敏：响应里绝不能出现明文 Key
  const raw = JSON.stringify(agent.profiles.value)
  check('列表响应不含明文 Key', !raw.includes(FAKE_KEY))
  check('列表展示脱敏 Key', (profile?.api_key_masked ?? '').startsWith('****'))

  // 修改档案（api_key 留空 → 保留原 Key）
  const modified = await agent.saveProfile({
    id: profile?.id ?? null,
    name: profileName,
    base_url: 'https://api.example.invalid/v1',
    model: 'm1-test-model-v2',
    provider: 'openai_compat',
    temperature: 0.5,
    max_tokens: 2048,
    timeout: 30,
    supports_tools: true,
    is_default: false,
    is_active: true,
  })
  check('修改档案成功', modified === true, agent.error.value)

  await agent.loadProfiles()
  const updated = agent.profiles.value.find((item) => item.id === profile?.id)
  check('模型名已更新', updated?.model === 'm1-test-model-v2', updated?.model)
  check('修改后仍标记为已配置 Key', updated?.has_api_key === true)
  check('修改后响应不含明文 Key', !JSON.stringify(agent.profiles.value).includes(FAKE_KEY))

  // 回传脱敏值 → 同样保留原 Key
  await agent.saveProfile({
    id: profile?.id ?? null,
    name: profileName,
    base_url: 'https://api.example.invalid/v1',
    model: 'm1-test-model-v3',
    api_key: updated?.api_key_masked ?? '',
    provider: 'openai_compat',
    is_default: false,
    is_active: true,
  })
  await agent.loadProfiles()
  const maskedRoundTrip = agent.profiles.value.find((item) => item.id === profile?.id)
  check('回传脱敏值后 Key 仍保留', maskedRoundTrip?.has_api_key === true)
  check('回传脱敏值后模型名已更新', maskedRoundTrip?.model === 'm1-test-model-v3')

  // 非法端点地址应被拒绝
  const badSave = await agent.saveProfile({
    name: '非法地址',
    base_url: 'not-a-url',
    model: 'x',
    api_key: 'sk-x',
  })
  check('非法端点地址被拒绝', badSave === false)
  check('拒绝后记录了错误', agent.error.value.length > 0)

  // ---------- 连通性测试 ----------
  console.log('\n[连通性测试]')
  const testResult = await agent.testProfile(profile?.id ?? '')
  check('测试返回结构完整', testResult !== null)
  check('测试结果含 success 字段', typeof testResult?.success === 'boolean')
  check('测试结果含说明文字', (testResult?.message ?? '').length > 0)
  check(
    '不可达端点测试失败',
    testResult?.success === false,
    `success=${testResult?.success}`,
  )

  // ---------- 分组配置 ----------
  console.log('\n[分组配置]')
  await agent.loadGroups()
  check('分组配置加载无错误', agent.error.value === '', agent.error.value)
  check('含检索分组', agent.groups.value.retrieval !== undefined)
  check('含沙箱分组', agent.groups.value.sandbox !== undefined)
  check('含联网搜索分组', agent.groups.value.web_search !== undefined)
  check('切片长度有默认值', Number(agent.groups.value.retrieval?.chunk_size ?? 0) > 0)

  const groupSaved = await agent.saveGroup('retrieval', { chunk_size: 640 })
  check('保存分组配置成功', groupSaved === true, agent.error.value)
  check('保存后立即生效', agent.groups.value.retrieval?.chunk_size === 640)

  // 未知键应被拒绝
  const unknownGroup = await agent.saveGroup('retrieval', { not_exist_key: 1 })
  check('未知配置键被拒绝', unknownGroup === false)

  // 未知分组应被拒绝
  const unknownName = await agent.saveGroup('not_a_group', { x: 1 })
  check('未知分组被拒绝', unknownName === false)

  // 越界值应被拒绝
  const outOfRange = await agent.saveGroup('retrieval', { chunk_size: 999999 })
  check('越界值被拒绝', outOfRange === false)

  // 还原
  await agent.saveGroup('retrieval', { chunk_size: 600 })

  // ---------- 删除档案 ----------
  console.log('\n[删除档案]')
  const removed = await agent.removeProfile(profile?.id ?? '')
  check('删除档案成功', removed === true, agent.error.value)
  await agent.loadProfiles()
  check(
    '档案已从列表中消失',
    agent.profiles.value.every((item) => item.id !== profile?.id),
  )

  // 删除不存在的档案应被拒绝
  const removeMissing = await agent.removeProfile('not-exist-id')
  check('删除不存在的档案被拒绝', removeMissing === false)

  // ---------- 权限边界 ----------
  console.log('\n[权限边界]')
  await logout()
  await fetchCsrfToken().then((r) => setCsrfToken(r.csrf_token))
  await agent.loadProfiles()
  check(
    '游客访问被拒绝',
    agent.errorStatus.value === 401 || agent.errorStatus.value === 403,
    `errorStatus=${agent.errorStatus.value}`,
  )

  try {
    await register({
      account: USER_ACCOUNT,
      password: USER_PASSWORD,
      password_confirm: USER_PASSWORD,
      real_name: 'M1 普通用户',
    })
  } catch {
    // 账号已存在
  }
  await login({ account: USER_ACCOUNT, password: USER_PASSWORD, remember: false })
  await agent.loadProfiles()
  check(
    '非管理员访问被拒绝',
    agent.errorStatus.value === 401 || agent.errorStatus.value === 403,
    `errorStatus=${agent.errorStatus.value}`,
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
