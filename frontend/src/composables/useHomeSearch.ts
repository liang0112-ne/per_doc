/**
 * 首页的搜索逻辑 —— 组合式函数。
 *
 * 从 `HomeView.vue` 拆出来的原因（前端规则 §13）：
 * 搜索涉及关键词、结果、分页、加载态与错误态五个状态，
 * 与首页的「浏览模式」完全无关，混在一起会让页面文件逼近 300 行。
 * 拆出后页面只负责「按模式渲染」，搜索状态由本模块持有。
 *
 * 关键词来自路由参数 `?q=` —— 顶栏搜索框回车会跳到首页并带上该参数，
 * 因此关键词是「外部输入」，本模块只读它并监听其变化重新搜索。
 */

import { computed, ref, watch, type Ref } from 'vue'

import { search, type SearchResultOut } from '@/api'

/** 首页搜索的状态。 */
export interface HomeSearchState {
  /** 搜索关键词（来自路由参数 `?q=`）。 */
  keyword: Ref<string>
  /** 是否处于搜索模式（关键词非空）。 */
  isSearchMode: Ref<boolean>
  /** 搜索结果。 */
  searchResult: Ref<SearchResultOut | null>
  /** 搜索加载中。 */
  searchLoading: Ref<boolean>
  /** 搜索错误信息。 */
  searchError: Ref<string>
  /** 当前搜索页码。 */
  searchPage: Ref<number>
  /** 执行搜索。 */
  runSearch: () => Promise<void>
  /** 切换搜索页码。 */
  changePage: (page: number) => Promise<void>
}

/** 每页条数。 */
const PAGE_SIZE = 20

/**
 * 创建首页搜索状态。
 *
 * @param rawKeyword 路由里的原始关键词（可能是数组或 undefined）
 */
export function useHomeSearch(rawKeyword: Ref<unknown>): HomeSearchState {
  /** 搜索关键词。 */
  const keyword = computed(() => {
    const value = rawKeyword.value
    return typeof value === 'string' ? value.trim() : ''
  })

  /** 是否处于搜索模式。 */
  const isSearchMode = computed(() => keyword.value.length > 0)

  /** 搜索结果。 */
  const searchResult = ref<SearchResultOut | null>(null)

  /** 搜索加载中。 */
  const searchLoading = ref(false)

  /** 搜索错误信息。 */
  const searchError = ref('')

  /** 当前搜索页码。 */
  const searchPage = ref(1)

  /** 执行搜索。 */
  async function runSearch(): Promise<void> {
    const q = keyword.value
    if (!q) {
      searchResult.value = null
      searchError.value = ''
      return
    }
    searchLoading.value = true
    searchError.value = ''
    try {
      searchResult.value = await search({ q, page: searchPage.value, page_size: PAGE_SIZE })
    } catch (error) {
      searchError.value = error instanceof Error ? error.message : '搜索失败，请稍后重试'
      searchResult.value = null
    } finally {
      searchLoading.value = false
    }
  }

  /** 切换搜索页码。 */
  async function changePage(page: number): Promise<void> {
    searchPage.value = page
    await runSearch()
  }

  // 关键词变化时重新搜索（顶栏搜索框跳转过来会改变路由参数）
  watch(keyword, () => {
    searchPage.value = 1
    void runSearch()
  })

  return {
    keyword,
    isSearchMode,
    searchResult,
    searchLoading,
    searchError,
    searchPage,
    runSearch,
    changePage,
  }
}
