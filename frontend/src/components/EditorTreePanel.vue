<script setup lang="ts">
/**
 * 编辑页的文档树面板。
 *
 * 从 `EditorView.vue` 拆出来的原因（前端规则 §13）：
 * 编辑页在「桌面侧栏」与「移动端抽屉」两处都要渲染同一棵树，
 * 每次都写一遍完整的 `DocTree` 绑定（7 个 props + 4 个事件）会让
 * 页面文件逼近 300 行上限，且两处绑定容易改漏一处。
 *
 * 本组件只负责「把树渲染出来」，不含任何业务逻辑；
 * 新建 / 删除 / 移动的事件原样向上抛给页面层处理。
 */

import DocTree from '@/components/DocTree.vue'
import type { TreeNodeOut } from '@/api/types'

interface Props {
  /** 树节点列表（已剥离根节点）。 */
  nodes: TreeNodeOut[]
  /** 当前选中节点 id。 */
  activeId: number
  /** 有未保存修改的节点 id（0 表示没有脏节点）。 */
  dirtyId?: number
  /**
   * 是否允许写操作（新建 / 重命名 / 删除）。
   *
   * per_doc 是两级身份：管理员可写，普通用户只读。
   * 只读用户不应看到写入口 —— 隐藏比置灰更好，
   * 避免给出「点了没反应」的预期落差。
   */
  canWrite?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  dirtyId: 0,
  canWrite: false,
})

const emit = defineEmits<{
  (e: 'select', id: number): void
  (e: 'create', payload: { parentId: number }): void
  (e: 'move', payload: { id: number; parentId: number; order: number | null }): void
  (e: 'rename', payload: { id: number; name: string }): void
  (e: 'remove', payload: { id: number; name: string; descendants: number }): void
}>()
</script>

<template>
  <DocTree
    :nodes="props.nodes"
    :active-id="props.activeId"
    :dirty-id="props.dirtyId"
    :can-write="props.canWrite"
    @select="emit('select', $event)"
    @create="emit('create', $event)"
    @move="emit('move', $event)"
    @rename="emit('rename', $event)"
    @remove="emit('remove', $event)"
  />
</template>
