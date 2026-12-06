/**
 * 附件上传（Markdown 编辑器专用）。
 *
 * 拆分原因：上传逻辑含「选文件 → 上传 → 按类型插入 Markdown」的完整分支，
 * 放在 `MarkdownEditor.vue` 里会让组件超过 300 行（前端规则 §13）。
 *
 * 上传约定（§6.5.5）：
 * 上传成功后把 `AttachmentOut.http_path` 写入 Markdown 源码，
 * 图片用 `![]()`、其他附件用 `[]()`，路径直接指向带鉴权的下载接口。
 */

import { ref, type Ref } from 'vue'
import { ElMessage } from 'element-plus'

import { uploadAttachmentWithProgress } from '@/api'
import { insertImage, insertLink } from '@/utils/editor-actions'

/** 可作为图片插入的扩展名（小写，含点）。 */
export const IMAGE_EXTENSIONS = ['.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.bmp']

/** 上传状态。 */
export interface AttachmentUploadState {
  /** 上传中。 */
  uploading: Ref<boolean>
  /** 上传进度（0-100）。 */
  percent: Ref<number>
  /** 触发文件选择。 */
  pick: () => void
  /** 文件选择回调。 */
  onFileChange: (event: Event) => Promise<void>
}

/** 上传所需的上下文。 */
export interface AttachmentUploadContext {
  /** 文档库标识（缺失时无法上传）。 */
  spaceKey: () => string
  /** 文档 id（可选，用于把附件挂到文档上）。 */
  documentId: () => number | undefined
  /** 上传成功后插入文本。 */
  insert: (text: string, cursor: number) => void
  /** 隐藏的文件选择框引用（可能为 null）。 */
  input: () => HTMLInputElement | null
}

/**
 * 创建附件上传状态。
 *
 * 用回调而不是直接传 props 引用，是为了让调用方（编辑器组件）
 * 在 `withDefaults` 之后仍能读取最新的 prop 值。
 */
export function useAttachmentUpload(
  context: AttachmentUploadContext,
): AttachmentUploadState {
  const uploading = ref(false)
  const percent = ref(0)

  /** 触发文件选择。 */
  function pick(): void {
    if (!context.spaceKey()) {
      ElMessage.error('缺少文档库标识，无法上传')
      return
    }
    context.input()?.click()
  }

  /**
   * 文件选择回调。
   *
   * 用组件内的隐藏 input 而非临时创建的元素：input 常驻 DOM，
   * 自动化测试与无障碍场景都能稳定地拿到它。
   */
  async function onFileChange(event: Event): Promise<void> {
    const target = event.target as HTMLInputElement
    const file = target.files?.[0]
    // 重置 value，保证连续选择同一个文件也能再次触发 change
    target.value = ''
    if (!file) {
      return
    }

    uploading.value = true
    percent.value = 0
    try {
      const attachment = await uploadAttachmentWithProgress(
        file,
        context.spaceKey(),
        context.documentId(),
        (value) => {
          percent.value = value
        },
      )
      const url = attachment.http_path ?? ''
      if (!url) {
        ElMessage.error('上传成功但未返回可访问地址')
        return
      }
      const ext = (attachment.file_ext ?? '').toLowerCase()
      const isImage = IMAGE_EXTENSIONS.includes(ext)

      if (isImage) {
        const edit = insertImage(file.name, url)
        context.insert(edit.text, edit.cursor)
      } else {
        const edit = insertLink(file.name, url)
        context.insert(edit.text, edit.cursor)
      }
      ElMessage.success('上传完成')
    } catch {
      ElMessage.error('上传失败')
    } finally {
      uploading.value = false
      percent.value = 0
    }
  }

  return {
    uploading,
    percent,
    pick,
    onFileChange,
  }
}
