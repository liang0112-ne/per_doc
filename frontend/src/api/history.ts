/**
 * 历史版本接口。
 *
 * 快照语义（§6 后端 B9）：快照存的是「变更前」的旧内容，
 * 因此恢复某条快照等于回到那次保存之前的状态。
 */

import { del, get, post } from './http'
import type {
  DiffOut,
  DocumentOut,
  HistoryBriefOut,
  HistoryOut,
  PagedResult,
  SuccessResult,
} from './types'

/** 历史版本列表查询参数。 */
export interface HistoryListParams {
  page?: number
  page_size?: number
}

/** 分页列出文档的历史版本。 */
export function listHistory(
  key: string,
  documentId: number,
  params?: HistoryListParams,
): Promise<PagedResult<HistoryBriefOut>> {
  return get<PagedResult<HistoryBriefOut>>(
    `/spaces/${encodeURIComponent(key)}/documents/${documentId}/history`,
    params,
  )
}

/** 读取一条历史版本的详情（含 Markdown 与渲染 HTML）。 */
export function fetchHistory(
  key: string,
  documentId: number,
  historyId: number,
): Promise<HistoryOut> {
  return get<HistoryOut>(
    `/spaces/${encodeURIComponent(key)}/documents/${documentId}/history/${historyId}`,
  )
}

/** 恢复历史版本。返回恢复后的文档（含新的 version）。 */
export function restoreHistory(
  key: string,
  documentId: number,
  historyId: number,
): Promise<DocumentOut> {
  return post<DocumentOut>(
    `/spaces/${encodeURIComponent(key)}/documents/${documentId}/history/${historyId}/restore`,
  )
}

/** 删除一条历史版本。 */
export function deleteHistory(
  key: string,
  documentId: number,
  historyId: number,
): Promise<SuccessResult> {
  return del<SuccessResult>(
    `/spaces/${encodeURIComponent(key)}/documents/${documentId}/history/${historyId}`,
  )
}

/** 版本对比：历史版本 vs 当前内容。 */
export function compareHistory(
  key: string,
  documentId: number,
  historyId: number,
): Promise<DiffOut> {
  return get<DiffOut>(
    `/spaces/${encodeURIComponent(key)}/documents/${documentId}/compare/${historyId}`,
  )
}
