/**
 * 插件注册表自测脚本（F2 验收）。
 *
 * 通过 vite-node 在 TS 环境下直接运行，验证注册表的注册 / 去重 / 注销 / 快照行为。
 * 用法：npx vite-node scripts/check-registry.ts
 */

import { defineComponent } from 'vue'

import {
  allPanels,
  allRenderers,
  allToolbars,
  registerPanel,
  registerRenderer,
  registerToolbar,
  registrySnapshot,
  registryVersion,
  unregisterPanel,
  unregisterRenderer,
  unregisterToolbar,
} from '../src/plugins/registry'

let failed = 0

function check(name: string, condition: boolean): void {
  if (condition) {
    console.log(`  PASS  ${name}`)
  } else {
    failed += 1
    console.log(`  FAIL  ${name}`)
  }
}

const renderer = {
  meta: { name: 'demo-renderer', version: '1.0.0', description: '演示' },
  transform: (html: string) => `${html}<!-- demo -->`,
}

const panel = {
  meta: { name: 'demo-panel', version: '1.0.0', description: '演示' },
  key: 'demo',
  title: '演示面板',
  component: defineComponent({ template: '<div />' }),
}

const toolbar = {
  meta: { name: 'demo-toolbar', version: '1.0.0', description: '演示' },
  icon: 'Edit',
  tooltip: '演示',
  execute: () => 'demo',
}

console.log('F2 插件注册表自测')

// 版本号：注册表是普通 Map，组件靠这个响应式版本号感知变更
const versionBefore = registryVersion.value

registerRenderer(renderer)
registerPanel(panel)
registerToolbar(toolbar)

check('注册后渲染器可见', allRenderers().length === 1)
check('注册后面板可见', allPanels().length === 1)
check('注册后工具栏可见', allToolbars().length === 1)
check('注册后版本号递增', registryVersion.value > versionBefore)

// 同名重复注册：覆盖而非叠加，避免同一插件被重复执行
registerRenderer(renderer)
check('同名重复注册不叠加', allRenderers().length === 1)

// 注销
unregisterRenderer('demo-renderer')
unregisterPanel('demo-panel')
unregisterToolbar('demo-toolbar')
check('注销后渲染器清空', allRenderers().length === 0)
check('注销后面板清空', allPanels().length === 0)
check('注销后工具栏清空', allToolbars().length === 0)

const snapshot = registrySnapshot()
check(
  '快照结构正确',
  Array.isArray(snapshot.renderers) &&
    Array.isArray(snapshot.panels) &&
    Array.isArray(snapshot.toolbars),
)

console.log(failed === 0 ? '\n全部通过' : `\n${failed} 条失败`)
process.exit(failed === 0 ? 0 : 1)
