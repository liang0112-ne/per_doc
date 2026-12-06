<script setup lang="ts">
/**
 * 阅读页正文区。
 *
 * 含：文档标题、Markdown 正文、底部元信息（最后编辑人 / 时间 / 版本 / 历史入口）。
 *
 * 组件不取数据 —— 文档内容由父组件通过 props 传入，
 * 元信息同理。这样组件可在编辑页预览模式中复用。
 */

import { computed } from 'vue'

import MarkdownViewer from '@/components/MarkdownViewer.vue'
import type { DocumentOut } from '@/api/types'
import type { TocEntry } from '@/utils/markdown'
import { useAppStore } from '@/stores/app'

interface Props {
  /** 当前文档；为空表示未选中任何文档。 */
  document: DocumentOut | null
  /** 所属文档库标识。 */
  spaceKey: string
  /** 是否加载中。 */
  loading?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  loading: false,
})

const emit = defineEmits<{
  (e: 'toc', toc: TocEntry[]): void
  (e: 'history'): void
}>()

/** 是否已有内容。 */
const hasDoc = computed(() => props.document !== null)

/** 最后修改时间（本地化展示）。 */
const modifyText = computed(() => {
  const value = props.document?.modify_time
  if (!value) {
    return '—'
  }
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return '—'
  }
  return date.toLocaleString('zh-CN')
})

/** 最后编辑人昵称；无匹配用户时显示「—」。 */
const modifyName = computed(() => props.document?.modify_name || '—')

/** 站点级默认主题（文档未设置主题时用）。 */
const appStore = useAppStore()

/** 生效的 Markdown 主题：文档级优先，回退到站点级。 */
const markdownTheme = computed(() => props.document?.markdown_theme || appStore.markdownTheme)
</script>

<template>
  <div class="pd-reader-body">
    <div v-if="loading" class="pd-reader-body-loading">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else-if="hasDoc">
      <article class="pd-reader-article">
        <h1 class="pd-reader-title">{{ document?.document_name }}</h1>

        <MarkdownViewer
          :source="document?.markdown ?? ''"
          :document-id="document?.document_id"
          :space-key="props.spaceKey"
          :theme="markdownTheme"
          @toc="(toc) => emit('toc', toc)"
        />
      </article>

      <footer class="pd-reader-footer">
        <span>最后编辑：<strong>{{ modifyName }}</strong></span>
        <span class="pd-reader-footer-dot">·</span>
        <span>最后编辑时间：<strong>{{ modifyText }}</strong></span>
        <span class="pd-reader-footer-dot">·</span>
        <span>版本 {{ document?.version }}</span>
        <span class="pd-reader-footer-dot">·</span>
        <a href="#" class="pd-reader-footer-link" @click.prevent="emit('history')">
          查看历史版本
        </a>
      </footer>
    </template>

    <div v-else class="pd-reader-empty">
      <el-icon class="pd-reader-empty-icon"><Document /></el-icon>
      <div class="pd-reader-empty-title">从左侧选择一个文档</div>
      <div class="pd-reader-empty-desc">或新建一篇文档开始录入内容</div>
    </div>
  </div>
</template>

<style scoped>
.pd-reader-body {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
  padding: 32px 40px 48px;
}

.pd-reader-body-loading {
  max-width: var(--pd-content-max);
  margin: 0 auto;
}

.pd-reader-article {
  max-width: var(--pd-content-max);
  margin: 0 auto;
}

.pd-reader-title {
  font-size: 26px;
  font-weight: 700;
  line-height: 1.35;
  margin: 0 0 20px;
  color: var(--pd-text);
}

.pd-reader-footer {
  max-width: var(--pd-content-max);
  margin: 40px auto 0;
  padding-top: 16px;
  border-top: 1px solid var(--pd-border);
  font-size: 13px;
  color: var(--pd-text-secondary);
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.pd-reader-footer-dot {
  color: var(--pd-text-muted);
}

.pd-reader-footer-link {
  color: var(--pd-primary);
  text-decoration: none;
}

.pd-reader-footer-link:hover {
  text-decoration: underline;
}

.pd-reader-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 96px 24px;
  text-align: center;
}

.pd-reader-empty-icon {
  font-size: 44px;
  color: var(--pd-text-muted);
}

.pd-reader-empty-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--pd-text);
}

.pd-reader-empty-desc {
  font-size: 13px;
  color: var(--pd-text-secondary);
}

@media (max-width: 768px) {
  .pd-reader-body {
    padding: 20px 16px 32px;
  }

  .pd-reader-title {
    font-size: 22px;
  }
}
</style>
