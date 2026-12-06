/**
 * Markdown 渲染结果 —— 组合式函数。
 *
 * 为什么需要它（编辑体验）：
 * 编辑页右侧的实时预览需要在每次输入后重新渲染 Markdown，
 * 而渲染管线包含 markdown-it 解析、highlight.js 高亮、KaTeX 排版、
 * DOMPurify 净化四道工序 —— 长文档下单次渲染可达数十至数百毫秒。
 * 若跟着每次按键同步渲染，主线程被占满，用户会感到「打字卡顿」，
 * 甚至出现按键事件排队、字符延迟落屏。
 *
 * 解决方式：**防抖 + 可选的空闲调度**。
 * 打字过程中只保留最后一次源码，等用户停顿（或浏览器空闲）后才真正渲染。
 * 预览因此会滞后几百毫秒，但编辑区的输入始终跟手。
 *
 * 阅读页复用同一个渲染组件但不启用防抖 —— 那里源码只加载一次，
 * 防抖反而会让首屏多等一轮。
 */

import { onBeforeUnmount, ref, watch, type Ref } from 'vue'

import { registryVersion } from '@/plugins/registry'
import { renderMarkdown, type RenderOutput, type TocEntry } from '@/utils/markdown'
import type { RenderContext } from '@/plugins/base'

/** 组合式函数参数。 */
export interface UseMarkdownRenderOptions {
  /** Markdown 源码。 */
  source: Ref<string>
  /** 渲染上下文（文档 id / 库标识等）。 */
  context?: Ref<RenderContext | undefined>
  /** 防抖间隔（毫秒）；为 0 表示同步渲染。 */
  debounceMs?: number
}

/** 组合式函数返回。 */
export interface UseMarkdownRenderResult {
  /** 渲染结果。 */
  rendered: Ref<RenderOutput>
  /** 标题目录。 */
  toc: Ref<TocEntry[]>
}

/** 空渲染结果。 */
const EMPTY_RENDER: RenderOutput = { html: '', toc: [] }

/**
 * 创建 Markdown 渲染状态。
 *
 * @param options 组合式函数参数
 * @returns 渲染结果与目录
 */
export function useMarkdownRender(options: UseMarkdownRenderOptions): UseMarkdownRenderResult {
  const { source, context, debounceMs = 0 } = options

  const rendered = ref<RenderOutput>(EMPTY_RENDER)
  const toc = ref<TocEntry[]>([])

  /** 渲染定时器句柄。 */
  let timer: ReturnType<typeof setTimeout> | null = null

  /** 立即执行一次渲染。 */
  function renderNow(): void {
    const text = source.value ?? ''
    const result = renderMarkdown(text, context?.value ?? { source: text })
    rendered.value = result
    toc.value = result.toc
  }

  /** 安排一次渲染（按需防抖）。 */
  function scheduleRender(): void {
    if (timer !== null) {
      clearTimeout(timer)
      timer = null
    }
    if (debounceMs <= 0) {
      renderNow()
      return
    }
    timer = setTimeout(() => {
      timer = null
      renderNow()
    }, debounceMs)
  }

  // 源码变化 → 安排渲染
  watch(source, () => scheduleRender(), { immediate: true })

  // 注册表变化（运行期新增渲染器插件）→ 重新渲染
  watch(registryVersion, () => scheduleRender())

  onBeforeUnmount(() => {
    if (timer !== null) {
      clearTimeout(timer)
      timer = null
    }
  })

  return { rendered, toc }
}
