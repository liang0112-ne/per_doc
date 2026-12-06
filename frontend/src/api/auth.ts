/**
 * 认证接口。
 *
 * CSRF Token 生命周期（§6.5.4 陷阱一）：
 * - 应用启动时调 `fetchCsrfToken()` 取一次，缓存到 localStorage；
 * - 登录成功后必须用 `LoginResponse.csrf_token` **覆盖**缓存；
 * - 登出后需重新取 Token（会话已变）。
 */

import { del, get, markSessionActive, markSessionInactive, post, put, setCsrfToken } from './http'
import type {
  AvatarResponse,
  CsrfResponse,
  LoginRequest,
  LoginResponse,
  MemberOut,
  PasswordChangeRequest,
  ProfileUpdateRequest,
  PublicOptionsOut,
  RegisterRequest,
  SuccessResult,
} from './types'

/** 登录。成功后覆盖本地 CSRF Token。 */
export function login(payload: LoginRequest): Promise<LoginResponse> {
  return post<LoginResponse>('/auth/login', payload).then((result) => {
    // 陷阱一：登录会更换 CSRF Token，必须覆盖缓存，否则所有写操作 403
    setCsrfToken(result.csrf_token)
    markSessionActive()
    return result
  })
}

/** 登出。会话已失效时后端也返回成功（幂等）。 */
export function logout(): Promise<SuccessResult> {
  return post<SuccessResult>('/auth/logout').finally(() => {
    markSessionInactive()
  })
}

/** 当前登录用户信息。未登录时后端返回 401。 */
export function fetchMe(): Promise<MemberOut> {
  return get<MemberOut>('/auth/me')
}

/** 注册新账号。注册后不会自动登录，需再调一次登录接口。 */
export function register(payload: RegisterRequest): Promise<MemberOut> {
  return post<MemberOut>('/auth/register', payload)
}

/** 修改当前用户密码。 */
export function changePassword(payload: PasswordChangeRequest): Promise<SuccessResult> {
  return put<SuccessResult>('/auth/password', payload)
}

/**
 * 更新当前用户资料（昵称 / 邮箱 / 手机）。
 *
 * 字段传空串表示清空该字段；账号与状态是管理字段，不可自改。
 */
export function updateProfile(payload: ProfileUpdateRequest): Promise<MemberOut> {
  return put<MemberOut>('/auth/profile', payload)
}

/**
 * 上传当前用户头像。
 *
 * 使用 `multipart/form-data`；字段名固定为 `file`。
 * 后端限制为 png / jpg / gif / webp / bmp，且不超过 2MB。
 */
export function uploadAvatar(file: File): Promise<AvatarResponse> {
  const form = new FormData()
  form.append('file', file)
  return post<AvatarResponse>('/auth/avatar', form)
}

/** 清除当前用户头像。 */
export function deleteAvatar(): Promise<SuccessResult> {
  return del<SuccessResult>('/auth/avatar')
}

/** 头像图片地址（供 `<img src>` 直接使用）。 */
export function avatarUrl(memberId: number): string {
  return `${import.meta.env.VITE_API_BASE || '/api'}/auth/avatar/${memberId}`
}

/** 下发 CSRF Token。 */
export function fetchCsrfToken(): Promise<CsrfResponse> {
  return get<CsrfResponse>('/auth/csrf')
}

/** 公开系统配置（站点名、公告、是否允许注册等）。 */
export function fetchPublicOptions(): Promise<PublicOptionsOut> {
  return get<PublicOptionsOut>('/options')
}
