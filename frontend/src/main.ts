/**
 * 应用入口：装配 Pinia、Vue Router、Element Plus 与全局样式。
 *
 * 顺序约定：Pinia 必须在 Router 之前创建 —— 路由守卫里会使用 store，
 * 而 Vue Router 的首次导航由 app.use(router) 触发。
 */

import { createPinia } from 'pinia'
import persistedState from 'pinia-plugin-persistedstate'
import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'

import App from './App.vue'
import { bootstrap } from './bootstrap'
import router, { installSiteNameWatcher } from './router'
import { registerAll } from './plugins'

import 'element-plus/dist/index.css'
import './assets/styles/variables.css'
import './assets/styles/main.css'
import './assets/styles/tree.css'
import './assets/styles/highlight.css'
import './assets/styles/katex.css'
import './assets/styles/markdown-theme.css'

const app = createApp(App)

const pinia = createPinia()
// 持久化插件挂在 Pinia 之后、Router 之前 —— 路由守卫会读 store，
// 需要 store 在首次导航前已完成水合。
pinia.use(persistedState)

app.use(pinia)
app.use(router)
app.use(ElementPlus, { locale: zhCn })

// 站点名监听：必须在 `app.use(pinia)` 之后安装 ——
// router 模块在 import 阶段被求值，那时 Pinia 还没装好，
// 在模块顶层取 store 会抛「no active Pinia」并导致白屏。
installSiteNameWatcher()

// Element Plus 图标全量注册：便于后台与工具栏按名称动态取用
for (const [name, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(name, component)
}

// 前端插件注册入口：插槽有具体实现时在此登记（当前为空实现）
registerAll()

// 启动引导与挂载并行：引导负责恢复登录态与拉取公开配置，
// 路由守卫会 await bootstrap 完成信号后再做登录判定。
void bootstrap()

app.mount('#app')
