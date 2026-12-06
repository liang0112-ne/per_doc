<script setup lang="ts">
/**
 * 首页右栏：最近更新 + 统计 + 新建入口。
 *
 * 抽出来单独成组件的原因：右栏是独立的信息区块，与主区的卡片网格
 * 无耦合，单独成组件后页面脚本只需关心「数据 + 模式切换」。
 *
 * 统计口径说明：
 * 后端**没有面向普通用户的统计接口**（`GET /api/admin/stats` 需管理员白名单），
 * 故这里只展示能从公开数据算出的三项：文档总数 / 文档库数 / 分组数。
 */

import type { RecentItem } from '@/composables/useRecentDocuments'
import { formatRelativeTime } from '@/utils/contract'

interface Props {
  /** 最近更新条目。 */
  recentItems: RecentItem[]
  /** 文档总数（已扣根节点）。 */
  totalDocCount: number
  /** 文档库数。 */
  spaceCount: number
  /** 分组数。 */
  groupCount: number
  /** 是否展示「新建文档库」按钮（游客不可建库）。 */
  canCreate: boolean
}

defineProps<Props>()

const emit = defineEmits<{
  (e: 'open-recent', item: RecentItem): void
  (e: 'create'): void
}>()
</script>

<template>
  <aside class="pd-home-aside">
    <div class="pd-card">
      <div class="pd-card-head">最近更新</div>
      <div class="pd-card-body pd-home-recent-body">
        <div v-if="recentItems.length === 0" class="pd-home-aside-empty">暂无更新记录</div>
        <div
          v-for="item in recentItems"
          :key="item.documentId"
          class="pd-home-recent"
          @click="emit('open-recent', item)"
        >
          <div class="pd-home-recent-main">
            <div class="pd-home-recent-title">{{ item.documentName }}</div>
            <div class="pd-home-recent-space">{{ item.spaceName }}</div>
          </div>
          <div class="pd-home-recent-time">{{ formatRelativeTime(item.modifyTime) }}</div>
        </div>
      </div>
    </div>

    <div class="pd-card pd-home-stats">
      <div class="pd-card-head">统计</div>
      <div class="pd-card-body">
        <div class="pd-home-stat">
          <span>文档总数</span>
          <strong>{{ totalDocCount }}</strong>
        </div>
        <div class="pd-home-stat">
          <span>文档库</span>
          <strong>{{ spaceCount }}</strong>
        </div>
        <div class="pd-home-stat">
          <span>分组</span>
          <strong>{{ groupCount }}</strong>
        </div>
      </div>
    </div>

    <el-button v-if="canCreate" class="pd-home-create" type="primary" @click="emit('create')">
      ＋ 新建文档库
    </el-button>
  </aside>
</template>

<style scoped>
.pd-home-aside {
  width: 280px;
  flex-shrink: 0;
}

.pd-home-recent-body {
  padding: 6px 16px 12px;
}

.pd-home-recent {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 0;
  border-bottom: 1px solid var(--pd-border-light);
  cursor: pointer;
}

.pd-home-recent:last-child {
  border-bottom: none;
}

.pd-home-recent-main {
  min-width: 0;
}

.pd-home-recent-title {
  font-size: 13px;
  font-weight: 500;
  color: var(--pd-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pd-home-recent:hover .pd-home-recent-title {
  color: var(--pd-primary);
}

.pd-home-recent-space {
  font-size: 12px;
  color: var(--pd-text-muted);
  margin-top: 2px;
}

.pd-home-recent-time {
  font-size: 12px;
  color: var(--pd-text-muted);
  white-space: nowrap;
}

.pd-home-aside-empty {
  padding: 12px 0;
  font-size: 12px;
  color: var(--pd-text-muted);
}

.pd-home-stats {
  margin-top: 16px;
}

.pd-home-stat {
  display: flex;
  justify-content: space-between;
  font-size: 13px;
  padding: 5px 0;
  color: var(--pd-text-secondary);
}

.pd-home-stat strong {
  color: var(--pd-text);
}

.pd-home-create {
  width: 100%;
  margin-top: 16px;
}

@media (max-width: 1024px) {
  .pd-home-aside {
    width: 100%;
  }
}

/* 窄屏（F16）：统计三项改为并排，避免纵向占满一屏 */
@media (max-width: 768px) {
  .pd-home-aside .pd-home-stats .pd-card-body {
    display: flex;
    gap: 12px;
  }

  .pd-home-stat {
    flex: 1;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    padding: 0;
  }
}
</style>
