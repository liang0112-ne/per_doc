<script setup lang="ts">
/**
 * 编辑页（F12）。
 *
 * 三栏布局：左侧文档树 / 中间编辑器 / 右侧实时预览。
 *
 * 路由：`/s/:key/edit/:id`。
 *
 * 职责边界：
 * - 页面只做编排（路由参数 → 状态 → 渲染）；
 * - 业务逻辑在 `composables/useEditor.ts`；
 * - 编辑器与预览分别是 `MarkdownEditor.vue` 与 `MarkdownViewer.vue`，
 *   预览复用阅读页的同一个渲染组件，保证「样式完全一致」。
 */

import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import DocHistoryDrawer from '@/components/DocHistoryDrawer.vue'
import EditorAttachmentDrawer from '@/components/EditorAttachmentDrawer.vue'
import EditorPageBar from '@/components/EditorPageBar.vue'
import EditorPreviewPane from '@/components/EditorPreviewPane.vue'
import EditorStatusBar from '@/components/EditorStatusBar.vue'
import EditorTreePanel from '@/components/EditorTreePanel.vue'
import MarkdownEditor from '@/components/MarkdownEditor.vue'
import MobileSidebarDrawer from '@/components/MobileSidebarDrawer.vue'
import SiteHeader from '@/components/SiteHeader.vue'
import SpaceEditDialog from '@/components/SpaceEditDialog.vue'
import { useEditor } from '@/composables/useEditor'
import { useEditorLayout } from '@/composables/useEditorLayout'
import { useEditorTree } from '@/composables/useEditorTree'
import { useSpaceManagement } from '@/composables/useSpaceManagement'
import { useAuthStore } from '@/stores/auth'
import { useDocumentStore } from '@/stores/document'
import { useSpacesStore } from '@/stores/spaces'

const route = useRoute()
const router = useRouter()
const spacesStore = useSpacesStore()
const documentStore = useDocumentStore()
const authStore = useAuthStore()

/** 文档库标识（路由参数）。 */
const spaceKey = computed(() => String(route.params.key ?? ''))

/** 文档 id（路由参数）。 */
const documentId = computed(() => Number(route.params.id ?? 0))

/** 编辑页状态。 */
const editor = useEditor(spaceKey, onDocumentSaved)

/**
 * 布局状态（预览栏 / 树 / 窄屏切换）。
 *
 * 这里刻意解构成顶层 ref —— 模板里顶层 ref 会自动解包，
 * 而 `layout.xxx` 这种「对象里的 ref」在模板里要写成 `layout.xxx.value`，
 * 可读性差很多。
 */
const {
  responsive,
  isMobile,
  previewVisible,
  treeVisible,
  mobileTreeOpen,
  mobileShowPreview,
  togglePreview,
  toggleTree,
} = useEditorLayout()

/** 文档库管理（编辑 / 导出 / 删除）。 */
const spaceMgmt = useSpaceManagement(spaceKey)

/** 历史抽屉是否展开。 */
const historyVisible = ref(false)

/** 附件抽屉是否展开（§5.4 A-10）。 */
const attachmentVisible = ref(false)

/** 保存状态提示文案。 */
const statusText = computed(() => {
  if (editor.saving.value) {
    return '保存中…'
  }
  if (editor.hasChange.value) {
    return '有未保存的修改'
  }
  if (editor.lastSavedAt.value) {
    return `已保存 ${new Date(editor.lastSavedAt.value).toLocaleTimeString('zh-CN')}`
  }
  return '已保存'
})

/** 字符数。 */
const charCount = computed(() => editor.draft.value.length)

/**
 * 文档保存成功后的回调（§5.4 A-2）。
 *
 * 保存会同时提交「正文」与「文档名」，而树上的节点名就是文档名 ——
 * 保存后不刷新树，左侧会出现「正文已改、名字还是旧的」这种不一致。
 *
 * 因此保存成功后重新拉一次树。
 */
async function onDocumentSaved(): Promise<void> {
  await spacesStore.loadTree(spaceKey.value)
}

/**
 * 删除当前文档后离开编辑页。
 *
 * 文档已经不存在了，编辑器里还留着它的草稿会误导用户 —— 回到阅读页。
 */
function onLeaveCurrent(): void {
  void router.push({ name: 'reader', params: { key: spaceKey.value } })
}

/** 树的交互（新建 / 删除 / 移动 / 选中，§5.4 A-1 与 A-3）。 */
const tree = useEditorTree(
  spaceKey,
  documentId,
  editor.hasChange,
  mobileTreeOpen,
  router,
  onLeaveCurrent,
)

/** 返回阅读页。 */
function onBack(): void {
  void router.push({ name: 'reader', params: { key: spaceKey.value }, query: { doc: documentId.value } })
}

/** 保存。 */
function onSave(): void {
  void editor.save()
}

/** 发布。 */
function onPublish(): void {
  void editor.publish()
}

/** 打开历史抽屉。 */
function onOpenHistory(): void {
  historyVisible.value = true
}

/** 打开附件抽屉。 */
function onOpenAttachments(): void {
  attachmentVisible.value = true
}

/**
 * 历史版本恢复成功：静默刷新编辑器。
 *
 * 恢复会覆盖当前内容并递增版本号 —— 编辑页里若有未保存的草稿，
 * 会被服务端版本直接替换，故需重新拉取以同步正文与版本号。
 */
async function onHistoryRestored(): Promise<void> {
  await editor.refresh()
}

/**
 * 离开页面前的拦截。
 *
 * 路由离开与浏览器关闭/刷新都要拦，避免丢稿。
 */
function onBeforeUnload(event: BeforeUnloadEvent): void {
  if (editor.hasChange.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}

onMounted(async () => {
  await spacesStore.loadTree(spaceKey.value)
  await editor.loadDocument(spaceKey.value, documentId.value)
  tree.activeTreeId.value = documentId.value
  // 整库导出入口依赖后端开关，查一次即可（失败不影响编辑）
  await spaceMgmt.writer.loadExportCapability()
  window.addEventListener('beforeunload', onBeforeUnload)
})

onUnmounted(() => {
  responsive.stop()
  window.removeEventListener('beforeunload', onBeforeUnload)
  documentStore.clearTimers()
})

// 切换文档时重新加载
watch(documentId, async (id) => {
  if (!id) {
    return
  }
  tree.activeTreeId.value = id
  await editor.loadDocument(spaceKey.value, id)
})
</script>

<template>
  <div class="pd-editor-page">
    <SiteHeader />

    <EditorPageBar
      :doc-name="editor.docName.value"
      :saving="editor.saving.value"
      :is-mobile="isMobile"
      :mobile-show-preview="mobileShowPreview"
      :space-key="spaceKey"
      :space-name="spacesStore.currentSpace?.space_name ?? ''"
      :can-write="authStore.canWrite"
      :space-export-enabled="spaceMgmt.writer.exportEnabled.value"
      :space-exporting="spaceMgmt.writer.exportingKey.value !== ''"
      :space-removing="spaceMgmt.writer.removingKey.value !== ''"
      @update:doc-name="editor.updateName($event)"
      @back="onBack"
      @toggle-preview="togglePreview"
      @toggle-tree="toggleTree"
      @open-history="onOpenHistory"
      @open-attachments="onOpenAttachments"
      @publish="onPublish"
      @save="onSave"
      @edit-space="spaceMgmt.openEdit"
      @export-space="spaceMgmt.exportSpace"
      @remove-space="spaceMgmt.removeSpace"
    />

    <div class="pd-editor-page-body">
      <aside v-if="treeVisible && !isMobile" class="pd-editor-page-tree">
        <EditorTreePanel
          :nodes="spacesStore.tree"
          :active-id="tree.activeTreeId.value"
          :dirty-id="tree.dirtyId.value"
          :can-write="authStore.canWrite"
          @select="tree.onSelect"
          @create="tree.onCreate"
          @move="tree.onMove"
          @rename="tree.onRename"
          @remove="tree.onRemove"
        />
      </aside>

      <section
        class="pd-editor-page-editor"
        :class="{ 'is-hidden-mobile': isMobile && mobileShowPreview }"
      >
        <MarkdownEditor
          v-if="editor.currentDoc.value"
          v-model="editor.draft.value"
          :space-key="spaceKey"
          :document-id="documentId"
          upload-visible
        />
        <div v-else class="pd-editor-page-empty">
          {{ editor.loading.value ? '加载中…' : '未选择文档' }}
        </div>
      </section>

      <EditorPreviewPane
        v-if="previewVisible"
        :source="editor.draft.value"
        :document-id="documentId"
        :hidden="isMobile && !mobileShowPreview"
      />
    </div>

    <EditorStatusBar
      :status-text="statusText"
      :version="editor.currentDoc.value?.version ?? 0"
      :dirty="editor.hasChange.value"
      :char-count="charCount"
    />

    <MobileSidebarDrawer v-model="mobileTreeOpen" title="文档目录">
      <EditorTreePanel
        class="pd-editor-page-tree--drawer"
        :nodes="spacesStore.tree"
        :active-id="tree.activeTreeId.value"
        :dirty-id="tree.dirtyId.value"
        :can-write="authStore.canWrite"
        @select="tree.onSelect"
        @create="tree.onCreate"
        @move="tree.onMove"
        @rename="tree.onRename"
        @remove="tree.onRemove"
      />
    </MobileSidebarDrawer>

    <DocHistoryDrawer
      v-model="historyVisible"
      :space-key="spaceKey"
      :document="editor.currentDoc.value"
      can-write
      @restored="onHistoryRestored"
    />

    <EditorAttachmentDrawer
      v-model="attachmentVisible"
      :space-key="spaceKey"
      :document-id="documentId"
    />

    <SpaceEditDialog
      v-model="spaceMgmt.editVisible.value"
      :identify="spaceKey"
      @saved="spaceMgmt.onSaved"
    />
  </div>
</template>

<style scoped src="./editor-view.css"></style>
