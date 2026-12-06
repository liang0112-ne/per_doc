<script setup lang="ts">
/**
 * 阅读页工具栏。
 *
 * 含：面包屑（文档库名 › 文档名）、目录开关、导出按钮、编辑按钮、
 * 文档库管理菜单（编辑 / 导出 / 删除）。
 *
 * 组件不取数据，所有状态由父组件通过 props 传入、动作通过 emit 抛出。
 */

import SpaceMenu from '@/components/SpaceMenu.vue'

interface Props {
  /** 文档库名称。 */
  spaceName: string
  /** 当前文档名；为空表示未选中文档。 */
  documentName: string
  /** 文档库标识（管理菜单用）。 */
  spaceKey: string
  /** 是否显示导出按钮（后端导出开关为 true 时才显示）。 */
  exportVisible?: boolean
  /** 导出中。 */
  exporting?: boolean
  /** 是否已选中文档。 */
  hasDocument?: boolean
  /** 是否显示「目录」开关（窄屏下左侧树改为抽屉时才显示）。 */
  showTreeToggle?: boolean
  /** 是否显示「编辑」按钮（仅管理员可见 —— 普通用户只读）。 */
  canEdit?: boolean
  /** 是否允许写操作（管理员可写，普通用户只读）。 */
  canWrite?: boolean
  /** 整库导出进行中。 */
  spaceExporting?: boolean
  /** 文档库删除进行中。 */
  spaceRemoving?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  exportVisible: false,
  exporting: false,
  hasDocument: false,
  showTreeToggle: false,
  canEdit: false,
  canWrite: false,
  spaceExporting: false,
  spaceRemoving: false,
})

const emit = defineEmits<{
  (e: 'toggle-tree'): void
  (e: 'toggle-toc'): void
  (e: 'export'): void
  (e: 'edit'): void
  (e: 'edit-space', identify: string): void
  (e: 'export-space', identify: string, name: string): void
  (e: 'remove-space', identify: string): void
}>()
</script>

<template>
  <div class="pd-reader-toolbar">
    <div class="pd-reader-toolbar-info">
      <span class="pd-reader-space-name">{{ props.spaceName }}</span>
      <span v-if="props.documentName" class="pd-reader-crumb">› {{ props.documentName }}</span>
    </div>

    <div class="pd-reader-toolbar-actions">
      <el-tooltip v-if="props.showTreeToggle" content="文档目录" placement="bottom">
        <el-button text circle @click="emit('toggle-tree')">
          <el-icon><FolderOpened /></el-icon>
        </el-button>
      </el-tooltip>

      <el-tooltip content="目录" placement="bottom">
        <el-button text circle @click="emit('toggle-toc')">
          <el-icon><Menu /></el-icon>
        </el-button>
      </el-tooltip>

      <el-tooltip v-if="props.exportVisible" content="导出 PDF" placement="bottom">
        <el-button text circle :loading="props.exporting" @click="emit('export')">
          <el-icon><Download /></el-icon>
        </el-button>
      </el-tooltip>

      <el-button
        v-if="props.canEdit"
        type="primary"
        size="small"
        :disabled="!props.hasDocument"
        @click="emit('edit')"
      >
        编辑
      </el-button>

      <SpaceMenu
        v-if="props.canWrite"
        :identify="props.spaceKey"
        :space-name="props.spaceName"
        :can-write="props.canWrite"
        :export-enabled="props.exportVisible"
        :exporting="props.spaceExporting"
        :removing="props.spaceRemoving"
        @edit="(key) => emit('edit-space', key)"
        @export="(key, name) => emit('export-space', key, name)"
        @remove="(key) => emit('remove-space', key)"
      />
    </div>
  </div>
</template>

<style scoped>
.pd-reader-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  height: 44px;
  padding: 0 16px;
  background: var(--pd-bg-card);
  border-bottom: 1px solid var(--pd-border);
  flex-shrink: 0;
}

.pd-reader-toolbar-info {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: 13px;
}

.pd-reader-space-name {
  font-weight: 600;
  color: var(--pd-text);
}

.pd-reader-crumb {
  color: var(--pd-text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pd-reader-toolbar-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

/* 窄屏：面包屑过长时优先压缩它，操作按钮保持可点 */
@media (max-width: 768px) {
  .pd-reader-toolbar {
    gap: 8px;
    padding: 0 10px;
  }

  .pd-reader-toolbar-info {
    flex: 1;
    min-width: 0;
  }
}
</style>
