<script setup lang="ts">
/**
 * 编辑器工具栏。
 *
 * 两类按钮来源，核心组件不硬编码扩展项（前端规则 §12.4）：
 * 1. 内置动作（`utils/editor-actions.ts` 的 `BUILTIN_ACTIONS`）—— 加粗、标题、表格等基础排版；
 * 2. 插槽扩展（`plugins/registry.ts` 的 `allToolbars()`）—— 第三方追加的按钮。
 *
 * 插槽扩展的 `execute(context)` 返回待插入文本，由父组件（MarkdownEditor）
 * 统一执行替换动作；本组件只负责渲染按钮与转发点击。
 *
 * 图标按 Element Plus 图标组件名动态取用 —— `main.ts` 已全量注册，
 * 故此处用 `resolveDynamicComponent` 而非硬编码组件引用。
 */

import { computed, resolveDynamicComponent } from 'vue'

import { allToolbars, registryVersion } from '@/plugins/registry'
import type { ToolbarExtension } from '@/plugins/base'
import { BUILTIN_ACTIONS, type EditorAction } from '@/utils/editor-actions'

interface Props {
  /** 当前选中的文本。 */
  selection?: string
  /** 是否禁用整条工具栏。 */
  disabled?: boolean
  /** 是否显示上传按钮（需文档库标识与文档 id）。 */
  uploadVisible?: boolean
  /** 上传中。 */
  uploading?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  selection: '',
  disabled: false,
  uploadVisible: false,
  uploading: false,
})

const emit = defineEmits<{
  /** 执行内置动作。 */
  (e: 'action', action: EditorAction): void
  /** 执行插槽扩展。 */
  (e: 'extension', extension: ToolbarExtension): void
  /** 上传图片 / 附件。 */
  (e: 'upload'): void
}>()

/**
 * 插槽扩展按钮。
 *
 * 显式依赖 `registryVersion`：注册表是普通 Map，本身不具响应性，
 * 不建立这条依赖链的话，运行期新注册的扩展不会出现在界面上。
 */
const extensions = computed<ToolbarExtension[]>(() => {
  void registryVersion.value
  return allToolbars()
})

/** 按分组归类的内置动作，用于渲染分隔线。 */
const groupedActions = computed<{ group: EditorAction['group']; items: EditorAction[] }[]>(() => {
  const groups: EditorAction['group'][] = ['format', 'block', 'insert']
  return groups
    .map((group) => ({ group, items: BUILTIN_ACTIONS.filter((item) => item.group === group) }))
    .filter((entry) => entry.items.length > 0)
})

/** 组内最后一项之后不插分隔线。 */
function isGroupLast(group: EditorAction['group'], key: string): boolean {
  const entry = groupedActions.value.find((item) => item.group === group)
  if (!entry) {
    return true
  }
  return entry.items[entry.items.length - 1]?.key === key
}
</script>

<template>
  <div class="pd-toolbar">
    <template v-for="entry in groupedActions" :key="entry.group">
      <el-tooltip
        v-for="action in entry.items"
        :key="action.key"
        :content="action.tooltip"
        placement="bottom"
      >
        <button
          type="button"
          class="pd-toolbar-btn"
          :disabled="props.disabled"
          :aria-label="action.tooltip"
          @click="emit('action', action)"
        >
          <el-icon><component :is="resolveDynamicComponent(action.icon)" /></el-icon>
        </button>
      </el-tooltip>
      <span v-if="!isGroupLast(entry.group, entry.items[entry.items.length - 1]?.key ?? '')" class="pd-toolbar-sep" />
    </template>

    <!-- 插槽扩展：第三方追加的按钮，核心组件不感知其具体实现 -->
    <template v-for="ext in extensions" :key="ext.meta.name">
      <span class="pd-toolbar-sep" />
      <el-tooltip :content="ext.tooltip" placement="bottom">
        <button
          type="button"
          class="pd-toolbar-btn"
          :disabled="props.disabled"
          :aria-label="ext.tooltip"
          @click="emit('extension', ext)"
        >
          <el-icon><component :is="resolveDynamicComponent(ext.icon)" /></el-icon>
        </button>
      </el-tooltip>
    </template>

    <span v-if="props.uploadVisible" class="pd-toolbar-sep" />
    <el-tooltip v-if="props.uploadVisible" content="上传图片 / 附件" placement="bottom">
      <button
        type="button"
        class="pd-toolbar-btn"
        :disabled="props.disabled || props.uploading"
        aria-label="上传图片 / 附件"
        @click="emit('upload')"
      >
        <el-icon><component :is="resolveDynamicComponent('Upload')" /></el-icon>
      </button>
    </el-tooltip>
  </div>
</template>

<style scoped>
.pd-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 2px;
  padding: 6px 12px;
  background: var(--pd-bg-card);
  border-bottom: 1px solid var(--pd-border);
  flex-shrink: 0;
}

.pd-toolbar-btn {
  width: 28px;
  height: 28px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: var(--pd-radius-sm);
  background: transparent;
  color: var(--pd-text-secondary);
  cursor: pointer;
  font-size: 14px;
  transition: background 0.15s, color 0.15s;
}

.pd-toolbar-btn:hover:not(:disabled) {
  background: var(--pd-bg);
  color: var(--pd-text);
}

.pd-toolbar-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.pd-toolbar-sep {
  width: 1px;
  height: 16px;
  margin: 0 6px;
  background: var(--pd-border);
}
</style>
