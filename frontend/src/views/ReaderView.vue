<script setup lang="ts">
/**
 * 阅读页。
 *
 * 三栏布局：左侧文档树 / 中间正文 / 右侧目录（TOC）。
 *
 * 路由：`/s/:key`（可选 `?doc=<id>` 指定初始文档）。
 *
 * 业务逻辑在 `composables/useReader.ts`，本组件只负责编排与渲染。
 *
 * 契约要点（§6.5）：
 * - 根节点已在 `spaces` store 中剥离（`stripRootNode`），树组件直接消费 `tree`；
 * - 私有库未授权时显示密码遮罩（`PasswordGate`）；
 * - 导出按钮依赖 `GET /export/formats` 的 `enabled`，为 false 时不显示；
 * - 拖拽排序仅登录用户可用（游客拖拽会被后端拒绝）。
 */

import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import DocHistoryDrawer from '@/components/DocHistoryDrawer.vue'
import MobileSidebarDrawer from '@/components/MobileSidebarDrawer.vue'
import PasswordGate from '@/components/PasswordGate.vue'
import ReaderArticle from '@/components/ReaderArticle.vue'
import ReaderSidebar from '@/components/ReaderSidebar.vue'
import ReaderToolbar from '@/components/ReaderToolbar.vue'
import SiteHeader from '@/components/SiteHeader.vue'
import SpaceEditDialog from '@/components/SpaceEditDialog.vue'
import TocPanel from '@/components/TocPanel.vue'
import { useReader } from '@/composables/useReader'
import { useReaderWrite } from '@/composables/useReaderWrite'
import { useResponsive } from '@/composables/useResponsive'
import { useSpaceManagement } from '@/composables/useSpaceManagement'
import { useAuthStore } from '@/stores/auth'
import { useSpacesStore } from '@/stores/spaces'
import type { TocEntry } from '@/utils/markdown'

const route = useRoute()
const router = useRouter()
const spacesStore = useSpacesStore()
const authStore = useAuthStore()

/** 响应式断点（F16）。 */
const responsive = useResponsive()
onUnmounted(() => responsive.stop())

/** 文档库标识（路由参数）。 */
const spaceKey = computed(() => String(route.params.key ?? ''))

/** 初始文档 id（路由查询参数）。 */
const initialDocId = computed(() => Number(route.query.doc ?? 0))

/** 阅读页状态。 */
const reader = useReader(
  (id) => {
    // 同步到地址栏，便于分享与刷新
    void router.replace({ query: { ...route.query, doc: String(id) } })
  },
  () => {
    const { doc, ...rest } = route.query
    void doc
    void router.replace({ query: rest })
  },
)

/** 阅读页的写操作（新建 / 删除 / 移动 / 导出）。 */
const writer = useReaderWrite()

/** 文档库管理（编辑 / 导出 / 删除）。 */
const spaceMgmt = useSpaceManagement(spaceKey)

/** 历史抽屉是否展开。 */
const historyVisible = ref(false)

/** 目录中当前激活项的 id。 */
const activeTocId = ref('')

/** 右侧目录是否展开。 */
const tocVisible = ref(true)

/** 移动端侧栏抽屉是否展开（F16）。 */
const mobileTreeOpen = ref(false)

/** 是否为窄屏（侧栏需抽屉化）。 */
const isMobile = computed(() => responsive.isMobile.value)

/**
 * 是否可拖拽排序。
 *
 * 拖拽是写操作（会改文档的父级与顺序），普通用户只读 —— 拖不动。
 */
const canDrag = computed(() => authStore.canWrite)

/** 树节点选中。 */
function onSelect(id: number): void {
  void reader.openDocument(spaceKey.value, id)
  // 移动端选完文档后收起抽屉，否则抽屉会盖住刚打开的正文
  mobileTreeOpen.value = false
}

/** 提交访问密码。 */
function onPasswordSubmit(password: string): void {
  void reader.submitPassword(spaceKey.value, password)
}

/** 新建文档。 */
function onCreate(payload: { parentId: number }): void {
  if (!authStore.canWrite) {
    // 普通用户只读：不弹登录提示（已登录），而是明确告知无写权限
    ElMessage.warning('只有管理员可以新建文档')
    return
  }
  void writer.createDoc(spaceKey.value, payload.parentId)
}

/** 删除文档。 */
function onRemove(payload: { id: number; name: string; descendants: number }): void {
  void writer.removeDoc(spaceKey.value, payload.id, payload.name, payload.descendants)
}

/**
 * 重命名文档。
 *
 * 改名走专用接口（不校验乐观锁），因此不需要 version 上下文。
 */
function onRename(payload: { id: number; name: string }): void {
  void writer.renameDoc(spaceKey.value, payload.id, payload.name)
}

/** 移动 / 排序文档。 */
function onMove(payload: { id: number; parentId: number; order: number | null }): void {
  void writer.moveDoc(spaceKey.value, payload.id, payload.parentId, payload.order)
}

/** 导出当前文档为 PDF。 */
function onExport(): void {
  void writer.exportCurrent(spaceKey.value, reader.currentDoc.value)
}

/** 跳转到编辑页。 */
function onEdit(): void {
  if (!reader.currentDoc.value) {
    return
  }
  if (!authStore.canWrite) {
    // 普通用户只读，不进编辑态（路由守卫也会拦，这里提前给出反馈）
    ElMessage.warning('只有管理员可以编辑文档')
    return
  }
  void router.push({
    name: 'editor',
    params: { key: spaceKey.value, id: reader.currentDoc.value.document_id },
  })
}

/** 点击目录项：滚动到对应标题。 */
function onTocNavigate(id: string): void {
  activeTocId.value = id
  const target = document.getElementById(id)
  if (target) {
    target.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
}

/** 目录项变化。 */
function onToc(items: TocEntry[]): void {
  reader.toc.value = items
}

/** 打开历史抽屉。 */
function onOpenHistory(): void {
  historyVisible.value = true
}

/**
 * 历史版本恢复成功：重新拉取文档。
 *
 * 恢复会递增文档版本号，因此必须重新拉取文档 ——
 * 否则页面上仍是旧内容与旧版本号，后续编辑会带过期 version 触发 409。
 */
async function onHistoryRestored(): Promise<void> {
  const docId = reader.currentDoc.value?.document_id ?? 0
  if (!docId) {
    return
  }
  await reader.openDocument(spaceKey.value, docId)
}

onMounted(async () => {
  await reader.loadSpace(spaceKey.value, initialDocId.value)
  // 导出能力是可选功能，查一次即可（失败不影响阅读）
  await writer.loadExportCapability()
})

// 切换文档库时重新加载
watch(spaceKey, () => {
  reader.currentDoc.value = null
  reader.activeId.value = 0
  reader.toc.value = []
  void reader.loadSpace(spaceKey.value)
})
</script>

<template>
  <div class="pd-reader">
    <SiteHeader />

    <div class="pd-reader-layout">
      <ReaderSidebar
        v-if="!isMobile"
        :nodes="spacesStore.tree"
        :active-id="reader.activeId.value"
        :draggable="canDrag"
        :can-create="authStore.canWrite"
        @select="onSelect"
        @move="onMove"
        @create="onCreate"
        @rename="onRename"
        @remove="onRemove"
      />

      <div class="pd-reader-main">
        <ReaderToolbar
          :space-name="spacesStore.currentSpace?.space_name ?? ''"
          :document-name="reader.currentDoc.value?.document_name ?? ''"
          :space-key="spaceKey"
          :export-visible="writer.exportEnabled.value"
          :exporting="writer.exporting.value"
          :has-document="reader.currentDoc.value !== null"
          :show-tree-toggle="isMobile"
          :can-edit="authStore.canWrite"
          :can-write="authStore.canWrite"
          :space-exporting="spaceMgmt.writer.exportingKey.value !== ''"
          :space-removing="spaceMgmt.writer.removingKey.value !== ''"
          @toggle-tree="mobileTreeOpen = true"
          @toggle-toc="tocVisible = !tocVisible"
          @export="onExport"
          @edit="onEdit"
          @edit-space="spaceMgmt.openEdit"
          @export-space="spaceMgmt.exportSpace"
          @remove-space="spaceMgmt.removeSpace"
        />

        <div class="pd-reader-content">
          <ReaderArticle
            :document="reader.currentDoc.value"
            :space-key="spaceKey"
            :loading="reader.docLoading.value"
            @toc="onToc"
            @history="onOpenHistory"
          />

          <aside v-if="tocVisible && reader.toc.value.length > 0" class="pd-reader-toc">
            <TocPanel
              :items="reader.toc.value"
              :active-id="activeTocId"
              @navigate="onTocNavigate"
            />
          </aside>
        </div>

        <PasswordGate
          v-if="reader.needPassword.value"
          :space-name="spacesStore.currentSpace?.space_name || '私有文档库'"
          :loading="reader.passwordLoading.value"
          :error="reader.passwordError.value"
          @submit="onPasswordSubmit"
        />
      </div>
    </div>

    <MobileSidebarDrawer v-model="mobileTreeOpen" title="文档目录">
      <ReaderSidebar
        :nodes="spacesStore.tree"
        :active-id="reader.activeId.value"
        :draggable="canDrag"
        :can-create="authStore.canWrite"
        class="pd-reader-side--drawer"
        @select="onSelect"
        @move="onMove"
        @create="onCreate"
        @rename="onRename"
        @remove="onRemove"
      />
    </MobileSidebarDrawer>

    <DocHistoryDrawer
      v-model="historyVisible"
      :space-key="spaceKey"
      :document="reader.currentDoc.value"
      :can-write="authStore.canWrite"
      @restored="onHistoryRestored"
    />

    <SpaceEditDialog
      v-model="spaceMgmt.editVisible.value"
      :identify="spaceKey"
      @saved="spaceMgmt.onSaved"
    />
  </div>
</template>

<style scoped src="./reader-view.css"></style>
