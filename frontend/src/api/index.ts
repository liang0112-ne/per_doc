/**
 * API 层统一出口。
 *
 * 组件只从本模块导入需要的接口函数，不直接 import 具体文件，
 * 便于后续调整模块划分时调用方不受影响。
 */

export * from './auth'
export * from './spaces'
export * from './documents'
export * from './history'
export * from './search'
export * from './attachments'
export * from './admin'
export * from './agent'
export * from './agentSettings'
export * from './agentSkills'

export {
  ApiError,
  clearCsrfToken,
  getCsrfToken,
  isSessionActive,
  markSessionActive,
  markSessionInactive,
  setApiBase,
  setCsrfToken,
  setUnauthorizedHandler,
  http,
  CSRF_HEADER_NAME,
  CSRF_TOKEN_KEY,
} from './http'

export type * from './types'
