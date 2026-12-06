<script setup lang="ts">
/**
 * Markdown 渲染组件 —— 阅读页与编辑页预览共用（前端规则 §8）。
 *
 * 组件只负责「把 Markdown 渲染成安全 HTML 并展示」，不取数据、
 * 不管路由、不管权限，所有状态由父组件通过 props 传入。
 *
 * 渲染管线在 `utils/markdown.ts`（唯一入口），本组件仅消费其结果。
 * 渲染器扩展插槽（`plugins/registry.ts`）已在管线内部消费，
 * 因此核心组件不 import 任何具体插件实现。
 *
 * 拆分说明（§5.4 A-7，前端规则 §13）：
 * - 样式抽到 `markdown-viewer.css`（`<style scoped src="...">`）；
 * - 代码块「复制」交互抽到 `composables/useCodeCopy.ts`。
 * 两者合起来让本组件从 470 余行降到 130 行左右。
 */

import { computed, onBeforeUnmount, watch } from 'vue'
import { ElMessage } from 'element-plus'

import { useCodeCopy } from '@/composables/useCodeCopy'
import { useMarkdownRender } from '@/composables/useMarkdownRender'
import type { RenderContext } from '@/plugins/base'
import { DEFAULT_MARKDOWN_THEME, themeClass } from '@/utils/theme'
import type { TocEntry } from '@/utils/markdown'

interface Props {
  /** Markdown 源码。 */
  source: string
  /** 所属文档 id，传给渲染器插件做上下文判断。 */
  documentId?: number
  /** 所属文档库标识，传给渲染器插件做上下文判断。 */
  spaceKey?: string
  /** 是否展示为空状态（源码为空时）。 */
  showEmpty?: boolean
  /** 空状态文案。 */
  emptyText?: string
  /**
   * Markdown 主题标识（如 `theme__light`）。
   *
   * 文档级主题优先；为空时回退到站点默认主题（`md_options.markdown_theme`）。
   */
  theme?: string
  /**
   * 渲染防抖间隔（毫秒）。
   *
   * 编辑页的实时预览要设为非 0 —— 否则每次按键都会同步跑一遍完整渲染管线
   * （markdown-it + highlight.js + KaTeX + DOMPurify），长文档下会把主线程占满，
   * 用户表现为「打字卡顿、按键延迟」。阅读页保持 0（源码只加载一次，无需防抖）。
   */
  debounceMs?: number
}

const props = withDefaults(defineProps<Props>(), {
  documentId: undefined,
  spaceKey: undefined,
  showEmpty: true,
  emptyText: '文档内容为空',
  theme: '',
  debounceMs: 0,
})

const emit = defineEmits<{
  /** 目录生成完成（父组件可用于渲染右侧目录）。 */
  (e: 'toc', toc: TocEntry[]): void
}>()

/** 渲染上下文（供渲染器插件判断来源）。 */
const renderContext = computed<RenderContext | undefined>(() => ({
  source: props.source ?? '',
  documentId: props.documentId,
  spaceKey: props.spaceKey,
}))

/**
 * 渲染结果。
 *
 * 渲染逻辑收敛到 `composables/useMarkdownRender.ts`，
 * 那里统一处理了「防抖」与「注册表变更后重新渲染」两件事。
 */
const { rendered, toc } = useMarkdownRender({
  source: computed(() => props.source ?? ''),
  context: renderContext,
  debounceMs: props.debounceMs,
})

/** 是否有正文内容。 */
const hasContent = computed(() => rendered.value.html.trim().length > 0)

/** 渲染容器的 class：包含 Markdown 主题。 */
const bodyClass = computed(() => themeClass(props.theme || DEFAULT_MARKDOWN_THEME))

/**
 * 把目录透传给父组件。
 *
 * 用 watch 而非 computed 的副作用：父组件可能晚于本组件挂载才准备好接收，
 * 监听能保证每次目录变化都送达一次。
 */
watch(
  toc,
  (value) => {
    emit('toc', value)
  },
  { immediate: true, deep: false },
)

/** 代码块复制交互（事件委托逻辑见 useCodeCopy）。 */
const codeCopy = useCodeCopy((message) => ElMessage.error(message))

onBeforeUnmount(() => {
  codeCopy.dispose()
})
</script>

<template>
  <div class="pd-md">
    <!--
      v-html 是本组件唯一能渲染 Markdown 的方式。
      传入的 HTML 已在 `utils/markdown.ts` 中经过
      「markdown-it html:false 转义 → DOMPurify 净化」两道处理，
      不存在未净化的用户输入。
    -->
    <!-- eslint-disable vue/no-v-html -->
    <div
      v-if="hasContent"
      class="pd-md-body"
      :class="bodyClass"
      @click="codeCopy.handleBodyClick"
      @keydown="codeCopy.handleBodyKeydown"
      v-html="rendered.html"
    />
    <!-- eslint-enable vue/no-v-html -->
    <div v-else-if="showEmpty" class="pd-md-empty">{{ emptyText }}</div>
  </div>
</template>

<style scoped src="./markdown-viewer.css"></style>
