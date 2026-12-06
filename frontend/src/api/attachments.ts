/**
 * 附件接口。
 *
 * 上传说明（§6.5.5）：
 * - 使用 `multipart/form-data`，业务字段只能以 Form 形式携带；
 * - `space` 传的是**文档库标识**（字符串），不是数字 id，传错会 404；
 * - `document_id` 可选，为空表示库级附件。
 */

import { del, get, http, post } from './http'
import type { AttachmentOut, SuccessResult, TotalResult } from './types'

/** 上传附件。 */
export function uploadAttachment(
  file: File,
  space: string,
  documentId?: number,
): Promise<AttachmentOut> {
  const form = new FormData()
  form.append('file', file)
  form.append('space', space)
  if (documentId !== undefined) {
    form.append('document_id', String(documentId))
  }
  return post<AttachmentOut>('/attachments', form)
}

/** 上传进度回调。 */
export type UploadProgressHandler = (percent: number) => void

/**
 * 带上传进度的附件上传。
 *
 * 走 `http` 实例而非裸 XHR，是为了复用请求拦截器（自动携带 CSRF Token）
 * 与 `withCredentials`（会话 Cookie），否则私有库的上传会 403。
 * Axios 的 `onUploadProgress` 在浏览器底层同样是 XHR 的 upload 事件。
 *
 * @param file 待上传文件
 * @param space 文档库标识
 * @param documentId 所属文档 id，省略表示库级附件
 * @param onProgress 进度回调，参数为 0–100 的整数
 */
export function uploadAttachmentWithProgress(
  file: File,
  space: string,
  documentId: number | undefined,
  onProgress: UploadProgressHandler,
): Promise<AttachmentOut> {
  const form = new FormData()
  form.append('file', file)
  form.append('space', space)
  if (documentId !== undefined) {
    form.append('document_id', String(documentId))
  }

  return http.post('/attachments', form, {
    onUploadProgress: (event) => {
      if (!event.total) {
        // 分块上传时 total 可能为 0，此时无法计算百分比
        return
      }
      onProgress(Math.min(100, Math.round((event.loaded / event.total) * 100)))
    },
  }) as Promise<AttachmentOut>
}

/** 附件元信息。 */
export function fetchAttachment(attachmentId: number): Promise<AttachmentOut> {
  return get<AttachmentOut>(`/attachments/${attachmentId}`)
}

/** 删除附件及物理文件。 */
export function deleteAttachment(attachmentId: number): Promise<SuccessResult> {
  return del<SuccessResult>(`/attachments/${attachmentId}`)
}

/** 附件列表查询参数。 */
export interface AttachmentListParams {
  /** 按文档过滤；省略表示列出库下全部附件 */
  document_id?: number
}

/** 列出文档库下的附件。 */
export function listAttachments(
  key: string,
  params?: AttachmentListParams,
): Promise<TotalResult<AttachmentOut>> {
  return get<TotalResult<AttachmentOut>>(`/spaces/${encodeURIComponent(key)}/attachments`, params)
}

/**
 * 附件下载地址。
 *
 * `AttachmentOut.http_path` 已是这个路径，但当 http_path 为空时
 * 需要按 id 兜底拼装，故本函数统一产出可直接用于 `<a href>` 的地址。
 */
export function attachmentDownloadUrl(attachmentId: number): string {
  return `${import.meta.env.VITE_API_BASE || '/api'}/attachments/${attachmentId}/download`
}
