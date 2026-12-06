<script setup lang="ts">
/**
 * 编辑页顶栏（F16 拆分）。
 *
 * 含：文档名输入 + 一组圆形操作按钮（返回 / 预览 / 目录 / 历史）+ 发布、保存、
 * 文档库管理菜单（编辑 / 导出 / 删除）。
 *
 * 组件不取数据，所有状态由父组件通过 props 传入、动作通过 emit 抛出。
 */

import SpaceMenu from '@/components/SpaceMenu.vue'

interface Props {
  /** 文档名（双向绑定）。 */
  docName: string
  /** 保存中。 */
  saving?: boolean
  /** 是否为窄屏（窄屏下「文档树」按钮改为打开抽屉）。 */
  isMobile?: boolean
  /** 窄屏下是否正在显示预览（用于按钮文案切换）。 */
  mobileShowPreview?: boolean
  /** 文档库标识（管理菜单用）。 */
  spaceKey?: string
  /** 文档库名称（管理菜单用）。 */
  spaceName?: string
  /** 是否允许写操作（管理员可写，普通用户只读）。 */
  canWrite?: boolean
  /** 是否显示「导出 PDF」入口（后端导出开关）。 */
  spaceExportEnabled?: boolean
  /** 整库导出进行中。 */
  spaceExporting?: boolean
  /** 文档库删除进行中。 */
  spaceRemoving?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  saving: false,
  isMobile: false,
  mobileShowPreview: false,
  spaceKey: '',
  spaceName: '',
  canWrite: false,
  spaceExportEnabled: false,
  spaceExporting: false,
  spaceRemoving: false,
})

const emit = defineEmits<{
  (e: 'update:docName', value: string): void
  (e: 'back'): void
  (e: 'toggle-preview'): void
  (e: 'toggle-tree'): void
  (e: 'open-history'): void
  (e: 'open-attachments'): void
  (e: 'publish'): void
  (e: 'save'): void
  (e: 'edit-space', identify: string): void
  (e: 'export-space', identify: string, name: string): void
  (e: 'remove-space', identify: string): void
}>()
</script>

<template>
  <div class="pd-editor-page-bar">
    <el-input
      :model-value="props.docName"
      class="pd-editor-page-name"
      placeholder="文档名称"
      @update:model-value="emit('update:docName', String($event))"
      @change="emit('update:docName', props.docName)"
    />

    <div class="pd-editor-page-actions">
      <el-tooltip content="返回阅读页" placement="bottom">
        <el-button text circle @click="emit('back')">
          <el-icon><ArrowLeft /></el-icon>
        </el-button>
      </el-tooltip>

      <el-tooltip :content="props.mobileShowPreview ? '编辑' : '预览'" placement="bottom">
        <el-button text circle @click="emit('toggle-preview')">
          <el-icon><View /></el-icon>
        </el-button>
      </el-tooltip>

      <el-tooltip v-if="!props.isMobile" content="文档树" placement="bottom">
        <el-button text circle @click="emit('toggle-tree')">
          <el-icon><FolderOpened /></el-icon>
        </el-button>
      </el-tooltip>

      <el-tooltip v-else content="文档目录" placement="bottom">
        <el-button text circle @click="emit('toggle-tree')">
          <el-icon><FolderOpened /></el-icon>
        </el-button>
      </el-tooltip>

      <el-tooltip content="历史版本" placement="bottom">
        <el-button text circle @click="emit('open-history')">
          <el-icon><Clock /></el-icon>
        </el-button>
      </el-tooltip>

      <el-tooltip content="附件" placement="bottom">
        <el-button text circle @click="emit('open-attachments')">
          <el-icon><Paperclip /></el-icon>
        </el-button>
      </el-tooltip>

      <el-button size="small" @click="emit('publish')">发布</el-button>
      <el-button size="small" type="primary" :loading="props.saving" @click="emit('save')">
        保存
      </el-button>

      <SpaceMenu
        v-if="props.canWrite && props.spaceKey"
        :identify="props.spaceKey"
        :space-name="props.spaceName"
        :can-write="props.canWrite"
        :export-enabled="props.spaceExportEnabled"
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
.pd-editor-page-bar {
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

.pd-editor-page-name {
  width: 320px;
}

.pd-editor-page-name :deep(.el-input__wrapper) {
  box-shadow: none;
  padding-left: 0;
}

.pd-editor-page-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

/* 窄屏（F16）：文档名独占一行，操作按钮下移 */
@media (max-width: 768px) {
  .pd-editor-page-bar {
    height: auto;
    flex-wrap: wrap;
    padding: 8px 10px;
    gap: 8px;
  }

  .pd-editor-page-name {
    width: 100%;
    order: -1;
  }
}
</style>
