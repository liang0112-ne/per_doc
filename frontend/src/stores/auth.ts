/**
 * 认证状态。
 *
 * 职责边界：只维护「当前登录态」与认证相关动作，不持有文档库 / 文档数据。
 * 所有 HTTP 调用都走 `@/api` 的封装函数，不直接 import axios（前端规则 §5.2）。
 *
 * CSRF Token 的生命周期由 api 层管理（登录时覆盖、登出后重取），
 * 本 store 不重复维护 Token，避免两处状态不一致。
 */

import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import {
  changePassword as changePasswordApi,
  fetchCsrfToken,
  fetchMe,
  login as loginApi,
  logout as logoutApi,
  register as registerApi,
  type LoginResponse,
  type MemberOut,
  type PasswordChangeRequest,
  type RegisterRequest,
} from '@/api'

/** 认证 store。 */
export const useAuthStore = defineStore('auth', () => {
  /** 当前登录用户；null 表示游客。 */
  const user = ref<MemberOut | null>(null)

  /** 是否正在执行登录 / 登出请求。 */
  const busy = ref(false)

  /** 当前是否处于登录态。 */
  const isLoggedIn = computed(() => user.value !== null)

  /**
   * 是否可写内容。
   *
   * per_doc 的身份模型是两级：**管理员**（可写全部内容）与**普通用户**（只读）。
   * 后端以 `md_options.admin_accounts` 白名单判定管理员资格，
   * 并在 `MemberOut.is_admin` 中随登录响应下发 —— 前端直接复用该字段，
   * 不再自行判断，避免与后端口径漂移。
   */
  const canWrite = computed(() => user.value?.is_admin === true)

  /**
   * 登录。
   *
   * api 层已完成「用响应中的 csrf_token 覆盖本地缓存」，此处不重复处理。
   */
  async function login(account: string, password: string, remember: boolean): Promise<MemberOut> {
    busy.value = true
    try {
      const result: LoginResponse = await loginApi({ account, password, remember })
      user.value = result.user
      return result.user
    } finally {
      busy.value = false
    }
  }

  /**
   * 登出。
   *
   * 后端登出是幂等的（会话已失效也返回成功），
   * 因此无论请求是否成功都要清理本地登录态。
   */
  async function logout(): Promise<void> {
    try {
      await logoutApi()
    } finally {
      user.value = null
      // 会话已变，CSRF Token 需重新获取；失败不阻塞登出流程
      try {
        await refreshCsrfToken()
      } catch {
        // Token 缺失时写操作会在 http 拦截器里自动重取并重放一次
      }
    }
  }

  /**
   * 恢复登录态。
   *
   * 应用启动时调用：先取 CSRF Token（写操作的凭证），
   * 再尝试拉取当前用户。游客时后端返回 401，属正常情况，静默处理。
   */
  async function restoreSession(): Promise<boolean> {
    try {
      await refreshCsrfToken()
    } catch {
      // Token 获取失败不阻断后续流程
    }

    try {
      user.value = await fetchMe()
      return true
    } catch {
      user.value = null
      return false
    }
  }

  /** 重新拉取 CSRF Token。 */
  async function refreshCsrfToken(): Promise<string> {
    const result = await fetchCsrfToken()
    return result.csrf_token
  }

  /** 注册新账号。注册后不自动登录，需再调一次 login()。 */
  async function register(payload: RegisterRequest): Promise<MemberOut> {
    return registerApi(payload)
  }

  /** 修改当前用户密码。 */
  async function changePassword(payload: PasswordChangeRequest): Promise<void> {
    await changePasswordApi(payload)
  }

  return {
    user,
    busy,
    isLoggedIn,
    canWrite,
    login,
    logout,
    register,
    changePassword,
    restoreSession,
    refreshCsrfToken,
  }
})
