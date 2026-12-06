<script setup lang="ts">
/**
 * 文档树节点（递归组件）。
 *
 * 递归约定（前端规则 §3.3）：
 * - 组件名显式声明为 `DocTreeNode`，便于调试；
 * - 传参保持单向（父 → 子），事件向上冒泡；
 * - 展开态由父组件通过 `expandedIds` 传入，节点自身不持有状态 ——
 *   这样切换文档库时展开态可整体重置。
 *
 * 落点判定（拖拽）：
 * - 指针落在行的上半部分 → `before`（同级插入到该节点之前）
 * - 落在下半部分 → `after`（同级插入到该节点之后）
 * - 落在中间窄带 → `inside`（成为该节点的子节点）
 *
 * 这套判定与常见的文件树交互一致，且落点区域随行高自适应。
 *
 * 重命名（行内编辑）：
 * 点击「重命名」后节点名变成输入框，回车提交、Esc 取消。
 * 用行内编辑而不是弹窗，是为了和「新建」区分开 ——
 * 两者都用弹窗时，用户会分不清当前改的是哪一篇文档。
 *
 * 操作入口：
 * 节点行尾只有一个「⋯」按钮（`DocActionMenu`），点开是
 * 新建子文档 / 重命名 / 删除 三项 —— 不做成 hover 才浮现的图标行。
 * 原因见 `DocActionMenu.vue` 的注释：移动端没有 hover，
 * 悬停式入口在触屏上等于不存在。
 */

import { computed, nextTick, ref } from 'vue'

import DocActionMenu from '@/components/DocActionMenu.vue'
import type { DocMenuCommand } from '@/components/types/doc-menu'
import { useTreeDrag } from '@/composables/useTreeDrag'
import type { TreeNodeOut } from '@/api/types'
import { collectDescendantIds } from '@/utils/contract'
import type { DropPosition } from '@/utils/tree'

defineOptions({ name: 'DocTreeNode' })

interface Props {
  /** 该节点。 */
  node: TreeNodeOut
  /** 当前选中节点 id。 */
  activeId: number
  /**
   * 有未保存修改的节点 id（§5.4 A-3）。
   *
   * 等于本节点 id 时显示脏标记小圆点。
   */
  dirtyId?: number
  /** 已展开的节点 id 集合。 */
  expandedIds: Set<number>
  /** 是否允许拖拽（游客不可拖拽）。 */
  draggable: boolean
  /** 正在被拖拽的节点 id。 */
  draggingId: number
  /** 当前悬停的落点。 */
  dropTargetId: number
  /** 当前落点位置。 */
  dropPosition: DropPosition
  /** 节点所在层级（顶层为 0）。 */
  level?: number
  /**
   * 是否允许写操作（新建子文档 / 重命名 / 删除文档）。
   *
   * per_doc 是两级身份：管理员可写，普通用户只读。
   * 只读用户不应看到写入口 —— 隐藏比置灰更好，避免给出「点了没反应」的预期落差。
   */
  canWrite?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  dirtyId: 0,
  level: 0,
  canWrite: false,
})

const emit = defineEmits<{
  (e: 'select', id: number): void
  (e: 'toggle', id: number): void
  (e: 'drag-start', id: number): void
  (e: 'drag-end'): void
  (e: 'drag-over', payload: { targetId: number; position: DropPosition }): void
  (e: 'drop', payload: { draggedId: number; targetId: number; position: DropPosition }): void
  (e: 'create', payload: { parentId: number }): void
  (e: 'rename', payload: { id: number; name: string }): void
  (e: 'remove', payload: { id: number; name: string; descendants: number }): void
}>()

/** 是否处于行内重命名状态。 */
const isRenaming = ref(false)

/** 行内重命名输入框的绑定值。 */
const renameValue = ref('')

/** 行内重命名输入框的 DOM 引用（用于聚焦与选中）。 */
const renameInputRef = ref<HTMLInputElement | null>(null)

/** 是否有子节点。 */
const hasChildren = computed(() => props.node.children.length > 0)

/** 是否已展开。 */
const isExpanded = computed(() => props.expandedIds.has(props.node.document_id))

/** 是否为当前选中节点。 */
const isActive = computed(() => props.activeId === props.node.document_id)

/** 本节点是否有未保存的修改（脏标记）。 */
const isDirty = computed(() => props.dirtyId === props.node.document_id)

/**
 * 拖拽事件处理（落点判定与起止处理）。
 *
 * 拆到 `useTreeDrag.ts`：这块逻辑与「重命名 / 删除」等管理动作无关，
 * 混在组件里会让组件难以阅读。
 *
 * 注意：拖拽状态（拖拽中 id / 落点目标）仍由父组件持有，
 * 否则鼠标从 A 移到 B 时 A 会残留落点高亮。
 */
const drag = useTreeDrag({
  draggable: props.draggable,
  nodeId: props.node.document_id,
  isRenaming: () => isRenaming.value,
  onStart: (id) => emit('drag-start', id),
  onEnd: () => emit('drag-end'),
  onOver: (payload) => emit('drag-over', payload),
  onDrop: (payload) => emit('drop', payload),
})

/** 是否正在被拖拽。 */
const isDragging = computed(() => props.draggingId === props.node.document_id)

/** 当前是否是落点目标。 */
const isDropTarget = computed(() => props.dropTargetId === props.node.document_id)

/** 落点指示线的位置。 */
const dropLineClass = computed(() => {
  if (!isDropTarget.value) {
    return ''
  }
  return `is-${props.dropPosition}`
})

/**
 * 后代节点数量（含自身）。
 *
 * 用于删除前的确认文案 —— 让用户知道这一删会连带删掉多少篇文档，
 * 而不是只看到一句「其所有子文档也会一并删除」这种模糊提示。
 */
const subtreeSize = computed(() => collectDescendantIds(props.node).length)

/** 切换展开态。 */
function onToggle(): void {
  if (!hasChildren.value) {
    return
  }
  emit('toggle', props.node.document_id)
}

/** 点击行：选中 + 有子节点时同时切换展开。 */
function onRowClick(): void {
  if (isRenaming.value) {
    return
  }
  emit('select', props.node.document_id)
  onToggle()
}

/** 行内新建子文档。 */
function onCreate(): void {
  emit('create', { parentId: props.node.document_id })
}

/**
 * 进入行内重命名。
 *
 * 输入框聚焦后全选，用户直接输入即可覆盖旧名。
 */
async function onRename(): Promise<void> {
  isRenaming.value = true
  renameValue.value = props.node.document_name
  await nextTick()
  renameInputRef.value?.focus()
  renameInputRef.value?.select()
}

/** 取消重命名。 */
function onRenameCancel(): void {
  isRenaming.value = false
  renameValue.value = ''
}

/**
 * 提交重命名。
 *
 * 名称未变时直接取消，不发请求 —— 避免无意义的写操作与版本号自增。
 */
function onRenameSubmit(): void {
  const next = renameValue.value.trim()
  if (!next || next === props.node.document_name) {
    onRenameCancel()
    return
  }
  const id = props.node.document_id
  isRenaming.value = false
  renameValue.value = ''
  emit('rename', { id, name: next })
}

/** 行内删除。 */
function onRemove(): void {
  emit('remove', {
    id: props.node.document_id,
    name: props.node.document_name,
    // 连带删除的后代数，供确认文案使用
    descendants: subtreeSize.value - 1,
  })
}

/**
 * 处理「更多」菜单命令。
 *
 * 菜单项与三个既有动作一一对应，这里只做分发，
 * 具体的上下文补齐（重命名要收名字、删除要数后代）由各动作自己完成。
 */
function onMenuCommand(command: DocMenuCommand): void {
  if (command === 'create') {
    onCreate()
    return
  }
  if (command === 'rename') {
    void onRename()
    return
  }
  onRemove()
}
</script>

<template>
  <div class="pd-tree-node">
    <div
      class="pd-tree-row"
      :class="{ 'is-active': isActive, 'is-dragging': isDragging }"
      :style="{ paddingLeft: `${8 + level * 16}px` }"
      :draggable="draggable && !isRenaming"
      @click="onRowClick"
      @dragstart="drag.onDragStart"
      @dragend="drag.onDragEnd"
      @dragover="drag.onDragOver"
      @drop="drag.onDrop"
    >
      <span
        class="pd-tree-caret"
        :class="{ 'is-open': isExpanded, 'is-leaf': !hasChildren }"
        @click.stop="onToggle"
      >
        <el-icon><CaretRight /></el-icon>
      </span>

      <el-icon class="pd-tree-icon">
        <component :is="hasChildren ? 'Folder' : 'Document'" />
      </el-icon>

      <!-- 行内重命名：输入框替代节点名 -->
      <input
        v-if="isRenaming"
        ref="renameInputRef"
        v-model="renameValue"
        class="pd-tree-rename-input"
        type="text"
        @click.stop
        @keydown.enter.stop="onRenameSubmit"
        @keydown.esc.stop="onRenameCancel"
        @blur="onRenameSubmit"
      >

      <span v-else class="pd-tree-label" :title="node.document_name">
        {{ node.document_name }}
      </span>

      <span v-if="isDirty" class="pd-tree-dirty" title="有未保存的修改" />

      <span v-if="props.canWrite && !isRenaming" class="pd-tree-actions" @click.stop>
        <DocActionMenu @command="onMenuCommand" />
      </span>

      <span v-if="isDropTarget" class="pd-tree-drop-line" :class="dropLineClass" />
    </div>

    <div v-if="hasChildren && isExpanded" class="pd-tree-children">
      <DocTreeNode
        v-for="child in node.children"
        :key="child.document_id"
        :node="child"
        :active-id="activeId"
        :dirty-id="dirtyId"
        :expanded-ids="expandedIds"
        :draggable="draggable"
        :dragging-id="draggingId"
        :drop-target-id="dropTargetId"
        :drop-position="dropPosition"
        :level="level + 1"
        :can-write="canWrite"
        @select="emit('select', $event)"
        @toggle="emit('toggle', $event)"
        @drag-start="emit('drag-start', $event)"
        @drag-end="emit('drag-end')"
        @drag-over="emit('drag-over', $event)"
        @drop="emit('drop', $event)"
        @create="emit('create', $event)"
        @rename="emit('rename', $event)"
        @remove="emit('remove', $event)"
      />
    </div>
  </div>
</template>
