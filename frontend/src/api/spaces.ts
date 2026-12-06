/**
 * 文档库接口。
 *
 * 访问密码流程（§6.5.7）：
 * 游客访问私有库时先查 `checkAccess`，未授权则提交 `submitAccess`，
 * 授权状态写入 HttpOnly Cookie，后续请求自动携带。
 */

import { del, get, post, put } from './http'
import type {
  AccessCheckOut,
  AccessSubmit,
  SpaceBrief,
  SpaceCreate,
  SpaceListOut,
  SpaceOut,
  SpaceTreeOut,
  SpaceUpdate,
  SuccessResult,
} from './types'

/** 文档库列表查询参数。 */
export interface SpaceListParams {
  group_name?: string
  keyword?: string
}

/** 文档库列表。 */
export function listSpaces(params?: SpaceListParams): Promise<SpaceListOut> {
  return get<SpaceListOut>('/spaces', params)
}

/** 创建文档库。 */
export function createSpace(payload: SpaceCreate): Promise<SpaceOut> {
  return post<SpaceOut>('/spaces', payload)
}

/** 文档库详情。 */
export function fetchSpace(key: string): Promise<SpaceOut> {
  return get<SpaceOut>(`/spaces/${encodeURIComponent(key)}`)
}

/** 更新文档库。只传需要修改的字段。 */
export function updateSpace(key: string, payload: SpaceUpdate): Promise<SpaceOut> {
  return put<SpaceOut>(`/spaces/${encodeURIComponent(key)}`, payload)
}

/** 删除文档库（含全部文档）。 */
export function deleteSpace(key: string): Promise<SuccessResult> {
  return del<SuccessResult>(`/spaces/${encodeURIComponent(key)}`)
}

/** 查询访问授权状态。 */
export function checkAccess(key: string): Promise<AccessCheckOut> {
  return get<AccessCheckOut>(`/spaces/${encodeURIComponent(key)}/access`)
}

/** 提交访问密码。 */
export function submitAccess(key: string, payload: AccessSubmit): Promise<AccessCheckOut> {
  return post<AccessCheckOut>(`/spaces/${encodeURIComponent(key)}/access`, payload)
}

/** 读取文档树。 */
export function fetchTree(key: string): Promise<SpaceTreeOut> {
  return get<SpaceTreeOut>(`/spaces/${encodeURIComponent(key)}/tree`)
}

/** 文档库列表项类型（供组件直接引用）。 */
export type { SpaceBrief }
