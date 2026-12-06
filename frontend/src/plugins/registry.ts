/**
 * 插件注册表 —— 唯一注册入口（前端规则 §12.3）。
 *
 * 设计要点：
 * - 三类插槽各自持有独立数组，核心组件按需遍历对应数组；
 * - 以 `meta.name` 作为去重键，重复注册同一插件时后注册的覆盖先注册的
 *   （便于开发期热替换实现），并避免同一插件被叠加执行多次；
 * - 查询函数返回副本，调用方无法反向修改注册表内部状态。
 */

import { ref } from 'vue'

import type { PanelPlugin, RendererPlugin, ToolbarExtension } from './base'

const renderers = new Map<string, RendererPlugin>()
const panels = new Map<string, PanelPlugin>()
const toolbars = new Map<string, ToolbarExtension>()

/**
 * 注册表版本号。
 *
 * 注册表本身是普通 Map，不具备响应性 —— 组件若只在 `computed` 里读一次
 * `allToolbars()`，运行期新注册的扩展不会出现在界面上。
 * 组件改为依赖本版本号，建立「注册 → 重渲染」的依赖链。
 */
export const registryVersion = ref(0)

/** 注册表变更后递增版本号。 */
function bumpVersion(): void {
  registryVersion.value += 1
}

/** 注册渲染器插件。 */
export function registerRenderer(plugin: RendererPlugin): void {
  renderers.set(plugin.meta.name, plugin)
  bumpVersion()
}

/** 注册侧边面板插件。 */
export function registerPanel(plugin: PanelPlugin): void {
  panels.set(plugin.meta.name, plugin)
  bumpVersion()
}

/** 注册编辑器工具栏扩展项。 */
export function registerToolbar(extension: ToolbarExtension): void {
  toolbars.set(extension.meta.name, extension)
  bumpVersion()
}

/** 注销渲染器插件。 */
export function unregisterRenderer(name: string): void {
  renderers.delete(name)
  bumpVersion()
}

/** 注销侧边面板插件。 */
export function unregisterPanel(name: string): void {
  panels.delete(name)
  bumpVersion()
}

/** 注销编辑器工具栏扩展项。 */
export function unregisterToolbar(name: string): void {
  toolbars.delete(name)
  bumpVersion()
}

/** 全部渲染器插件。 */
export function allRenderers(): RendererPlugin[] {
  return [...renderers.values()]
}

/** 全部侧边面板插件。 */
export function allPanels(): PanelPlugin[] {
  return [...panels.values()]
}

/** 全部编辑器工具栏扩展项。 */
export function allToolbars(): ToolbarExtension[] {
  return [...toolbars.values()]
}

/** 注册表自检视图：各插槽的插件名列表。 */
export function registrySnapshot(): Record<string, string[]> {
  return {
    renderers: [...renderers.keys()],
    panels: [...panels.keys()],
    toolbars: [...toolbars.keys()],
  }
}
