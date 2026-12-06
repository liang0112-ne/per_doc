/**
 * 自测脚本的账号自举工具。
 *
 * 背景：per_doc 的身份模型是两级 —— **管理员**（可写全部内容）与
 * **普通用户**（只读）。管理员资格存放在配置项 `md_options.admin_accounts`
 * 里，不是用户表的一列，因此：
 *
 * - 注册接口只会把「库中首个账号」自动升为管理员，已有库里的新账号不会自动获得写权限；
 * - 授予管理员资格必须写配置项，前端无法自行完成。
 *
 * 所以自测脚本不能假设「注册完就能写」，必须显式把自测账号写进白名单。
 * 否则脚本会在新环境（干净数据库）上因 403 而失败。
 *
 * 只在自测脚本中使用，不进入生产代码。
 */

import { execFile } from 'node:child_process'
import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'

const exec = promisify(execFile)

/** 后端仓库根目录（frontend/ 与 backend/ 平级）。 */
const BACKEND_ROOT = fileURLToPath(new URL('../../backend/', import.meta.url))

/** 后端虚拟环境的解释器候选（Windows 优先）。 */
const PYTHON_CANDIDATES = [
  fileURLToPath(new URL('../../backend/.venv/Scripts/python.exe', import.meta.url)),
  fileURLToPath(new URL('../../backend/.venv/bin/python', import.meta.url)),
  'python',
]

/**
 * 把账号加入管理员白名单。
 *
 * 通过执行后端脚本 `scripts/add_test_admin.py` 完成 —— 那是白名单的
 * 唯一写入入口之一（与后台界面走同一个 service），避免前端另写一套逻辑。
 *
 * @param account 要授予管理员资格的账号名
 */
export async function grantAdmin(account: string): Promise<void> {
  const script = fileURLToPath(new URL('../../backend/scripts/add_test_admin.py', import.meta.url))
  const python = PYTHON_CANDIDATES.find((item) => item === 'python' || existsSync(item)) ?? 'python'
  await exec(python, [script, account], { cwd: BACKEND_ROOT })
}
