/**
 * 应用启动引导。
 *
 * 把「首屏必须完成的初始化」集中在这里，并对外暴露一个可等待的 Promise，
 * 供路由守卫在首次导航前 await —— 否则守卫会在登录态恢复之前
 * 就把需要登录的页面判成未登录并跳走。
 *
 * 三件事，顺序有讲究：
 * 1. 应用主题（纯本地，无网络请求）；
 * 2. 拉取公开配置（站点名 / 公告 / 是否允许注册）—— 失败不阻塞启动；
 * 3. 恢复登录态 —— 先取 CSRF Token，再拉当前用户。
 */

import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'

/** 启动引导完成的信号。 */
let resolveReady: () => void = () => {}

/** 启动引导完成的 Promise。 */
export const readyPromise = new Promise<void>((resolve) => {
  resolveReady = resolve
})

/** 应用主题。 */
function applyTheme(): void {
  useAppStore().applyTheme()
}

/**
 * 恢复登录态。
 *
 * 先取 CSRF Token（写操作的凭证），再拉当前用户。
 * 游客时后端返回 401，属正常情况，静默处理为「未登录」。
 */
async function restoreSession(): Promise<void> {
  await useAuthStore().restoreSession()
}

/** 执行启动引导。 */
export async function bootstrap(): Promise<void> {
  applyTheme()

  // 配置与登录态互相独立，并行拉取以缩短首屏等待
  await Promise.allSettled([useAppStore().loadOptions(), restoreSession()])

  resolveReady()
}
