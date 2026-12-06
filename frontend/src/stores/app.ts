/**
 * 应用级状态：主题、侧边栏、公开配置。
 *
 * 主题与侧栏折叠属「跨刷新需保留」的偏好，用持久化插件保存；
 * 公开配置（站点名 / 公告 / 是否允许注册）来自后端，启动时拉取一次。
 */

import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { fetchPublicOptions, type PublicOptionsOut } from '@/api'

/** 主题取值。 */
export type ThemeName = 'light' | 'dark'

/** 是否处于浏览器环境（Node 自测脚本中没有 window / document）。 */
function isBrowser(): boolean {
  return typeof window !== 'undefined' && typeof document !== 'undefined'
}

/** 读取系统偏好的主题。 */
function readSystemTheme(): ThemeName {
  if (!isBrowser()) {
    return 'light'
  }
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

/** 应用 store。 */
export const useAppStore = defineStore(
  'app',
  () => {
    /**
     * 当前主题。
     *
     * 初值取「系统偏好」，持久化插件会在启动时用本地缓存覆盖它。
     */
    const theme = ref<ThemeName>(readSystemTheme())

    /** 侧边栏是否折叠（阅读页 / 编辑页的目录栏）。 */
    const sidebarCollapsed = ref(false)

    /** 移动端侧栏是否展开（抽屉态）。 */
    const mobileSidebarOpen = ref(false)

    /** 公开系统配置。 */
    const options = ref<PublicOptionsOut | null>(null)

    /** 站点名称：优先取后端配置，缺省为 per_doc。 */
    const siteName = computed(() => options.value?.site_name || 'per_doc')

    /** 首页公告。 */
    const siteDescription = computed(() => options.value?.site_description || '')

    /** 是否允许注册（后端配置为准，缺省允许）。 */
    const allowRegister = computed(() => options.value?.allow_register ?? true)

    /**
     * 是否要求登录后才能浏览内容。
     *
     * 为 true 时（默认），路由守卫会把所有内容页拦到登录页，
     * 首页也不再展示游客可见的公开库。
     */
    const requireLogin = computed(() => options.value?.require_login ?? true)

    /**
     * 站点级 Markdown 主题（`md_options.markdown_theme`）。
     *
     * 文档级主题（`md_documents.markdown_theme`）优先于它；
     * 文档未设置主题时回退到这里。
     */
    const markdownTheme = computed(() => options.value?.markdown_theme || 'theme__light')

    /** 站点 Logo 地址（后端配置项 `logo`）。 */
    const logo = computed(() => options.value?.logo || '')

    /** 默认封面地址（后端配置项 `default_cover`）。 */
    const defaultCover = computed(() => options.value?.default_cover || '')

    /** 切换主题。 */
    function setTheme(value: ThemeName): void {
      theme.value = value
      applyTheme()
    }

    /** 在亮 / 暗之间切换。 */
    function toggleTheme(): void {
      setTheme(theme.value === 'dark' ? 'light' : 'dark')
    }

    /** 把主题写到根元素，供 CSS 变量切换。 */
    function applyTheme(): void {
      if (!isBrowser()) {
        return
      }
      document.documentElement.setAttribute('data-theme', theme.value)
    }

    /** 折叠 / 展开侧边栏。 */
    function toggleSidebar(): void {
      sidebarCollapsed.value = !sidebarCollapsed.value
    }

    /** 设置移动端抽屉状态。 */
    function setMobileSidebar(open: boolean): void {
      mobileSidebarOpen.value = open
    }

    /**
     * 拉取公开配置。
     *
     * 失败时保持 null（站点名退化为默认值），不阻塞应用启动。
     */
    async function loadOptions(): Promise<void> {
      try {
        options.value = await fetchPublicOptions()
      } catch {
        options.value = null
      }
    }

    return {
      theme,
      sidebarCollapsed,
      mobileSidebarOpen,
      options,
      siteName,
      siteDescription,
      allowRegister,
      requireLogin,
      markdownTheme,
      logo,
      defaultCover,
      setTheme,
      toggleTheme,
      applyTheme,
      toggleSidebar,
      setMobileSidebar,
      loadOptions,
    }
  },
  {
    persist: {
      // 只持久化主题与侧栏折叠状态这类纯 UI 偏好
      pick: ['theme', 'sidebarCollapsed'],
    },
  },
)
