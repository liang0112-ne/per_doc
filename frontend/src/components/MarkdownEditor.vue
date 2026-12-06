<script setup lang="ts">
/**
 * Markdown 编辑器组件（F11）。
 *
 * 职责边界：
 * - 只负责「编辑区 + 工具栏 + 选区操作」；
 * - 不取数据、不管路由、不管保存 —— 保存与冲突处理属 F12 的页面层；
 * - 内容通过 `modelValue` 双向绑定，与 Vue 组件约定一致。
 *
 * 扩展插槽（前端规则 §12）：
 * - 工具栏按钮来自 `allToolbars()`，核心组件不硬编码任何扩展项；
 * - 插槽扩展的 `execute(context)` 返回待插入文本，由本组件统一替换选区。
 *
 * 上传逻辑已拆到 `composables/useAttachmentUpload.ts`（含 §6.5.5 约定）。
 */

import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

import EditorToolbar from '@/components/EditorToolbar.vue'
import { useAttachmentUpload } from '@/composables/useAttachmentUpload'
import { useCodeMirror } from '@/composables/useCodeMirror'
import type { EditorContext, ToolbarExtension } from '@/plugins/base'
import type { EditorAction } from '@/utils/editor-actions'

interface Props {
  /** Markdown 源码。 */
  modelValue: string
  /** 是否只读。 */
  readonly?: boolean
  /** 占位提示。 */
  placeholder?: string
  /** 文档库标识（上传附件时必填）。 */
  spaceKey?: string
  /** 文档 id（上传附件时可选，用于把附件挂到文档上）。 */
  documentId?: number
  /** 是否显示上传按钮。 */
  uploadVisible?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  readonly: false,
  placeholder: '在此输入 Markdown 内容…',
  spaceKey: '',
  documentId: undefined,
  uploadVisible: false,
})

const emit = defineEmits<{
  /** 内容变化。 */
  (e: 'update:modelValue', value: string): void
  /** 内容变化（带完整载荷，便于页面层做防抖保存）。 */
  (e: 'change', value: string): void
}>()

/** 编辑器挂载容器。 */
const container = ref<HTMLElement | null>(null)

/** 隐藏的文件选择框。 */
const fileInput = ref<HTMLInputElement | null>(null)

/** 当前选中文本（供工具栏计算动作）。 */
const selection = ref('')

/**
 * 本组件最近一次向上 emit 的内容（用于识别回环）。
 *
 * 用「内容比对」而不是「一次性布尔标记」：布尔标记在提前 return 的分支里
 * 不会复位，会把用户接下来的真实输入误判成回环而吞掉 ——
 * 表现就是「敲了几个字没反应，要再敲一次」。
 * 记录内容则没有这个问题：内容对得上才算回环。
 */
let lastEmitted = ''

const editor = useCodeMirror(container, {
  doc: props.modelValue,
  placeholder: props.placeholder,
  readonly: props.readonly,
  onChange: (value) => {
    // 外部写回产生的内容与最近一次 emit 的内容相同 —— 是回环，直接忽略
    if (value === lastEmitted) {
      return
    }
    lastEmitted = value
    emit('update:modelValue', value)
    emit('change', value)
  },
  onSelectionChange: (text) => {
    selection.value = text
  },
})

/** 附件上传状态（上传逻辑见 useAttachmentUpload）。 */
const upload = useAttachmentUpload({
  spaceKey: () => props.spaceKey,
  documentId: () => props.documentId,
  insert: (text, cursor) => editor.replaceSelection(text, cursor),
  input: () => fileInput.value,
})

/**
 * 外部内容变化时同步进编辑器。
 *
 * ★ 只接受「真正的外部变更」，绝不因为服务端回写了旧内容就覆盖用户输入。
 * 三种情况：
 * 1. 内容与编辑器当前一致 —— 无需处理；
 * 2. 内容是本组件自己 emit 上去的（回环）—— 无需处理；
 * 3. 其余情况（切换文档、恢复历史版本等）—— 才整体替换。
 */
watch(
  () => props.modelValue,
  (value) => {
    if (value === editor.getValue()) {
      return
    }
    // 回环：父组件把本组件刚 emit 的值又传回来，不做任何写入
    if (value === lastEmitted) {
      return
    }
    // 真正的外部变更（切换文档、恢复历史版本等）：整体替换。
    // 替换前先把 lastEmitted 对齐，避免 onChange 把这次替换误判成回环。
    lastEmitted = value
    editor.setValue(value)
  },
)

/** 只读态变化。 */
watch(
  () => props.readonly,
  (value) => {
    editor.setReadonly(value)
  },
)

/** 占位提示变化。 */
watch(
  () => props.placeholder,
  (value) => {
    editor.setPlaceholder(value)
  },
)

/** 执行内置动作。 */
function onAction(action: EditorAction): void {
  const edit = action.compute(selection.value)
  editor.replaceSelection(edit.text, edit.cursor)
}

/**
 * 执行插槽扩展。
 *
 * 扩展返回「插入到编辑器的文本」，此处按选区替换语义处理 ——
 * 与内置动作保持一致的行为，扩展作者无需关心编辑器实现。
 */
async function onExtension(extension: ToolbarExtension): Promise<void> {
  const context: EditorContext = {
    content: editor.getValue(),
    selection: selection.value,
    insert: (text: string) => {
      editor.replaceSelection(text)
    },
    documentId: props.documentId,
  }
  try {
    const text = await extension.execute(context)
    if (typeof text === 'string' && text.length > 0) {
      editor.replaceSelection(text)
    }
  } catch {
    ElMessage.error(`「${extension.tooltip}」执行失败`)
  }
}
</script>

<template>
  <div class="pd-editor">
    <EditorToolbar
      :selection="selection"
      :disabled="props.readonly"
      :upload-visible="props.uploadVisible"
      :uploading="upload.uploading.value"
      @action="onAction"
      @extension="onExtension"
      @upload="upload.pick"
    />

    <div ref="container" class="pd-editor-body" />

    <!-- 隐藏的文件选择框：上传按钮触发它，避免动态创建 input -->
    <input
      ref="fileInput"
      type="file"
      class="pd-editor-file-input"
      accept="image/*,.pdf,.txt,.md,.zip"
      @change="upload.onFileChange"
    >

    <div v-if="upload.uploading.value" class="pd-editor-progress">
      上传中 {{ upload.percent.value }}%
    </div>
  </div>
</template>

<style scoped>
.pd-editor {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background: var(--pd-bg-card);
}

.pd-editor-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.pd-editor-body :deep(.cm-editor) {
  height: 100%;
  font-size: 14px;
}

.pd-editor-body :deep(.cm-editor.cm-focused) {
  outline: none;
}

.pd-editor-body :deep(.cm-scroller) {
  font-family: 'Cascadia Code', Consolas, 'Courier New', monospace;
  line-height: 1.7;
}

.pd-editor-body :deep(.cm-gutters) {
  background: var(--pd-bg-card);
  border-right: 1px solid var(--pd-border-light);
  color: var(--pd-text-muted);
}

.pd-editor-body :deep(.cm-activeLine) {
  background: var(--pd-bg);
}

.pd-editor-body :deep(.cm-activeLineGutter) {
  background: var(--pd-bg);
}

.pd-editor-progress {
  padding: 4px 12px;
  font-size: 12px;
  color: var(--pd-text-secondary);
  background: var(--pd-primary-light);
  border-top: 1px solid var(--pd-border);
}

.pd-editor-file-input {
  display: none;
}
</style>
