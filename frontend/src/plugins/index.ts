/**
 * 前端插件注册入口 —— 唯一注册点。
 *
 * 与后端 `app/plugins/__init__.py` 的 `register_all()` 保持对称：
 * 各插槽的具体实现落位后，在此逐个注册，保证「新增插件时核心组件零改动」。
 *
 * 当前三个插槽均只有契约类型与注册表，没有具体实现，
 * 因此本函数暂不注册任何插件（规则要求不写空壳实现）。
 */

export { registerRenderer, registerPanel, registerToolbar } from './registry'

/** 注册全部前端插件。应用启动时调用一次。 */
export function registerAll(): void {
  // 插件实现落位后在此注册，例如：
  // registerRenderer(mermaidRendererPlugin)
}
