/**
 * 响应式断点判定 —— 组合式函数（F16）。
 *
 * 用 `matchMedia` 而非监听窗口 resize：
 * - 断点判断只在跨过阈值时需要重算，resize 事件会高频触发；
 * - `matchMedia` 直接给出「是否匹配」，浏览器内部已做节流。
 *
 * 断点与前端规则 §7.2 一致：
 * - 768px 以下视为手机（侧栏抽屉化、表格单列）；
 * - 1024px 以下视为小屏桌面（右栏隐藏、栅格降级）。
 */

import { computed, readonly, ref, type Ref } from 'vue'

/** 断点定义（px）。 */
export const BREAKPOINTS = {
  /** 手机 */
  mobile: 768,
  /** 小屏桌面 */
  tablet: 1024,
  /** 宽屏桌面 */
  desktop: 1440,
} as const

/** 是否处于浏览器环境。 */
function isBrowser(): boolean {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function'
}

/** 响应式状态。 */
export interface ResponsiveState {
  /** 是否为手机宽度（≤768px）。 */
  isMobile: Readonly<Ref<boolean>>
  /** 是否为小屏桌面宽度（≤1024px，且 >768px）。 */
  isTablet: Readonly<Ref<boolean>>
  /** 是否为宽屏（>1024px）。 */
  isDesktop: Readonly<Ref<boolean>>
  /** 停止监听（组件卸载时调用）。 */
  stop: () => void
}

/**
 * 创建响应式状态。
 *
 * @param immediate 是否立即求值一次；默认 true
 */
export function useResponsive(immediate = true): ResponsiveState {
  const isMobile = ref(false)
  const isTablet = ref(false)

  /** 依据当前宽度刷新两个标记。 */
  function update(): void {
    if (!isBrowser()) {
      isMobile.value = false
      isTablet.value = false
      return
    }
    const width = window.innerWidth
    isMobile.value = width <= BREAKPOINTS.mobile
    isTablet.value = width > BREAKPOINTS.mobile && width <= BREAKPOINTS.tablet
  }

  /** 断点媒体查询，用于跨过阈值时精确触发。 */
  const mobileQuery = isBrowser()
    ? window.matchMedia(`(max-width: ${BREAKPOINTS.mobile}px)`)
    : null
  const tabletQuery = isBrowser()
    ? window.matchMedia(`(max-width: ${BREAKPOINTS.tablet}px)`)
    : null

  /** 媒体查询变化时刷新（跨过 768 / 1024 两个阈值）。 */
  function onChange(): void {
    update()
  }

  if (mobileQuery) {
    mobileQuery.addEventListener('change', onChange)
  }
  if (tabletQuery) {
    tabletQuery.addEventListener('change', onChange)
  }

  if (immediate) {
    update()
  }

  /** 停止监听，避免组件卸载后仍持有回调。 */
  function stop(): void {
    mobileQuery?.removeEventListener('change', onChange)
    tabletQuery?.removeEventListener('change', onChange)
  }

  const isDesktop = computed(() => !isMobile.value && !isTablet.value)

  return {
    isMobile: readonly(isMobile),
    isTablet: readonly(isTablet),
    isDesktop: readonly(isDesktop),
    stop,
  }
}
