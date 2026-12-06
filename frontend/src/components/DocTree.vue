<script setup lang="ts">
/**
 * 文档树组件。
 *
 * 职责边界（前端规则 §10）：
 * - 只负责「树的数据 + 交互」，不负责数据获取与写操作；
 * - 数据由父组件通过 `nodes` 传入（默认消费 `spaces` store 的 `tree`）；
 * - 拖拽落点计算后通过 `move` 事件把意图抛给父组件，
 *   由父组件调用后端接口 —— 组件不直接调 API（前端规则 §4.1）。
 *
 * 展开态：
 * - 存本地（`expandedIds`），不写后端。展开/收起是纯 UI 偏好，
 *   写后端会带来无谓的写请求（后端虽有 `is_open` 字段与写接口）。
 *
 * 根节点：
 * - 后端树顶层是「根节点」，前端已用 `stripRootNode` 剥离；
 *   本组件消费到的 `nodes` 均为可见条目。
 */

import { computed, ref, watch } from 'vue'

import DocTreeNode from '@/components/DocTreeNode.vue'
import EmptyState from '@/components/EmptyState.vue'
import type { TreeNodeOut } from '@/api/types'
import { canDrop, computeOrder, findNodePath, type DropPosition } from '@/utils/tree'

interface Props {
  /** 树节点列表（已剥离根节点）。 */
  nodes: TreeNodeOut[]
  /** 当前选中节点 id。 */
  activeId?: number
  /**
   * 有未保存修改的节点 id（§5.4 A-3）。
   *
   * 该节点在树上会显示一个小圆点，提醒用户「这篇还没存」。
   * 传 0 表示没有脏节点。
   */
  dirtyId?: number
  /** 是否允许拖拽（游客不可拖拽）。 */
  draggable?: boolean
  /**
   * 是否允许写操作（新建子文档 / 删除文档）。
   *
   * per_doc 是两级身份：管理员可写，普通用户只读。
   */
  canWrite?: boolean
  /** 空状态文案。 */
  emptyText?: string
}

const props = withDefaults(defineProps<Props>(), {
  activeId: 0,
  dirtyId: 0,
  draggable: true,
  canWrite: false,
  emptyText: '这个文档库还没有文档',
})

const emit = defineEmits<{
  (e: 'select', id: number): void
  (e: 'move', payload: { id: number; parentId: number; order: number | null }): void
  (e: 'create', payload: { parentId: number }): void
  (e: 'rename', payload: { id: number; name: string }): void
  (e: 'remove', payload: { id: number; name: string; descendants: number }): void
}>()
/** 已展开的节点 id 集合。 */
const expandedIds = ref<Set<number>>(new Set())

/** 正在被拖拽的节点 id。 */
const draggingId = ref(0)

/** 当前落点目标节点 id。 */
const dropTargetId = ref(0)

/** 当前落点位置。 */
const dropPosition = ref<DropPosition>('inside')

/** 树是否为空。 */
const isEmpty = computed(() => props.nodes.length === 0)

/**
 * 首次拿到数据时展开顶层节点。
 *
 * 只做一次（`initialized` 标记），否则每次刷新树都会把用户的展开状态打乱。
 */
const initialized = ref(false)

watch(
  () => props.nodes,
  (nodes) => {
    if (initialized.value || nodes.length === 0) {
      return
    }
    initialized.value = true
    expandedIds.value = new Set(nodes.map((node) => node.document_id))
  },
  { immediate: true },
)

/** 节点数据变化后清理已不存在的展开项。 */
watch(
  () => props.nodes,
  (nodes) => {
    const valid = new Set<number>()
    const walk = (list: TreeNodeOut[]) => {
      for (const node of list) {
        valid.add(node.document_id)
        walk(node.children)
      }
    }
    walk(nodes)
    const next = new Set([...expandedIds.value].filter((id) => valid.has(id)))
    if (next.size !== expandedIds.value.size) {
      expandedIds.value = next
    }
  },
)

/** 切换展开态。 */
function onToggle(id: number): void {
  const next = new Set(expandedIds.value)
  if (next.has(id)) {
    next.delete(id)
  } else {
    next.add(id)
  }
  expandedIds.value = next
}

/** 选中节点。 */
function onSelect(id: number): void {
  emit('select', id)
}

/** 拖拽开始。 */
function onDragStart(id: number): void {
  draggingId.value = id
}

/** 拖拽结束：清空落点提示。 */
function onDragEnd(): void {
  draggingId.value = 0
  dropTargetId.value = 0
}

/** 拖拽经过：更新落点提示。 */
function onDragOver(payload: { targetId: number; position: DropPosition }): void {
  dropTargetId.value = payload.targetId
  dropPosition.value = payload.position
}

/**
 * 处理放置。
 *
 * 计算顺序：
 * 1. 合法性校验（成环、拖到自己身上）；
 * 2. 计算目标父级 id；
 * 3. 计算目标同级序号。
 */
function onDrop(payload: {
  draggedId: number
  targetId: number
  position: DropPosition
}): void {
  const { draggedId, targetId, position } = payload

  if (!canDrop(props.nodes, draggedId, targetId, position)) {
    // 成环时后端也会拒绝，这里提前拦截以给出更友好的反馈
    emit('move', {
      id: draggedId,
      parentId: -1,
      order: null,
    })
    onDragEnd()
    return
  }

  const targetPath = findNodePath(props.nodes, targetId)
  if (!targetPath) {
    onDragEnd()
    return
  }

  let parentId: number
  let order: number | null

  if (position === 'inside') {
    // 成为目标节点的子节点，追加到末尾
    parentId = targetId
    order = null
  } else {
    // 同级插入到目标之前 / 之后
    parentId = targetPath.parentId
    order = computeOrder(targetPath.siblings, targetId, position, draggedId)
  }

  emit('move', { id: draggedId, parentId, order })
  onDragEnd()
}

/** 新建子文档。 */
function onCreate(payload: { parentId: number }): void {
  emit('create', payload)
}

/** 重命名文档。 */
function onRename(payload: { id: number; name: string }): void {
  emit('rename', payload)
}

/** 删除文档。 */
function onRemove(payload: { id: number; name: string; descendants: number }): void {
  emit('remove', payload)
}
</script>

<template>
  <div class="pd-tree">
    <div v-if="isEmpty" class="pd-tree-empty">
      <EmptyState :title="emptyText" description="从上方按钮新建第一篇文档" icon="Document" />
    </div>

    <div v-else class="pd-tree-list">
      <DocTreeNode
        v-for="node in nodes"
        :key="node.document_id"
        :node="node"
        :active-id="activeId"
        :dirty-id="dirtyId"
        :expanded-ids="expandedIds"
        :draggable="draggable"
        :dragging-id="draggingId"
        :drop-target-id="dropTargetId"
        :drop-position="dropPosition"
        :can-write="props.canWrite"
        @select="onSelect"
        @toggle="onToggle"
        @drag-start="onDragStart"
        @drag-end="onDragEnd"
        @drag-over="onDragOver"
        @drop="onDrop"
        @create="onCreate"
        @rename="onRename"
        @remove="onRemove"
      />
    </div>
  </div>
</template>
