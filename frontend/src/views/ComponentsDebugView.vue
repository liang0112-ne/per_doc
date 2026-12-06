<script setup lang="ts">
/**
 * 组件自测页（仅开发环境）。
 *
 * 集中展示 F5 的通用组件，便于在浏览器里逐个核对渲染效果与边界数据：
 * 空状态、加载态、错误态、差异对比、页面标题栏。
 *
 * 该页面不注册到路由表中，通过 `/__components` 直接访问（见 router/index.ts）。
 */
import { ref } from 'vue'

import DiffViewer from '@/components/DiffViewer.vue'
import DocTree from '@/components/DocTree.vue'
import EmptyState from '@/components/EmptyState.vue'
import LoadingWrapper from '@/components/LoadingWrapper.vue'
import MarkdownEditor from '@/components/MarkdownEditor.vue'
import MarkdownViewer from '@/components/MarkdownViewer.vue'
import PageHeader from '@/components/PageHeader.vue'
import TocPanel from '@/components/TocPanel.vue'
import type { DiffLineOut } from '@/api'
import type { TocEntry } from '@/utils/markdown'
import {
  EMPTY_LINES,
  INSERT_ONLY_LINES,
  MARKDOWN_SAMPLE,
  MIXED_LINES,
  TREE_NODES,
  type DiffMode,
} from './components-debug-data'

/** 当前演示的差异数据。 */
const diffMode = ref<DiffMode>('mixed')

/** 当前展示的差异行。 */
const currentLines = ref<DiffLineOut[]>(MIXED_LINES)

/** 切换演示数据。 */
function switchMode(mode: DiffMode): void {
  diffMode.value = mode
  currentLines.value =
    mode === 'mixed' ? MIXED_LINES : mode === 'empty' ? EMPTY_LINES : INSERT_ONLY_LINES
}

/** 树当前选中的节点 id。 */
const treeActiveId = ref(4)

/** 树的操作日志（验证事件冒泡）。 */
const treeLog = ref<string[]>([])

/** 记录树的操作事件。 */
function logTreeEvent(text: string): void {
  treeLog.value = [`${new Date().toLocaleTimeString()} ${text}`, ...treeLog.value].slice(0, 8)
}

/** MarkdownViewer 产出的目录。 */
const mdToc = ref<TocEntry[]>([])

/** 按钮点击计数。 */
const actionCount = ref(0)

/** 树演示数据。 */
const treeNodes = TREE_NODES

/** Markdown 演示源码。 */
const markdownSample = MARKDOWN_SAMPLE

/** 目录中激活项。 */
const mdTocActive = ref('')

/** 目录点击。 */
function onMdTocNavigate(id: string): void {
  mdTocActive.value = id
}

/** 编辑器内容。 */
const editorContent = ref('# 编辑器自测\n\n在这里输入 **Markdown**。')

/** 编辑器是否只读。 */
const editorReadonly = ref(false)
</script>

<template>
  <div class="pd-container">
    <PageHeader
      title="通用组件自测"
      description="F5 组件在各种边界数据下的渲染效果"
    >
      <template #extra>
        <el-button @click="actionCount += 1">动作计数：{{ actionCount }}</el-button>
      </template>
    </PageHeader>

    <section class="pd-section">
      <h3 class="pd-section-title">EmptyState</h3>
      <div class="pd-card">
        <EmptyState
          title="还没有文档库"
          description="创建一个文档库，开始录入与整理你的 Markdown 文档。"
          icon="FolderOpened"
          action-text="新建文档库"
          @action="actionCount += 1"
        />
      </div>

      <div class="pd-card" style="margin-top: 12px">
        <EmptyState title="只有标题，没有说明" icon="Search" />
      </div>
    </section>

    <section class="pd-section">
      <h3 class="pd-section-title">LoadingWrapper</h3>
      <div class="pd-card">
        <LoadingWrapper :loading="true" />
      </div>

      <div class="pd-card" style="margin-top: 12px">
        <LoadingWrapper error="文档库不存在" @retry="actionCount += 1" />
      </div>

      <div class="pd-card" style="margin-top: 12px">
        <LoadingWrapper
          empty
          empty-text="没有搜索结果"
          empty-description="换个关键词试试"
          empty-icon="Search"
        />
      </div>

      <div class="pd-card" style="margin-top: 12px">
        <LoadingWrapper>
          <p style="padding: 16px">正常内容区域</p>
        </LoadingWrapper>
      </div>
    </section>

    <section class="pd-section">
      <h3 class="pd-section-title">DiffViewer</h3>
      <el-radio-group
        :model-value="diffMode"
        style="margin-bottom: 12px"
        @change="switchMode($event as DiffMode)"
      >
        <el-radio-button value="mixed">混合差异</el-radio-button>
        <el-radio-button value="empty">完全一致</el-radio-button>
        <el-radio-button value="insert-only">仅新增</el-radio-button>
      </el-radio-group>

      <DiffViewer :lines="currentLines" />

      <h4 class="pd-section-subtitle">紧凑模式（隐藏行号）</h4>
      <DiffViewer :lines="currentLines" compact />
    </section>

    <section class="pd-section">
      <h3 class="pd-section-title">DocTree</h3>
      <div class="pd-card pd-card-pad">
        <DocTree
          :nodes="treeNodes"
          :active-id="treeActiveId"
          draggable
          @select="(id) => { treeActiveId = id; logTreeEvent(`选中 ${id}`) }"
          @move="(p) => logTreeEvent(`移动 ${p.id} → 父级 ${p.parentId} 序号 ${p.order}`)"
          @create="(p) => logTreeEvent(`新建子文档，父级 ${p.parentId}`)"
          @remove="(p) => logTreeEvent(`删除 ${p.name}`)"
        />
      </div>

      <div class="pd-tree-log">
        <div v-for="(line, index) in treeLog" :key="index" class="pd-tree-log-line">{{ line }}</div>
        <div v-if="treeLog.length === 0" class="pd-tree-log-line">（暂无操作）</div>
      </div>

      <h4 class="pd-section-subtitle">空树</h4>
      <div class="pd-card pd-card-pad">
        <DocTree :nodes="[]" empty-text="这个文档库还没有文档" />
      </div>
    </section>

    <section class="pd-section">
      <h3 class="pd-section-title">MarkdownViewer</h3>
      <div class="pd-md-demo">
        <div class="pd-md-demo-body">
          <MarkdownViewer :source="markdownSample" @toc="(toc) => (mdToc = toc)" />
        </div>
        <div class="pd-md-demo-toc">
          <TocPanel :items="mdToc" :active-id="mdTocActive" @navigate="onMdTocNavigate" />
        </div>
      </div>

      <h4 class="pd-section-subtitle">空内容</h4>
      <div class="pd-card pd-card-pad">
        <MarkdownViewer source="" />
      </div>
    </section>

    <section class="pd-section">
      <h3 class="pd-section-title">MarkdownEditor</h3>
      <el-button size="small" @click="editorReadonly = !editorReadonly">
        切换只读：{{ editorReadonly ? '是' : '否' }}
      </el-button>
      <div class="pd-editor-demo">
        <MarkdownEditor v-model="editorContent" :readonly="editorReadonly" />
      </div>
    </section>
  </div>
</template>

<style scoped>
.pd-section {
  margin-bottom: 32px;
}

.pd-section-title {
  font-size: 15px;
  font-weight: 600;
  margin: 0 0 12px;
  color: var(--pd-text);
}

.pd-section-subtitle {
  font-size: 13px;
  font-weight: 600;
  margin: 20px 0 8px;
  color: var(--pd-text-secondary);
}

.pd-card-pad {
  padding: 8px;
}

.pd-tree-log {
  margin-top: 12px;
  padding: 10px 12px;
  background: var(--pd-bg-card);
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
  font-size: 12px;
  color: var(--pd-text-secondary);
  min-height: 40px;
}

.pd-tree-log-line {
  padding: 2px 0;
  font-family: 'SFMono-Regular', Consolas, monospace;
}

.pd-md-demo {
  display: flex;
  gap: 24px;
  padding: 24px;
  background: var(--pd-bg-card);
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
}

.pd-md-demo-body {
  flex: 1;
  min-width: 0;
}

.pd-md-demo-toc {
  width: 200px;
  flex-shrink: 0;
  padding-left: 16px;
  border-left: 1px solid var(--pd-border);
}

.pd-editor-demo {
  margin-top: 12px;
  height: 360px;
  border: 1px solid var(--pd-border);
  border-radius: var(--pd-radius);
  overflow: hidden;
}
</style>
