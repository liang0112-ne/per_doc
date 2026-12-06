/**
 * 前端插件契约类型 —— 唯一来源（前端规则 §12.2）。
 *
 * 三个插槽对应三种扩展方向：
 * - 渲染器扩展：在内置渲染之后追加自定义处理（如 AI 摘要标记、术语高亮）
 * - 侧边面板：在阅读页 / 编辑页右侧挂载面板（如 AI 对话）
 * - 工具栏扩展：为编辑器工具栏追加按钮（如插入 Mermaid 图、插入表格）
 *
 * 约束：契约类型只允许在本文件定义；核心组件只遍历注册表，不 import 具体插件实现。
 */

import type { Component } from 'vue'

/** 插件元信息，字段与后端 `PluginMeta` 对齐。 */
export interface PluginMeta {
  /** 插件唯一名，同时作为注册表的去重键 */
  name: string
  /** 语义化版本 */
  version: string
  /** 一句话说明插件用途 */
  description: string
}

/** 渲染上下文：传给渲染器插件，供其判断当前渲染的来源。 */
export interface RenderContext {
  /** 原始 Markdown 源码 */
  source: string
  /** 所属文档 id，未渲染具体文档时为 undefined */
  documentId?: number
  /** 所属文档库标识，未渲染具体文档时为 undefined */
  spaceKey?: string
}

/**
 * Markdown 渲染器插件：在内置渲染之后追加自定义处理。
 *
 * `transform` 必须是纯函数式的字符串变换，不得有副作用。
 */
export interface RendererPlugin {
  meta: PluginMeta
  /** 处理渲染后的 HTML，返回处理后的 HTML */
  transform(html: string, context: RenderContext): string
}

/**
 * 侧边面板插件：在阅读页 / 编辑页右侧挂载面板。
 *
 * 组件必须用 `defineAsyncComponent` 懒加载，避免打包体积膨胀。
 */
export interface PanelPlugin {
  meta: PluginMeta
  /** 面板唯一 key */
  key: string
  /** 面板标题，显示在面板切换 Tab 上 */
  title: string
  /** 面板组件 */
  component: Component
}

/**
 * 编辑器上下文：传给工具栏扩展，供其读取当前编辑状态。
 */
export interface EditorContext {
  /** 当前编辑器中的 Markdown 全文 */
  content: string
  /** 当前选中文本，无选区时为空串 */
  selection: string
  /** 插入文本的回调，由编辑器组件实现 */
  insert(text: string): void
  /** 所属文档 id，未打开文档时为 undefined */
  documentId?: number
}

/** 编辑器工具栏扩展项。 */
export interface ToolbarExtension {
  meta: PluginMeta
  /** 工具栏按钮图标（Element Plus 图标组件名） */
  icon: string
  /** 悬浮提示 */
  tooltip: string
  /** 点击后执行，返回插入到编辑器的文本 */
  execute(context: EditorContext): string | Promise<string>
}
