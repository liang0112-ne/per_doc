/**
 * F16 移动端适配自测脚本。
 *
 * 覆盖 `composables/useResponsive.ts` 的断点判定契约：
 * - 断点常量与前端规则 §7.2 一致；
 * - 视口宽度 → 断点档位的映射正确（手机 / 小屏桌面 / 宽屏）；
 * - 三档互斥（任一宽度恰命中一档）；
 * - 无 matchMedia 的环境下退化为「宽屏」而非抛异常。
 *
 * 浏览器端的实际渲染（侧栏抽屉化、搜索折叠、表格滚动）
 * 由 `npm run dev` + 在窄屏视口下实测核对，本脚本只覆盖逻辑层。
 *
 * 用法：`npm run check:responsive`
 */

import { setupDom } from './dom-setup'

import { BREAKPOINTS, useResponsive } from '../src/composables/useResponsive'

let failed = 0
let passed = 0

function check(name: string, condition: boolean, detail?: string): void {
  if (condition) {
    passed += 1
    console.log(`  PASS  ${name}`)
  } else {
    failed += 1
    console.log(`  FAIL  ${name}${detail ? ` —— ${detail}` : ''}`)
  }
}

/** 造一个只关心宽度匹配的 matchMedia 桩。 */
function stubMatchMedia(): void {
  const stub = (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => false,
  })
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: stub,
  })
}

/** 模拟某个视口宽度下的判定结果。 */
function flagsAt(width: number): { mobile: boolean; tablet: boolean; desktop: boolean } {
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: width })
  const state = useResponsive()
  const result = {
    mobile: state.isMobile.value,
    tablet: state.isTablet.value,
    desktop: state.isDesktop.value,
  }
  state.stop()
  return result
}

function main(): void {
  console.log('F16 移动端适配自测\n')

  // Node 环境无 DOM，先垫一层再补 matchMedia
  setupDom()
  stubMatchMedia()

  // ---------- 断点常量 ----------
  console.log('[断点常量]')
  check('手机断点为 768', BREAKPOINTS.mobile === 768, String(BREAKPOINTS.mobile))
  check('小屏桌面断点为 1024', BREAKPOINTS.tablet === 1024, String(BREAKPOINTS.tablet))
  check('宽屏断点为 1440', BREAKPOINTS.desktop === 1440, String(BREAKPOINTS.desktop))

  // ---------- 断点映射 ----------
  console.log('\n[断点映射]')
  const phone = flagsAt(375)
  check('375px 判为手机', phone.mobile === true)
  check('375px 不判为小屏桌面', phone.tablet === false)
  check('375px 不判为宽屏', phone.desktop === false)

  const boundary = flagsAt(768)
  check('768px 判为手机（边界含等号）', boundary.mobile === true)
  check('768px 不判为小屏桌面', boundary.tablet === false)

  const small = flagsAt(800)
  check('800px 判为小屏桌面', small.tablet === true)
  check('800px 不判为手机', small.mobile === false)
  check('800px 不判为宽屏', small.desktop === false)

  const tabletBoundary = flagsAt(1024)
  check('1024px 判为小屏桌面（边界含等号）', tabletBoundary.tablet === true)
  check('1024px 不判为手机', tabletBoundary.mobile === false)

  const wide = flagsAt(1440)
  check('1440px 判为宽屏', wide.desktop === true)
  check('1440px 不判为小屏桌面', wide.tablet === false)

  // ---------- 三档互斥 ----------
  console.log('\n[三档互斥]')
  for (const width of [320, 375, 768, 800, 1024, 1280, 1920]) {
    const f = flagsAt(width)
    const count = [f.mobile, f.tablet, f.desktop].filter(Boolean).length
    check(`${width}px 恰命中一档`, count === 1, `命中 ${count} 档`)
  }

  // ---------- 无 matchMedia 的环境 ----------
  console.log('\n[无 matchMedia]')
  const original = window.matchMedia
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: undefined,
  })
  let threw = false
  try {
    const state = useResponsive()
    check('无 matchMedia 时不判为手机', state.isMobile.value === false)
    check('无 matchMedia 时判为宽屏', state.isDesktop.value === true)
    state.stop()
  } catch {
    threw = true
  }
  check('无 matchMedia 时不抛异常', !threw)
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: original,
  })

  console.log(`\n结果：${passed} 条通过，${failed} 条失败`)
  if (failed > 0) {
    process.exitCode = 1
  }
}

main()
