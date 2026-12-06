/**
 * Axios 实例与拦截器 —— 前端 HTTP 唯一出口（前端规则 §4.1）。
 *
 * 组件禁止直接 import axios，一律从本模块导入 `http`。
 *
 * 三条核心职责：
 * 1. 写操作自动携带 CSRF Token（§6.5.4 陷阱一）；
 * 2. 响应统一解包 `data`，错误统一转成 `ApiError`；
 * 3. 401 跳登录页并带 redirect 参数。
 */

import axios, {
  AxiosError,
  type AxiosInstance,
  type AxiosRequestConfig,
  type InternalAxiosRequestConfig,
} from 'axios'
import { ElMessage } from 'element-plus'

import type { ApiErrorBody } from './types'

/** CSRF Token 的本地存储键。 */
export const CSRF_TOKEN_KEY = 'per_doc_csrf_token'

/** 请求头名称，与后端 `settings.csrf_header_name` 一致。 */
export const CSRF_HEADER_NAME = 'X-CSRF-Token'

/** 重放请求的标记头：避免 CSRF 自动重试陷入死循环。 */
const CSRF_RETRY_FLAG = 'X-PerDoc-Csrf-Retried'

/** 写操作方法集合：这些方法需要携带 CSRF Token。 */
const WRITE_METHODS = new Set(['post', 'put', 'patch', 'delete'])

/**
 * CSRF Token 的存储抽象。
 *
 * 浏览器用 localStorage（跨刷新保留）；Node 环境下（自测脚本）无 localStorage，
 * 退化为内存 Map，保证同一套 API 层在浏览器与脚本中都能跑。
 */
const memoryStore = new Map<string, string>()

/** 判断是否处于浏览器环境。 */
function hasLocalStorage(): boolean {
  return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined'
}

/** 读取本地缓存的 CSRF Token。 */
export function getCsrfToken(): string {
  return hasLocalStorage()
    ? (window.localStorage.getItem(CSRF_TOKEN_KEY) ?? '')
    : (memoryStore.get(CSRF_TOKEN_KEY) ?? '')
}

/** 写入本地缓存的 CSRF Token。 */
export function setCsrfToken(token: string): void {
  if (hasLocalStorage()) {
    window.localStorage.setItem(CSRF_TOKEN_KEY, token)
  } else {
    memoryStore.set(CSRF_TOKEN_KEY, token)
  }
}

/** 清除本地缓存的 CSRF Token。 */
export function clearCsrfToken(): void {
  if (hasLocalStorage()) {
    window.localStorage.removeItem(CSRF_TOKEN_KEY)
  } else {
    memoryStore.delete(CSRF_TOKEN_KEY)
  }
}

/**
 * 接口基础路径。
 *
 * 浏览器默认走相对路径 `/api`（由 Vite 代理或反向代理承载）；
 * Node 自测脚本需注入绝对地址，故提供运行时覆盖入口。
 */
function resolveBaseUrl(): string {
  const configured = import.meta.env?.VITE_API_BASE
  return configured || '/api'
}

/** Axios 实例。 */
export const http: AxiosInstance = axios.create({
  baseURL: resolveBaseUrl(),
  withCredentials: true,
  timeout: 30000,
})

/**
 * 覆盖接口基础路径。
 *
 * 仅供 Node 自测脚本使用（浏览器环境走 Vite 代理，无需覆盖）。
 */
export function setApiBase(baseUrl: string): void {
  http.defaults.baseURL = baseUrl
}

/**
 * 业务错误：把后端 `{ code, message, detail }` 结构转成可判断的异常。
 *
 * 组件用 `error instanceof ApiError` 区分业务错误与网络错误。
 */
export class ApiError extends Error {
  /** 后端业务码 */
  readonly code: number
  /** 附加信息：可能是 null、字符串、对象或数组（422 校验错误） */
  readonly detail: unknown
  /** HTTP 状态码 */
  readonly status: number

  constructor(status: number, body: ApiErrorBody) {
    super(body.message)
    this.name = 'ApiError'
    this.status = status
    this.code = body.code
    this.detail = body.detail
  }

  /** 是否为「乐观锁冲突」，前端据此提示「内容已被其他会话修改」。 */
  get isConflict(): boolean {
    return this.status === 409
  }

  /** 是否为 CSRF 校验失败（会话已变，需要刷新 Token 后重试）。 */
  get isCsrfFailure(): boolean {
    return this.status === 403 && this.message.includes('CSRF')
  }

  /**
   * 是否为「权限不足」（已登录但无操作权限）。
   *
   * 与 CSRF 失败区分开：CSRF 失败重试一次即可恢复，
   * 而权限不足重试多少次都没用 —— 拦截器不应为它发起自动重放。
   */
  get isPermissionDenied(): boolean {
    return this.status === 403 && !this.isCsrfFailure
  }

  /** 是否已由拦截器提示过，避免与调用方重复弹窗。 */
  notified = false
}

http.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const method = (config.method ?? 'get').toLowerCase()
  if (WRITE_METHODS.has(method)) {
    const token = getCsrfToken()
    if (token) {
      config.headers.set(CSRF_HEADER_NAME, token)
    }
  }
  return config
})

/**
 * 401 回调：跳登录页并带上 redirect。
 *
 * 用可注入的钩子而非直接 import router —— api 层不应依赖 router，
 * 且 router 初始化时会 import 页面组件，可能形成循环依赖。
 */
let unauthorizedHandler: (() => void) | null = null

/**
 * 当前是否存在已登录会话。
 *
 * 游客访问公开页面时，`GET /auth/me` 会返回 401。此时不应强制跳登录页 ——
 * 只有「原本已登录、会话中途失效」才需要引导重新登录。
 * 登录 / 登出时由 api 层更新此标记。
 */
let hasActiveSession = false

/** 标记当前存在已登录会话。 */
export function markSessionActive(): void {
  hasActiveSession = true
}

/** 标记会话已结束（登出）。 */
export function markSessionInactive(): void {
  hasActiveSession = false
}

/** 当前是否存在已登录会话。 */
export function isSessionActive(): boolean {
  return hasActiveSession
}

/** 注册 401 处理器（由 router 层在启动时调用）。 */
export function setUnauthorizedHandler(handler: () => void): void {
  unauthorizedHandler = handler
}

/**
 * 重新拉取 CSRF Token 并写入本地缓存。
 *
 * 必须走 `http` 实例而非裸 axios —— 后端的 CSRF Token 存在会话 Cookie 里，
 * 裸请求不带 Cookie 会拿到**匿名** Token，与当前会话不匹配，重试仍然失败。
 *
 * `/auth/csrf` 是公开的 GET 接口，不会返回 403，故不会递归触发重试逻辑。
 *
 * @returns 新 Token；拉取失败时返回空串
 */
async function refreshCsrfToken(): Promise<string> {
  try {
    const result = await get<{ csrf_token: string }>('/auth/csrf')
    const token = result?.csrf_token ?? ''
    if (token) {
      setCsrfToken(token)
    }
    return token
  } catch {
    return ''
  }
}

/** 业务错误是否已由拦截器提示过，避免与调用方重复弹窗。 */

/** 扩展 AxiosError，标记「已提示过」。 */
type NotifiedError = AxiosError<ApiErrorBody>

http.interceptors.response.use(
  (response) => response.data,
  async (error: unknown) => {
    if (!axios.isAxiosError(error)) {
      return Promise.reject(error)
    }

    const axiosError = error as NotifiedError
    const status = axiosError.response?.status ?? 0
    const body = axiosError.response?.data

    // 后端错误体固定为 { code, message, detail }；
    // 非该结构（如网关返回的 HTML 错误页）退化为通用文案
    const apiError = new ApiError(status, {
      code: status * 10,
      message: body?.message ?? axiosError.message ?? '请求失败',
      detail: body?.detail ?? null,
    })

    // CSRF 失败自动重试一次（§6.5.4）：
    // 登录会更换 Token，若前端还拿着登录前的旧 Token，所有写操作都会 403。
    // 这里重新取一次 Token 并重放原请求，重放仍失败才交给调用方。
    const config = axiosError.config
    if (apiError.isCsrfFailure && config && !config.headers.get(CSRF_RETRY_FLAG)) {
      const refreshed = await refreshCsrfToken()
      if (refreshed) {
        config.headers.set(CSRF_RETRY_FLAG, '1')
        config.headers.set(CSRF_HEADER_NAME, refreshed)
        return http.request(config)
      }
    }

    if (status === 401) {
      // 只有「原本已登录、会话中途失效」才跳登录页。
      // 游客访问公开页面（如 /auth/me、后台接口）时的 401 不应打断浏览。
      if (hasActiveSession) {
        markSessionInactive()
        unauthorizedHandler?.()
      }
      return Promise.reject(apiError)
    }

    // 403 / 404 / 409 等由调用方按业务语义处理，拦截器不弹窗
    // 网络错误与 5xx 在此统一提示
    if (status === 0 || status >= 500) {
      apiError.notified = true
      ElMessage.error(apiError.message)
    }

    // 权限不足统一提示一次：普通用户误触写操作时给出明确反馈。
    // CSRF 失败不在此提示 —— 它会自动重放，失败后由调用方处理。
    if (apiError.isPermissionDenied && !apiError.notified) {
      apiError.notified = true
      ElMessage.warning(apiError.message)
    }

    return Promise.reject(apiError)
  },
)

/**
 * 发起请求并返回解包后的数据。
 *
 * 泛型 `T` 即接口的响应体类型，与 `api/types.ts` 中的契约对应。
 *
 * 响应拦截器已把 AxiosResponse 解包成 data，因此这里的返回类型直接是 `T`。
 */
export async function request<T>(config: AxiosRequestConfig): Promise<T> {
  return http.request(config) as Promise<T>
}

/**
 * 查询参数对象。
 *
 * 用 `object` 而非 `Record<string, unknown>`：接口层的参数是具名 interface，
 * 没有索引签名，赋给 `Record<string, unknown>` 会报错。Axios 内部会自行序列化。
 */
export type QueryParams = object

/** GET 请求。 */
export function get<T>(url: string, params?: QueryParams): Promise<T> {
  return request<T>({ method: 'GET', url, params })
}

/** POST 请求。 */
export function post<T>(url: string, data?: unknown, params?: QueryParams): Promise<T> {
  return request<T>({ method: 'POST', url, data, params })
}

/** PUT 请求。 */
export function put<T>(url: string, data?: unknown, params?: QueryParams): Promise<T> {
  return request<T>({ method: 'PUT', url, data, params })
}

/** PATCH 请求。 */
export function patch<T>(url: string, data?: unknown, params?: QueryParams): Promise<T> {
  return request<T>({ method: 'PATCH', url, data, params })
}

/** DELETE 请求。 */
export function del<T>(url: string, params?: QueryParams): Promise<T> {
  return request<T>({ method: 'DELETE', url, params })
}
