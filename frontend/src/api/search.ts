/**
 * 搜索接口。
 *
 * 全局搜索与库内搜索是同一个接口：用 `space` 参数是否传值区分范围，
 * 响应体的 `scope` 字段回显实际范围（§6.5.3）。
 */

import { get } from './http'
import type { SearchResultOut } from './types'

/** 搜索查询参数。 */
export interface SearchParams {
  /** 关键词，必填 */
  q: string
  /** 限定文档库标识；省略表示搜索全部可见文档库 */
  space?: string
  page?: number
  page_size?: number
}

/** 搜索文档。 */
export function search(params: SearchParams): Promise<SearchResultOut> {
  return get<SearchResultOut>('/search', params)
}
