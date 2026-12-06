<script setup lang="ts">
/**
 * 文档管理菜单（树节点用）。
 *
 * 在文档树的节点行上提供「更多」下拉菜单，承载新建子文档 / 重命名 / 删除。
 *
 * 为什么不用行内图标按钮：
 * 1. **移动端没有 hover** —— 树节点的操作按钮若是「悬停才显示」，
 *    触屏用户根本无从发现，也点不出来；
 * 2. **行宽有限** —— 三个图标按钮会把节点名挤到很窄，
 *    收起成一个「⋯」按钮后，节点名有更多展示空间；
 * 3. **误触成本低** —— 删除是不可恢复操作，收进菜单里比裸露在行尾更安全。
 *
 * 因此本组件是树节点上**唯一**的操作入口，
 * 桌面端与移动端行为一致 —— 不依赖 hover，触屏与鼠标通用。
 *
 * 组件不调 API：只把「用户点了哪一项」的意图抛给父组件（前端规则 §4.1）。
 * 父组件负责补齐上下文（重命名要收名字、删除要数后代）再执行真正的写操作。
 */

import type { DocMenuCommand } from '@/components/types/doc-menu'

interface Props {
  /** 是否允许写操作（管理员可写，普通用户只读）。 */
  canWrite?: boolean
  /** 删除进行中。 */
  removing?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  canWrite: false,
  removing: false,
})

const emit = defineEmits<{
  (e: 'command', command: DocMenuCommand): void
}>()

/** 处理菜单命令。 */
function onCommand(command: string): void {
  emit('command', command as DocMenuCommand)
}
</script>

<template>
  <el-dropdown
    class="pd-doc-menu"
    trigger="click"
    @command="onCommand"
    @click.stop
  >
    <el-button circle size="small" text title="文档管理" @click.stop>
      <el-icon><MoreFilled /></el-icon>
    </el-button>

    <template #dropdown>
      <el-dropdown-menu>
        <el-dropdown-item command="create">
          <el-icon><Plus /></el-icon>新建子文档
        </el-dropdown-item>
        <el-dropdown-item command="rename">
          <el-icon><EditPen /></el-icon>重命名
        </el-dropdown-item>
        <el-dropdown-item command="remove" divided :disabled="props.removing">
          <el-icon><Delete /></el-icon>删除文档
        </el-dropdown-item>
      </el-dropdown-menu>
    </template>
  </el-dropdown>
</template>

<style scoped>
.pd-doc-menu :deep(.el-button) {
  color: var(--pd-text-muted);
}

.pd-doc-menu :deep(.el-button:hover) {
  color: var(--pd-primary);
}
</style>
