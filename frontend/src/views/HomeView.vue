<script setup lang="ts">
/**
 * 文档库首页。
 *
 * 两种模式（由路由参数 `?q=` 切换）：
 * 1. **浏览模式**：左侧卡片网格 + 分类分组，右侧「最近更新」与「统计」；
 * 2. **搜索模式**：渲染全站搜索结果（顶栏搜索框回车跳转到本页并带 `?q=`）。
 *
 * 契约要点：
 * - 根节点计入 `doc_count` / `total` / 搜索命中，展示时统一修正
 *   （§6.5.4 陷阱二，修正函数集中在 `utils/contract.ts`）；
 * - `cover` 字段优先用库级封面，其次站点默认封面（§6.5.10 / §5.4 A-6）。
 *
 * 拆分说明（§5.4 A-7，前端规则 §13）：
 * - 样式抽到 `home-view.css`（`<style scoped src="...">`）；
 * - 搜索逻辑抽到 `composables/useHomeSearch.ts`。
 */

import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { type SpaceBrief, type SearchItemOut } from '@/api'
import HomeAside from '@/components/HomeAside.vue'
import HomeSpaceGrid, { type SpaceGroup } from '@/components/HomeSpaceGrid.vue'
import SearchResultList from '@/components/SearchResultList.vue'
import SiteHeader from '@/components/SiteHeader.vue'
import SpaceCreateDialog from '@/components/SpaceCreateDialog.vue'
import SpaceEditDialog from '@/components/SpaceEditDialog.vue'
import { useHomeSearch } from '@/composables/useHomeSearch'
import { useRecentDocuments, type RecentItem } from '@/composables/useRecentDocuments'
import { useSpaceWrite } from '@/composables/useSpaceWrite'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { useSpacesStore } from '@/stores/spaces'

const route = useRoute()
const router = useRouter()
const spacesStore = useSpacesStore()
const appStore = useAppStore()
const authStore = useAuthStore()
const recent = useRecentDocuments()

/** 新建文档库对话框是否打开。 */
const createDialogVisible = ref(false)

/** 编辑文档库对话框是否打开。 */
const editDialogVisible = ref(false)

/** 待编辑的文档库标识。 */
const editingIdentify = ref('')

/** 搜索状态（逻辑见 useHomeSearch）。 */
const searchState = useHomeSearch(computed(() => route.query.q))

/** 文档库级写操作（删除 / 整库导出）。 */
const spaceWriter = useSpaceWrite()

/** 页面错误信息（列表加载失败）。 */
const listError = ref('')

/** 页面描述文案。 */
const pageDescription = computed(() => {
  if (searchState.isSearchMode.value) {
    return '在全站文档中检索'
  }
  const count = spacesStore.total
  if (count === 0) {
    return '还没有文档库'
  }
  return `共 ${count} 个文档库 · ${spacesStore.totalDocCount} 篇文档`
})

/** 分组列表（按分组名排序）。 */
const groupEntries = computed<SpaceGroup[]>(() =>
  Object.entries(spacesStore.groupedSpaces)
    .map(([name, items]) => ({ name, items }))
    .sort((a, b) => a.name.localeCompare(b.name, 'zh-CN')),
)

/** 打开一个文档库。 */
function openSpace(identify: string): void {
  void router.push({ name: 'reader', params: { key: identify } })
}

/** 打开一篇文档。 */
function openDocument(item: SearchItemOut): void {
  void router.push({
    name: 'reader',
    params: { key: item.space_identify },
    query: { doc: String(item.document_id) },
  })
}

/** 打开最近更新中的一条。 */
function openRecent(item: RecentItem): void {
  void router.push({
    name: 'reader',
    params: { key: item.spaceIdentify },
    query: { doc: String(item.documentId) },
  })
}

/** 新建文档库成功后的处理。 */
function onSpaceCreated(identify: string): void {
  void recent.reload(spacesStore.spaces)
  openSpace(identify)
}

/** 打开编辑对话框。 */
function onEditSpace(identify: string): void {
  editingIdentify.value = identify
  editDialogVisible.value = true
}

/**
 * 删除文档库。
 *
 * 删除是**不可恢复**的操作：库内的文档、历史版本、附件、索引一并清除。
 * 因此确认文案必须把影响面说清楚，并提示不可恢复。
 */
async function onRemoveSpace(space: SpaceBrief): Promise<void> {
  const removed = await spaceWriter.removeSpace(space)
  if (!removed) {
    return
  }
  await reload()
}

/** 文档库编辑成功后的处理。 */
function onSpaceUpdated(): void {
  void recent.reload(spacesStore.spaces)
}

/** 重新加载列表。 */
async function reload(): Promise<void> {
  listError.value = ''
  try {
    await spacesStore.loadSpaces()
    await recent.reload(spacesStore.spaces)
  } catch (error) {
    listError.value = error instanceof Error ? error.message : '文档库列表加载失败'
  }
}

/**
 * 查询后端的导出能力。
 *
 * `enable_export` 关闭时后端导出接口返回 400，因此必须先查
 * `GET /export/formats`，为 false 就不显示入口（§6.5.6）。
 */
async function loadExportCapability(): Promise<void> {
  await spaceWriter.loadExportCapability()
}

/** 导出整库为 PDF。 */
function exportSpace(identify: string, name: string): void {
  void spaceWriter.exportSpace(identify, name)
}

onMounted(async () => {
  if (!spacesStore.loaded) {
    await reload()
  } else {
    await recent.reload(spacesStore.spaces)
  }
  await loadExportCapability()
  if (searchState.isSearchMode.value) {
    await searchState.runSearch()
  }
})
</script>

<template>
  <div class="pd-home">
    <SiteHeader />

    <div class="pd-container pd-home-container">
      <el-alert
        v-if="appStore.siteDescription"
        class="pd-home-notice"
        type="info"
        :closable="false"
        :title="appStore.siteDescription"
      />

      <!-- 搜索模式 -->
      <template v-if="searchState.isSearchMode.value">
        <div class="pd-page-title">搜索「{{ searchState.keyword.value }}」</div>
        <div class="pd-page-desc">在全站可见的文档库中检索</div>

        <div v-if="searchState.searchLoading.value" class="pd-card pd-home-loading">
          <el-skeleton :rows="4" animated />
        </div>

        <el-result
          v-else-if="searchState.searchError.value"
          icon="error"
          title="搜索失败"
          :sub-title="searchState.searchError.value"
        >
          <template #extra>
            <el-button type="primary" @click="searchState.runSearch">重试</el-button>
          </template>
        </el-result>

        <SearchResultList
          v-else-if="searchState.searchResult.value"
          :result="searchState.searchResult.value"
          @open="openDocument"
          @page-change="searchState.changePage"
        />
      </template>

      <!-- 浏览模式 -->
      <template v-else>
        <div class="pd-home-row">
          <HomeSpaceGrid
            :spaces="spacesStore.spaces"
            :loading="spacesStore.loading"
            :loaded="spacesStore.loaded"
            :error="listError"
            :description="pageDescription"
            :groups="groupEntries"
            :can-create="authStore.canWrite"
            :export-enabled="spaceWriter.exportEnabled.value"
            :exporting="spaceWriter.exportingKey.value !== ''"
            :can-write="authStore.canWrite"
            @open="openSpace"
            @create="createDialogVisible = true"
            @retry="reload"
            @export="exportSpace"
            @edit="onEditSpace"
            @remove="onRemoveSpace"
          />

          <HomeAside
            :recent-items="recent.items.value"
            :total-doc-count="spacesStore.totalDocCount"
            :space-count="spacesStore.total"
            :group-count="groupEntries.length"
            :can-create="authStore.canWrite"
            @open-recent="openRecent"
            @create="createDialogVisible = true"
          />
        </div>
      </template>
    </div>

    <SpaceCreateDialog v-model="createDialogVisible" @created="onSpaceCreated" />

    <SpaceEditDialog
      v-model="editDialogVisible"
      :identify="editingIdentify"
      @saved="onSpaceUpdated"
    />
  </div>
</template>

<style scoped src="./home-view.css"></style>
