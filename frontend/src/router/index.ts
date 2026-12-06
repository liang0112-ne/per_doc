/**
 * 路由表：6 个页面路由 + 兜底 404。
 *
 * meta 约定：
 * - `title`：设置 document.title
 * - `public`：任何人都能访问，不做登录校验（登录页、404 页）
 * - `guestReadable`：内容页。后端 `require_login` 为 true（默认）时
 *   同样要求登录；为 false 时允许游客浏览公开库
 * - `requiresAuth`：必须登录，未登录跳登录页并带 redirect 参数
 * - `requiresAdmin`：必须是管理员（`MemberOut.is_admin`），否则送回首页
 *   （后台管理页与编辑页 —— 普通用户只读，不得进入编辑态）
 *
 * 页面组件全部动态导入，减小首屏体积（前端规则 §6）。
 */

import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { watch } from 'vue'

import { clearCsrfToken, setUnauthorizedHandler } from '@/api/http'
import { readyPromise } from '@/bootstrap'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'

const routes: RouteRecordRaw[] = [
  {
    path: '/',
    name: 'home',
    component: () => import('@/views/HomeView.vue'),
    meta: { title: '文档库', guestReadable: true },
  },
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/LoginView.vue'),
    meta: { title: '登录', public: true },
  },
  {
    path: '/s/:key',
    name: 'reader',
    component: () => import('@/views/ReaderView.vue'),
    meta: { title: '阅读', guestReadable: true },
  },
  {
    path: '/s/:key/edit/:id',
    name: 'editor',
    component: () => import('@/views/EditorView.vue'),
    meta: { title: '编辑', requiresAuth: true, requiresAdmin: true },
  },
  {
    path: '/manage',
    name: 'admin',
    component: () => import('@/views/AdminView.vue'),
    meta: { title: '后台管理', requiresAuth: true, requiresAdmin: true },
  },
  {
    path: '/manage/agent',
    name: 'agent-settings',
    component: () => import('@/views/AgentSettingsView.vue'),
    meta: { title: '智能体管理', requiresAuth: true, requiresAdmin: true },
  },
  {
    path: '/manage/agent/skills',
    name: 'agent-skills',
    component: () => import('@/views/AgentSkillsView.vue'),
    meta: { title: 'Skills 管理', requiresAuth: true, requiresAdmin: true },
  },
  {
    path: '/profile',
    name: 'profile',
    component: () => import('@/views/ProfileView.vue'),
    meta: { title: '个人设置', requiresAuth: true },
  },
  {
    path: '/agent',
    name: 'agent',
    component: () => import('@/views/AgentChatView.vue'),
    meta: { title: '智能体', guestReadable: true },
  },
  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    component: () => import('@/views/NotFoundView.vue'),
    meta: { title: '页面不存在', public: true },
  },
]

// 通用组件自测页：仅开发环境注册，用于在浏览器里核对组件的边界表现。
// 生产构建时整段被 tree-shaking 掉，不会进入产物。
if (import.meta.env.DEV) {
  routes.splice(routes.length - 1, 0, {
    path: '/__components',
    name: 'components-debug',
    component: () => import('@/views/ComponentsDebugView.vue'),
    meta: { title: '组件自测', public: true },
  })
}

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
  scrollBehavior: () => ({ top: 0 }),
})

/**
 * 站点名（用于 `document.title` 的后缀）。
 *
 * 取自后端公开配置 `md_options.site_name`（可后台修改）。
 * 配置是异步拉取的，因此标题在配置到达后会再刷新一次。
 */
function resolveSiteName(): string {
  try {
    return useAppStore().siteName || 'per_doc'
  } catch {
    // Pinia 尚未安装时（极早期导航）退回默认值
    return 'per_doc'
  }
}

/** 刷新 `document.title`。 */
function applyTitle(title?: string): void {
  const site = resolveSiteName()
  document.title = title ? `${title} · ${site}` : site
}

router.afterEach((to) => {
  applyTitle(to.meta.title as string | undefined)
})

/**
 * 安装「站点名异步到达后重刷标题」的监听。
 *
 * 必须由 main.ts 在 `app.use(pinia)` **之后**调用：
 * 本模块在 main.ts 的 import 阶段就被求值，此时 Pinia 尚未安装，
 * 模块顶层调用 `useAppStore()` 会抛「no active Pinia」，
 * 直接导致整个应用无法挂载（白屏）。
 *
 * 因此这里只导出安装函数，不在模块顶层触碰任何 store。
 */
export function installSiteNameWatcher(): void {
  const appStore = useAppStore()
  watch(
    () => appStore.siteName,
    () => {
      applyTitle(router.currentRoute.value.meta.title as string | undefined)
    },
  )
}

/**
 * 会话失效（401）时的统一处理：跳登录页并带上 redirect。
 *
 * 由 http 层通过钩子调用，避免 api 层直接依赖 router 造成循环引用。
 */
setUnauthorizedHandler(() => {
  clearCsrfToken()
  const current = router.currentRoute.value
  if (current.name === 'login') {
    return
  }
  void router.push({ name: 'login', query: { redirect: current.fullPath } })
})

/**
 * 路由守卫：需要登录的页面在未登录时跳登录页。
 *
 * 判定依据是 auth store 的 `isLoggedIn`。store 依赖 Pinia，
 * 而 Pinia 在 main.ts 中先于 Router 安装，故此处可安全取用。
 *
 * 首次导航会先 await 启动引导（`readyPromise`），
 * 否则守卫会在登录态恢复完成之前就把需要登录的页面判成未登录并跳走。
 *
 * 两类需要登录的页面：
 * - `requiresAuth`：编辑页 / 后台 / 个人设置，永远要求登录；
 * - `guestReadable`：首页与阅读页，仅当后端 `require_login` 为 true 时要求登录；
 *   该开关为 false 时退回「游客可浏览公开库」的旧行为。
 */
router.beforeEach(async (to) => {
  const isAuthPage = to.name === 'login'
  const needsAuth = to.meta.requiresAuth === true
  const isGuestReadable = to.meta.guestReadable === true

  if (!needsAuth && !isGuestReadable) {
    return true
  }
  await readyPromise

  const auth = useAuthStore()
  const appStore = useAppStore()

  // 内容页是否强制登录，取决于后端下发的 require_login 开关
  const requireLogin = needsAuth || appStore.requireLogin

  if (requireLogin && !auth.isLoggedIn) {
    // 已登录用户访问登录页时直接送回首页，避免出现「登录页套登录页」
    if (isAuthPage) {
      return { name: 'home' }
    }
    return {
      name: 'login',
      query: to.fullPath === '/' ? {} : { redirect: to.fullPath },
    }
  }

  // 已登录用户访问登录页时直接送回首页，避免出现「登录页套登录页」
  if (isAuthPage && auth.isLoggedIn) {
    return { name: 'home' }
  }

  // 后台管理页与编辑页额外要求管理员资格。
  // 顶栏已对普通用户隐藏「后台管理」入口，这里是直接输 URL 的兜底 ——
  // 不拦住的话，页面会加载后再撞一串 403，白屏一次。
  //
  // per_doc 的身份模型是两级：管理员（可写全部内容）与普通用户（只读）。
  // 普通用户连编辑页都不该进 —— 后端写接口也会拦，这里是提前拦，
  // 避免用户点进编辑器写完一整篇才发现保存不了。
  if (to.meta.requiresAdmin === true && !auth.user?.is_admin) {
    return { name: 'home' }
  }
  return true
})

export default router
