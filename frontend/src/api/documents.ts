/**
 * 文档接口（含渲染与导出）。
 *
 * 乐观锁约定（§6.5.3）：
 * `updateDocument` 的 `version` 必填，后端比对不一致时返回 409，
 * 前端需提示「内容已被其他会话修改」并提供加载最新版本的入口。
 */

import { del, get, patch, post, put } from './http'
import type {
  DeleteDocumentResult,
  DocumentCreate,
  DocumentMove,
  DocumentOut,
  DocumentRename,
  DocumentSaveOut,
  DocumentUpdate,
  ExportFormatOut,
  MarkdownPreviewRequest,
  RenderResultOut,
  SuccessResult,
} from './types'

/** 文档列表查询参数。 */
export interface DocumentListParams {
  parent_id?: number
}

/** 新建文档节点。parent_id 传 0 表示顶层。 */
export function createDocument(key: string, payload: DocumentCreate): Promise<DocumentOut> {
  return post<DocumentOut>(`/spaces/${encodeURIComponent(key)}/documents`, payload)
}

/** 列出文档库下的文档节点。 */
export function listDocuments(key: string, params?: DocumentListParams): Promise<DocumentOut[]> {
  return get<DocumentOut[]>(`/spaces/${encodeURIComponent(key)}/documents`, params)
}

/** 读取文档详情（含 Markdown 源码）。 */
export function fetchDocument(key: string, documentId: number): Promise<DocumentOut> {
  return get<DocumentOut>(`/spaces/${encodeURIComponent(key)}/documents/${documentId}`)
}

/** 更新文档内容与名称。version 必填。返回完整文档。 */
export function updateDocument(
  key: string,
  documentId: number,
  payload: DocumentUpdate,
): Promise<DocumentOut> {
  return put<DocumentOut>(`/spaces/${encodeURIComponent(key)}/documents/${documentId}`, payload)
}

/**
 * 更新文档内容与名称（轻量响应）。
 *
 * 只返回 id / 名称 / 版本号 / 修改时间，不含正文与渲染 HTML。
 * 自动保存是高频操作，用它避免每次都把整篇文档传回浏览器
 * （JSON 解析发生在主线程，会卡住用户下一次按键）。
 */
export function updateDocumentLite(
  key: string,
  documentId: number,
  payload: DocumentUpdate,
): Promise<DocumentSaveOut> {
  return put<DocumentSaveOut>(
    `/spaces/${encodeURIComponent(key)}/documents/${documentId}`,
    payload,
    { lite: 'true' },
  )
}

/**
 * 重命名文档（不改内容）。
 *
 * 不携带 version —— 改名是元数据操作，不参与乐观锁竞争。
 * 若强制校验 version，树上改个名字会因客户端缓存的 version 过期而被 409 拒绝。
 *
 * @param key 文档库标识
 * @param documentId 文档 id
 * @param payload 新名称
 */
export function renameDocument(
  key: string,
  documentId: number,
  payload: DocumentRename,
): Promise<DocumentOut> {
  return patch<DocumentOut>(
    `/spaces/${encodeURIComponent(key)}/documents/${documentId}/rename`,
    payload,
  )
}

/** 删除文档（含全部子节点）。 */
export function deleteDocument(key: string, documentId: number): Promise<DeleteDocumentResult> {
  return del<DeleteDocumentResult>(`/spaces/${encodeURIComponent(key)}/documents/${documentId}`)
}

/** 移动文档：换父级或调整同级顺序。 */
export function moveDocument(
  key: string,
  documentId: number,
  payload: DocumentMove,
): Promise<DocumentOut> {
  return post<DocumentOut>(
    `/spaces/${encodeURIComponent(key)}/documents/${documentId}/move`,
    payload,
  )
}

/** 设置节点展开状态（0 收起 / 1 展开 / 2 空目录）。 */
export function setOpenState(
  key: string,
  documentId: number,
  isOpen: number,
): Promise<DocumentOut> {
  return post<DocumentOut>(
    `/spaces/${encodeURIComponent(key)}/documents/${documentId}/open`,
    undefined,
    { is_open: isOpen },
  )
}

/** 重新渲染并发布文档（不递增 version）。 */
export function publishDocument(key: string, documentId: number): Promise<SuccessResult> {
  return post<SuccessResult>(`/spaces/${encodeURIComponent(key)}/documents/${documentId}/publish`)
}

/** Markdown 预览渲染（不落库，无需 CSRF）。 */
export function previewMarkdown(payload: MarkdownPreviewRequest): Promise<RenderResultOut> {
  return post<RenderResultOut>('/render/preview', payload)
}

/**
 * 查询可用的导出格式。
 *
 * 后端 `enable_export` 默认关闭，此时导出接口返回 400。
 * 前端必须先查此接口，`enabled` 为 false 时不显示导出按钮（§6.5.6）。
 */
export function fetchExportFormats(): Promise<ExportFormatOut> {
  return get<ExportFormatOut>('/export/formats')
}

/**
 * 导出为 PDF。
 *
 * 后端返回二进制流而非 JSON，故走原生 `fetch` —— Axios 的响应拦截器
 * 会把响应体解包成 data，这里需要拿到 Blob 才能触发浏览器下载。
 *
 * @param key 文档库标识
 * @param documentId 文档 id；省略时导出整个文档库
 */
export async function exportPdf(key: string, documentId?: number): Promise<Blob> {
  const url = documentId
    ? `/spaces/${encodeURIComponent(key)}/documents/${documentId}/export`
    : `/spaces/${encodeURIComponent(key)}/export`

  const response = await fetch(`${import.meta.env.VITE_API_BASE || '/api'}${url}`, {
    credentials: 'include',
  })

  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { message?: string } | null
    throw new Error(body?.message ?? '导出失败')
  }

  return await response.blob()
}
