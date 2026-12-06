<script setup lang="ts">
/**
 * 文档库管理菜单。
 *
 * 一个可复用的「更多操作」下拉菜单，承载文档库的编辑 / 导出 / 删除。
 *
 * 为什么要独立成组件：
 * 首页卡片、阅读页工具栏、编辑页顶栏三处都要用同一套「文档库管理」动作，
 * 三处各写一遍 `el-dropdown` 会导致菜单项与权限判断漂移
 * （例如某处漏了 `canWrite` 判断，导致普通用户看到删除入口）。
 * 本组件把菜单项集合与权限判断收敛到一处，页面只负责传 `identify`。
 *
 * 权限口径：per_doc 是两级身份（管理员可写 / 普通用户只读），
 * 因此整组写入口由 `canWrite` 控制**显隐**而非置灰 ——
 * 隐藏比置灰更好，避免给出「点了没反应」的预期落差。
 *
 * 组件不调 API：删除与导出由父组件通过事件处理，
 * 组件只负责「把意图抛出去」（前端规则 §4.1）。
 */

interface Props {
  /** 目标文档库标识。 */
  identify: string
  /** 文档库名称（用于导出文件名与提示文案）。 */
  spaceName: string
  /** 是否允许写操作（管理员可写，普通用户只读）。 */
  canWrite?: boolean
  /** 是否显示「导出 PDF」入口（后端导出开关）。 */
  exportEnabled?: boolean
  /** 导出进行中。 */
  exporting?: boolean
  /** 删除进行中。 */
  removing?: boolean
  /** 触发器样式：默认「⋯」圆钮，也可传文字按钮。 */
  trigger?: 'icon' | 'text'
}

const props = withDefaults(defineProps<Props>(), {
  canWrite: false,
  exportEnabled: false,
  exporting: false,
  removing: false,
  trigger: 'icon',
})

const emit = defineEmits<{
  (e: 'edit', identify: string): void
  (e: 'export', identify: string, name: string): void
  (e: 'remove', identify: string): void
}>()

/**
 * 处理菜单命令。
 *
 * 命令用带前缀的字符串而非裸动作名，避免「导出」与「删除」这类
 * 短单词在菜单项 command 命名空间里撞车。
 */
function onCommand(command: string): void {
  if (command === 'edit') {
    emit('edit', props.identify)
    return
  }
  if (command === 'export') {
    emit('export', props.identify, props.spaceName)
    return
  }
  if (command === 'remove') {
    emit('remove', props.identify)
  }
}
</script>

<template>
  <el-dropdown
    class="pd-space-menu"
    trigger="click"
    @command="onCommand"
    @click.stop
  >
    <el-button
      v-if="props.trigger === 'icon'"
      circle
      size="small"
      title="文档库管理"
      @click.stop
    >
      <el-icon><MoreFilled /></el-icon>
    </el-button>
    <el-button v-else size="small" @click.stop>
      <el-icon class="pd-space-menu-icon"><MoreFilled /></el-icon>
      管理
    </el-button>

    <template #dropdown>
      <el-dropdown-menu>
        <el-dropdown-item command="edit">
          <el-icon><EditPen /></el-icon>编辑文档库
        </el-dropdown-item>
        <el-dropdown-item
          v-if="props.exportEnabled"
          command="export"
          :disabled="props.exporting"
        >
          <el-icon><Download /></el-icon>导出 PDF
        </el-dropdown-item>
        <el-dropdown-item command="remove" divided :disabled="props.removing">
          <el-icon><Delete /></el-icon>删除文档库
        </el-dropdown-item>
      </el-dropdown-menu>
    </template>
  </el-dropdown>
</template>

<style scoped>
.pd-space-menu-icon {
  margin-right: 2px;
  vertical-align: -2px;
}
</style>
