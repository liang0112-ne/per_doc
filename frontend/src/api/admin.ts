/**
 * 后台管理接口。
 *
 * 准入说明（§6.5.3）：游客访问后台返回 **401** 而非 403，
 * 前端按 401 统一跳登录页即可，不必单独处理「游客访问后台」。
 */

import { del, get, post, put } from './http'
import type {
  AdminLogOut,
  AdminOptionsOut,
  AdminOptionsUpdate,
  AdminPasswordReset,
  AdminSpaceOut,
  AdminStatsOut,
  AdminUserCreate,
  AdminUserOut,
  AdminUserStatusUpdate,
  PagedResult,
  PluginSnapshot,
  SuccessResult,
} from './types'

/** 后台统计概览。 */
export function fetchStats(): Promise<AdminStatsOut> {
  return get<AdminStatsOut>('/admin/stats')
}

/** 读取全部系统配置。 */
export function fetchOptions(): Promise<AdminOptionsOut> {
  return get<AdminOptionsOut>('/admin/options')
}

/** 修改系统配置。只接受后端声明过的配置键。 */
export function updateOptions(payload: AdminOptionsUpdate): Promise<AdminOptionsOut> {
  return put<AdminOptionsOut>('/admin/options', payload)
}

/** 用户列表查询参数。 */
export interface AdminUserListParams {
  keyword?: string
  page?: number
  page_size?: number
}

/** 分页列出用户。 */
export function listUsers(params?: AdminUserListParams): Promise<PagedResult<AdminUserOut>> {
  return get<PagedResult<AdminUserOut>>('/admin/users', params)
}

/** 后台新建用户。 */
export function createUser(payload: AdminUserCreate): Promise<AdminUserOut> {
  return post<AdminUserOut>('/admin/users', payload)
}

/** 启用 / 禁用用户。 */
export function updateUserStatus(
  memberId: number,
  payload: AdminUserStatusUpdate,
): Promise<AdminUserOut> {
  return put<AdminUserOut>(`/admin/users/${memberId}/status`, payload)
}

/** 重置用户密码。 */
export function resetUserPassword(
  memberId: number,
  payload: AdminPasswordReset,
): Promise<AdminUserOut> {
  return post<AdminUserOut>(`/admin/users/${memberId}/password/reset`, payload)
}

/** 授予 / 撤销管理员资格。 */
export function setUserAdmin(
  memberId: number,
  isAdmin: boolean,
): Promise<AdminUserOut> {
  return put<AdminUserOut>(`/admin/users/${memberId}/admin`, { is_admin: isAdmin })
}

/**
 * 删除用户。
 *
 * 被删用户创建的文档库 / 文档 / 历史版本会改挂到操作者名下，
 * 不会级联删除 —— 账号注销不该连带丢掉整库内容。
 */
export function deleteUser(memberId: number): Promise<SuccessResult> {
  return del<SuccessResult>(`/admin/users/${memberId}`)
}

/** 后台文档库列表查询参数。 */
export interface AdminSpaceListParams {
  keyword?: string
  page?: number
  page_size?: number
}

/** 分页列出全部文档库（管理员可见全部）。 */
export function listAdminSpaces(
  params?: AdminSpaceListParams,
): Promise<PagedResult<AdminSpaceOut>> {
  return get<PagedResult<AdminSpaceOut>>('/admin/spaces', params)
}

/** 删除任意文档库（管理员口径，不要求是创建者）。 */
export function deleteAdminSpace(spaceId: number): Promise<SuccessResult> {
  return del<SuccessResult>(`/admin/spaces/${spaceId}`)
}

/** 操作日志查询参数。 */
export interface AdminLogListParams {
  user_id?: number
  action?: string
  start_time?: string
  end_time?: string
  page?: number
  page_size?: number
}

/** 分页查询操作日志。 */
export function listLogs(params?: AdminLogListParams): Promise<PagedResult<AdminLogOut>> {
  return get<PagedResult<AdminLogOut>>('/admin/logs', params)
}

/**
 * 日志清理请求。
 *
 * 只按时间下界清理，不支持全表清空 —— 日志是审计流水，误删无法恢复。
 */
export interface AdminLogCleanupPayload {
  /** 清理该时间点之前的日志。 */
  before: string
  /** 只统计将被删除的条数，不实际删除。 */
  dry_run?: boolean
}

/** 日志清理结果。 */
export interface AdminLogCleanupOut {
  /** 被删除（或将被删除）的日志条数。 */
  deleted: number
  /** 本次清理的时间下界。 */
  before: string
  /** 是否为试运行。 */
  dry_run: boolean
}

/** 清理指定时间之前的操作日志。 */
export function cleanupLogs(payload: AdminLogCleanupPayload): Promise<AdminLogCleanupOut> {
  return post<AdminLogCleanupOut>('/admin/logs/cleanup', payload)
}

/** 重建全文索引。 */
export function rebuildSearchIndex(): Promise<SuccessResult> {
  return post<SuccessResult>('/admin/search-index/rebuild')
}

/** 插件清单（后端各插槽已注册的插件名）。 */
export function fetchPlugins(): Promise<PluginSnapshot> {
  return get<PluginSnapshot>('/plugins')
}
