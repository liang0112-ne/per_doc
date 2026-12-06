<script setup lang="ts">
/**
 * 首页主区：文档库卡片网格 + 分类分组。
 *
 * 抽出来单独成组件的原因：主区有独立的加载态 / 错误态 / 空态三套分支，
 * 与右栏（最近更新 + 统计）互不耦合，拆开后首页脚本只负责编排。
 *
 * 组件不取数据，全部由父组件通过 props 传入 —— 这样它也能在
 * 其它页面（如后台的文档库列表）复用。
 */

import SpaceCard from '@/components/SpaceCard.vue'
import type { SpaceBrief } from '@/api'

/** 分组条目。 */
export interface SpaceGroup {
  /** 分组名。 */
  name: string
  /** 该分组下的文档库。 */
  items: SpaceBrief[]
}

interface Props {
  /** 文档库列表。 */
  spaces: SpaceBrief[]
  /** 是否加载中。 */
  loading: boolean
  /** 是否已加载过（用于区分「首次加载」与「刷新」）。 */
  loaded: boolean
  /** 错误信息；为空表示无错误。 */
  error: string
  /** 页面描述文案。 */
  description: string
  /** 分组归类结果。 */
  groups: SpaceGroup[]
  /** 是否展示「新建文档库」按钮。 */
  canCreate: boolean
  /** 是否支持导出（后端导出能力已开启）。 */
  exportEnabled?: boolean
  /** 导出进行中。 */
  exporting?: boolean
  /** 是否允许写操作（管理员可写，普通用户只读）。 */
  canWrite?: boolean
}

const props = defineProps<Props>()

const emit = defineEmits<{
  (e: 'open', identify: string): void
  (e: 'create'): void
  (e: 'retry'): void
  (e: 'export', identify: string, name: string): void
  (e: 'edit', identify: string): void
  (e: 'remove', space: SpaceBrief): void
}>()
</script>

<template>
  <div class="pd-home-main">
    <div class="pd-page-title">全部文档库</div>
    <div class="pd-page-desc">{{ description }}</div>

    <div v-if="loading && !loaded" class="pd-card pd-home-loading">
      <el-skeleton :rows="4" animated />
    </div>

    <el-result v-else-if="error" icon="error" title="加载失败" :sub-title="error">
      <template #extra>
        <el-button type="primary" @click="emit('retry')">重试</el-button>
      </template>
    </el-result>

    <div v-else-if="spaces.length === 0" class="pd-card">
      <div class="pd-home-empty">
        <el-icon class="pd-home-empty-icon"><FolderOpened /></el-icon>
        <div class="pd-home-empty-title">还没有文档库</div>
        <div class="pd-home-empty-desc">
          创建一个文档库，开始录入与整理你的 Markdown 文档。
        </div>
        <el-button v-if="canCreate" type="primary" @click="emit('create')">
          新建文档库
        </el-button>
      </div>
    </div>

    <div v-else class="pd-grid">
      <SpaceCard
        v-for="(space, index) in spaces"
        :key="space.space_id"
        :space="space"
        :index="index"
        :export-enabled="props.exportEnabled"
        :exporting="props.exporting"
        :can-write="props.canWrite ?? false"
        @open="emit('open', $event)"
        @export="(identify, name) => emit('export', identify, name)"
        @edit="(identify) => emit('edit', identify)"
        @remove="(space) => emit('remove', space)"
      />
    </div>

    <template v-if="groups.length > 0">
      <div class="pd-page-title pd-home-group-title">分类分组</div>
      <div class="pd-page-desc">文档库按分组归类，便于快速定位</div>

      <div class="pd-card">
        <div class="pd-card-body">
          <div v-for="group in groups" :key="group.name" class="pd-home-group">
            <div class="pd-home-group-name">{{ group.name }}</div>
            <div class="pd-home-group-items">
              <a
                v-for="space in group.items"
                :key="space.space_id"
                class="pd-home-group-link"
                href="#"
                @click.prevent="emit('open', space.identify)"
              >
                · {{ space.space_name }}
              </a>
            </div>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.pd-home-main {
  flex: 1;
  min-width: 0;
}

.pd-home-loading {
  padding: 20px;
}

.pd-home-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 56px 24px;
  text-align: center;
}

.pd-home-empty-icon {
  font-size: 44px;
  color: var(--pd-text-muted);
}

.pd-home-empty-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--pd-text);
}

.pd-home-empty-desc {
  font-size: 13px;
  color: var(--pd-text-secondary);
  max-width: 380px;
}

.pd-home-group-title {
  margin-top: 36px;
}

.pd-home-group {
  margin-bottom: 16px;
}

.pd-home-group:last-child {
  margin-bottom: 0;
}

.pd-home-group-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--pd-text-secondary);
  margin-bottom: 10px;
}

.pd-home-group-items {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.pd-home-group-link {
  color: var(--pd-text);
  font-size: 13px;
}

.pd-home-group-link:hover {
  color: var(--pd-primary);
}
</style>
