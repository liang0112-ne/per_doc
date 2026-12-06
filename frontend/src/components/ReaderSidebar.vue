<script setup lang="ts">
/**
 * 阅读页左侧栏：新建文档按钮 + 文档树。
 *
 * 只负责展示与事件转发，所有数据操作（新建 / 移动 / 删除）由父组件执行。
 */

import DocTree from '@/components/DocTree.vue'
import type { TreeNodeOut } from '@/api/types'

interface Props {
  /** 树节点（已剥离根节点）。 */
  nodes: TreeNodeOut[]
  /** 当前选中节点 id。 */
  activeId?: number
  /** 是否允许拖拽（游客不可）。 */
  draggable?: boolean
  /** 是否加载中。 */
  loading?: boolean
  /**
   * 是否显示写入口（新建文档按钮 + 树节点的写操作）。
   *
   * per_doc 是两级身份：管理员可写，普通用户只读。
   */
  canCreate?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  activeId: 0,
  draggable: true,
  loading: false,
  canCreate: false,
})

const emit = defineEmits<{
  (e: 'select', id: number): void
  (e: 'move', payload: { id: number; parentId: number; order: number | null }): void
  (e: 'create', payload: { parentId: number }): void
  (e: 'rename', payload: { id: number; name: string }): void
  (e: 'remove', payload: { id: number; name: string; descendants: number }): void
}>()

/** 新建顶层文档。 */
function onCreateTop(): void {
  emit('create', { parentId: 0 })
}
</script>

<template>
  <aside class="pd-reader-side">
    <div v-if="canCreate" class="pd-reader-side-actions">
      <el-button type="primary" class="pd-reader-side-create" @click="onCreateTop">
        <el-icon class="pd-reader-side-create-icon"><Plus /></el-icon>
        新建文档
      </el-button>
    </div>

    <div class="pd-reader-side-tree">
      <DocTree
        :nodes="props.nodes"
        :active-id="props.activeId"
        :draggable="props.draggable"
        :can-write="props.canCreate"
        @select="(id) => emit('select', id)"
        @move="(p) => emit('move', p)"
        @create="(p) => emit('create', p)"
        @rename="(p) => emit('rename', p)"
        @remove="(p) => emit('remove', p)"
      />
    </div>
  </aside>
</template>

<style scoped>
.pd-reader-side {
  width: var(--pd-sidebar-width);
  flex-shrink: 0;
  border-right: 1px solid var(--pd-border);
  background: var(--pd-bg-card);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.pd-reader-side-actions {
  padding: 12px 12px 8px;
}

.pd-reader-side-create {
  width: 100%;
  font-size: 13px;
}

.pd-reader-side-create-icon {
  margin-right: 2px;
}

.pd-reader-side-tree {
  flex: 1;
  overflow-y: auto;
  padding: 0 8px 16px;
}

/*
 * 抽屉形态（F16）：抽屉内的侧栏不再需要固定宽度，
 * 高度也由抽屉接管（el-drawer 的 body 已是 flex 容器）。
 */
.pd-reader-side--drawer {
  width: 100%;
  height: 100%;
  border-right: none;
}

.pd-reader-side--drawer .pd-reader-side-tree {
  padding: 0 8px 16px;
}
</style>
