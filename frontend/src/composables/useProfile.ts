/**
 * 个人设置页的业务逻辑 —— 组合式函数（F15）。
 *
 * 消费后端 B4 的 4 个接口：
 * - `GET /auth/me` —— 拉取当前用户资料；
 * - `PUT /auth/password` —— 修改当前用户密码；
 * - `PUT /auth/profile` —— 更新昵称 / 邮箱 / 手机；
 * - `POST /auth/avatar` —— 上传头像。
 *
 * 边界说明：
 * 账号与状态是**管理字段**，用户不可自改 —— 前端不提供入口，
 * 后端 `PUT /auth/profile` 也不接受这两个字段。
 *
 * 与 `stores/auth.ts` 的分工：
 * - auth store 负责「登录态」（当前用户是谁、登录 / 登出）；
 * - 本模块负责「设置页的取数与写操作 + 状态维护」，不弹提示、不管跳转。
 */

import { ref, type Ref } from 'vue'

import {
  changePassword as changePasswordApi,
  fetchMe,
  updateProfile as updateProfileApi,
  uploadAvatar as uploadAvatarApi,
} from '@/api'
import type { MemberOut, PasswordChangeRequest, ProfileUpdateRequest } from '@/api/types'

/** 密码强度规则 —— 与后端 `core/identity.py` 保持一致。 */
export const PASSWORD_MIN_LENGTH = 8
export const PASSWORD_MAX_LENGTH = 64

/** 头像允许的后缀 —— 与后端 `avatar_service.AVATAR_EXTENSIONS` 保持一致。 */
export const AVATAR_EXTENSIONS = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp']

/** 头像大小上限（字节）—— 与后端 `avatar_service.AVATAR_MAX_SIZE` 保持一致。 */
export const AVATAR_MAX_SIZE = 2 * 1024 * 1024

/** 密码强度校验规则列表；空数组表示合格。 */
export function passwordProblems(password: string): string[] {
  const problems: string[] = []
  if (password.length < PASSWORD_MIN_LENGTH) {
    problems.push(`密码长度不能少于 ${PASSWORD_MIN_LENGTH} 位`)
  }
  if (password.length > PASSWORD_MAX_LENGTH) {
    problems.push(`密码长度不能超过 ${PASSWORD_MAX_LENGTH} 位`)
  }
  if (!/[a-zA-Z]/.test(password)) {
    problems.push('密码必须包含字母')
  }
  if (!/\d/.test(password)) {
    problems.push('密码必须包含数字')
  }
  return problems
}

/**
 * 校验头像文件。
 *
 * 前端先拦一道只为提前反馈 —— 真正的判定在后端。
 *
 * @returns 错误描述；null 表示校验通过
 */
export function avatarProblems(file: File): string | null {
  const name = file.name.toLowerCase()
  const extension = name.slice(name.lastIndexOf('.') + 1)
  if (!AVATAR_EXTENSIONS.includes(extension)) {
    return `头像仅支持 ${AVATAR_EXTENSIONS.join('、')} 格式`
  }
  if (file.size === 0) {
    return '上传文件为空'
  }
  if (file.size > AVATAR_MAX_SIZE) {
    return `头像大小超过限制（${AVATAR_MAX_SIZE / 1024 / 1024}MB）`
  }
  return null
}

/** 设置页状态。 */
export interface ProfileState {
  /** 当前用户资料；null 表示尚未取到。 */
  profile: Ref<MemberOut | null>
  /** 资料加载中。 */
  loading: Ref<boolean>
  /** 页面级错误信息（资料加载失败）。 */
  error: Ref<string>
  /** 页面级错误的状态码；0 表示无错误。 */
  errorStatus: Ref<number>
  /** 修改密码的错误信息（与页面级错误分开，避免两者互相覆盖）。 */
  passwordError: Ref<string>
  /** 更新资料的错误信息。 */
  profileError: Ref<string>
  /** 头像上传的错误信息。 */
  avatarError: Ref<string>
  /** 写操作进行中。 */
  busy: Ref<boolean>
  /** 修改密码成功。 */
  changed: Ref<boolean>
  /** 更新资料成功。 */
  profileSaved: Ref<boolean>
  /** 头像上传成功。 */
  avatarUploaded: Ref<boolean>
  /** 拉取当前用户资料。 */
  loadProfile: () => Promise<void>
  /** 修改密码；成功返回 true。 */
  changePassword: (payload: PasswordChangeRequest) => Promise<boolean>
  /** 更新资料；成功返回 true。 */
  updateProfile: (payload: ProfileUpdateRequest) => Promise<boolean>
  /** 上传头像；成功返回 true。 */
  uploadAvatar: (file: File) => Promise<boolean>
}

/** 创建设置页状态。 */
export function useProfile(): ProfileState {
  const profile = ref<MemberOut | null>(null)
  const loading = ref(false)
  const error = ref('')
  const errorStatus = ref(0)
  const passwordError = ref('')
  const profileError = ref('')
  const avatarError = ref('')
  const busy = ref(false)
  const changed = ref(false)
  const profileSaved = ref(false)
  const avatarUploaded = ref(false)

  /** 拉取当前用户资料。 */
  async function loadProfile(): Promise<void> {
    loading.value = true
    error.value = ''
    errorStatus.value = 0
    try {
      profile.value = await fetchMe()
    } catch (err) {
      error.value = err instanceof Error ? err.message : '用户信息加载失败'
      errorStatus.value = (err as { status?: number } | null)?.status ?? 0
      profile.value = null
    } finally {
      loading.value = false
    }
  }

  /**
   * 修改密码。
   *
   * 前端也做一遍强度校验，但那只用于提前反馈 —— 真正的判定在后端。
   * 后端会拒绝「新旧密码相同」，前端同样提前拦下，避免一次无谓请求。
   */
  async function changePassword(payload: PasswordChangeRequest): Promise<boolean> {
    const problems = passwordProblems(payload.new_password)
    if (problems.length > 0) {
      passwordError.value = problems[0]
      return false
    }
    if (payload.new_password !== payload.new_password_confirm) {
      passwordError.value = '两次输入的新密码不一致'
      return false
    }
    if (payload.new_password === payload.old_password) {
      passwordError.value = '新密码不能与原密码相同'
      return false
    }

    busy.value = true
    passwordError.value = ''
    changed.value = false
    try {
      await changePasswordApi(payload)
      changed.value = true
      return true
    } catch (err) {
      passwordError.value = err instanceof Error ? err.message : '修改密码失败'
      return false
    } finally {
      busy.value = false
    }
  }

  /**
   * 更新个人资料（昵称 / 邮箱 / 手机）。
   *
   * 后端返回更新后的用户记录，直接覆盖本地状态 —— 省掉一次重新拉取，
   * 也避免界面短暂显示旧值。
   */
  async function updateProfile(payload: ProfileUpdateRequest): Promise<boolean> {
    busy.value = true
    profileError.value = ''
    profileSaved.value = false
    try {
      profile.value = await updateProfileApi(payload)
      profileSaved.value = true
      return true
    } catch (err) {
      profileError.value = err instanceof Error ? err.message : '资料保存失败'
      return false
    } finally {
      busy.value = false
    }
  }

  /** 上传头像。 */
  async function uploadAvatar(file: File): Promise<boolean> {
    const problem = avatarProblems(file)
    if (problem) {
      avatarError.value = problem
      return false
    }

    busy.value = true
    avatarError.value = ''
    avatarUploaded.value = false
    try {
      const result = await uploadAvatarApi(file)
      if (profile.value) {
        // 后端返回的是可访问地址；补上时间戳避免浏览器缓存旧图
        profile.value = {
          ...profile.value,
          avatar: `${result.avatar}?t=${Date.now()}`,
        }
      }
      avatarUploaded.value = true
      return true
    } catch (err) {
      avatarError.value = err instanceof Error ? err.message : '头像上传失败'
      return false
    } finally {
      busy.value = false
    }
  }

  return {
    profile,
    loading,
    error,
    errorStatus,
    passwordError,
    profileError,
    avatarError,
    busy,
    changed,
    profileSaved,
    avatarUploaded,
    loadProfile,
    changePassword,
    updateProfile,
    uploadAvatar,
  }
}
