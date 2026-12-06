/**
 * 编辑页的附件抽屉（§5.4 A-10）。
 *
 * 职责边界：
 * - 只负责「列出当前文档的附件 + 删除」；
 * - 数据从 `@/api` 取，不碰 store 的内部状态；
 * - 上传仍由编辑器的上传按钮负责（`MarkdownEditor`），本组件不重复实现。
 *
 * 为什么需要它：
 * 上传后附件被写进 Markdown 正文（图片引用），但用户很难从正文里
 * 看出「我上传过哪些文件」。把附件显式列出来，用户才知道有哪些附件
 * 属于这篇文档，也才能删掉误传的文件。
 */

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { deleteAttachment, listAttachments } from '@/api'
import type { AttachmentOut } from '@/api/types'

interface Props {
  /** 是否展开。 */
  modelValue: boolean
  /** 文档库标识。 */
  spaceKey: string
  /** 当前文档 id；为 0 时表示不按文档过滤（列出库级附件）。 */
  documentId?: number
}

const props = withDefaults(defineProps<Props>(), {
  documentId: 0,
})

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
}>()

/** 附件列表。 */
const items = ref<AttachmentOut[]>([])

/** 加载中。 */
const loading = ref(false)

/** 是否为空（未加载与加载完成但无数据都算空）。 */
const isEmpty = computed(() => !loading.value && items.value.length === 0)

/** 附件总大小（字节）。 */
const totalSize = computed(() => items.value.reduce((sum, item) => sum + (item.file_size || 0), 0))

/** 把字节数格式化成可读文本。 */
function formatSize(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`
  }
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

/** 附件下载地址：优先用后端给的 http_path，缺失时按 id 兜底拼装。 */
function downloadUrl(item: AttachmentOut): string {
  if (item.http_path) {
    return item.http_path
  }
  return `${import.meta.env.VITE_API_BASE || '/api'}/attachments/${item.attachment_id}/download`
}

/** 拉取附件列表。 */
async function load(): Promise<void> {
  if (!props.spaceKey) {
    items.value = []
    return
  }
  loading.value = true
  try {
    const result = await listAttachments(
      props.spaceKey,
      props.documentId ? { document_id: props.documentId } : undefined,
    )
    items.value = result.items ?? []
  } catch {
    ElMessage.error('附件列表加载失败')
    items.value = []
  } finally {
    loading.value = false
  }
}

/** 删除附件。 */
async function onRemove(item: AttachmentOut): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定要删除附件「${item.file_name}」吗？正文中引用它的图片会失效。`,
      '删除附件',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    // 用户取消
    return
  }

  try {
    await deleteAttachment(item.attachment_id)
    ElMessage.success('附件已删除')
    await load()
  } catch {
    ElMessage.error('删除失败')
  }
}

// 抽屉展开时拉取列表；切换文档时也要重新拉
watch(
  () => [props.modelValue, props.documentId, props.spaceKey],
  ([visible]) => {
    if (visible) {
      void load()
    }
  },
  { immediate: true },
)
</script>

<template>
  <el-drawer
    :model-value="modelValue"
    title="附件"
    size="380px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div class="pd-attachment-list">
      <div v-if="loading" class="pd-attachment-hint">加载中…</div>

      <div v-else-if="isEmpty" class="pd-attachment-hint">
        这篇文档还没有附件。在工具栏点击「上传」即可添加图片或文件。
      </div>

      <ul v-else class="pd-attachment-items">
        <li v-for="item in items" :key="item.attachment_id" class="pd-attachment-item">
          <div class="pd-attachment-main">
            <a
              class="pd-attachment-name"
              :href="downloadUrl(item)"
              target="_blank"
              rel="noopener noreferrer"
              :title="item.file_name"
            >
              {{ item.file_name }}
            </a>
            <span class="pd-attachment-meta">
              {{ item.file_ext || '文件' }} · {{ formatSize(item.file_size || 0) }}
            </span>
          </div>

          <el-button
            class="pd-attachment-delete"
            size="small"
            circle
            type="danger"
            plain
            title="删除附件"
            @click="onRemove(item)"
          >
            <el-icon><Delete /></el-icon>
          </el-button>
        </li>
      </ul>

      <div v-if="items.length > 0" class="pd-attachment-summary">
        共 {{ items.length }} 个附件 · {{ formatSize(totalSize) }}
      </div>
    </div>
  </el-drawer>
</template>

<style scoped>
.pd-attachment-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.pd-attachment-hint {
  color: var(--pd-text-muted);
  font-size: 13px;
  line-height: 1.7;
}

.pd-attachment-items {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.pd-attachment-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
  background: var(--pd-bg-card);
}

.pd-attachment-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.pd-attachment-name {
  font-size: 13px;
  color: var(--pd-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pd-attachment-meta {
  font-size: 12px;
  color: var(--pd-text-muted);
}

.pd-attachment-delete {
  flex-shrink: 0;
}

.pd-attachment-summary {
  font-size: 12px;
  color: var(--pd-text-muted);
  padding-top: 4px;
  border-top: 1px solid var(--pd-border-light);
}
</style>
