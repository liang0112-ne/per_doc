<script setup lang="ts">
/**
 * 后台「插件清单」面板（F14 遗留补齐）。
 *
 * 消费后端 `GET /plugins` —— 各扩展插槽已注册的插件名。
 *
 * 用途：自检与运维排查。核心业务不依赖插件清单，
 * 但「换掉渲染器 / 存储后端 / 导出器」这类改动是否生效，
 * 看一眼这个面板比翻日志更快。
 */

import { computed } from 'vue'

import type { PluginSnapshot } from '@/api/types'

interface Props {
  /** 插件清单。 */
  plugins: PluginSnapshot
  /** 加载中。 */
  loading?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
})

/** 插槽 → 插件列表。 */
const slots = computed(() => Object.entries(props.plugins ?? {}))

/** 插槽名的中文说明。 */
const SLOT_LABELS: Record<string, string> = {
  renderer: '渲染器',
  storage: '存储后端',
  exporter: '导出器',
}
</script>

<template>
  <div class="pd-admin-plugins">
    <div v-if="props.loading" class="pd-admin-loading">
      <el-skeleton :rows="2" animated />
    </div>

    <el-alert
      v-else-if="slots.length === 0"
      type="info"
      :closable="false"
      show-icon
      title="没有已注册的插件"
      description="各插槽均使用内置默认实现。"
    />

    <template v-else>
      <div v-for="[slot, names] in slots" :key="slot" class="pd-admin-plugin-row">
        <span class="pd-admin-plugin-slot">{{ SLOT_LABELS[slot] || slot }}</span>
        <div class="pd-admin-plugin-tags">
          <el-tag v-for="name in names" :key="name" size="small" effect="plain">
            {{ name }}
          </el-tag>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.pd-admin-plugins {
  padding: 4px 0;
}

.pd-admin-plugin-row {
  display: flex;
  align-items: baseline;
  gap: 12px;
  padding: 8px 0;
  border-bottom: 1px solid var(--pd-border-light);
}

.pd-admin-plugin-row:last-child {
  border-bottom: none;
}

.pd-admin-plugin-slot {
  flex-shrink: 0;
  width: 80px;
  font-size: 13px;
  color: var(--pd-text-secondary);
}

.pd-admin-plugin-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.pd-admin-loading {
  padding: 12px;
}
</style>
