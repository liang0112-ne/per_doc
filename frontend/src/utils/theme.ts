/**
 * Markdown 主题映射。
 *
 * 后端有两处「主题」概念，务必分清：
 *
 * 1. **站点级** `md_options.markdown_theme` —— 全站默认主题，
 *    通过 `GET /options` 的公开配置下发；
 * 2. **文档级** `md_documents.markdown_theme` —— 单篇文档可覆盖站点默认。
 *
 * 两者的值都是「主题标识串」（如 `theme__light` / `theme__dark`），
 * 前端把标识映射成渲染容器上的 class，由 CSS 决定实际配色。
 *
 * 之所以用 class 而不是内联样式：主题的配色要走 CSS 变量，
 * 内联样式无法参与暗色模式的变量覆盖。
 */

/** 已知的主题标识 → 渲染容器 class。 */
const THEME_CLASS_MAP: Record<string, string> = {
  theme__light: 'pd-theme-light',
  theme__dark: 'pd-theme-dark',
  theme__gray: 'pd-theme-gray',
  theme__sepia: 'pd-theme-sepia',
}

/** 默认主题（站点与文档都未指定时）。 */
export const DEFAULT_MARKDOWN_THEME = 'theme__light'

/**
 * 把主题标识解析成 class 列表。
 *
 * 未知标识回退到默认主题 —— 后端可能存了历史遗留的主题名，
 * 前端不能因此渲染出无样式的裸 Markdown。
 *
 * @param theme 主题标识；为空时用默认主题
 * @returns 渲染容器应附加的 class
 */
export function themeClass(theme?: string | null): string {
  const key = theme && THEME_CLASS_MAP[theme] ? theme : DEFAULT_MARKDOWN_THEME
  return THEME_CLASS_MAP[key]
}

/** 是否为已知的主题标识。 */
export function isKnownTheme(theme?: string | null): boolean {
  return !!theme && theme in THEME_CLASS_MAP
}

/** 全部可选主题（供后台下拉使用）。 */
export const AVAILABLE_THEMES: ReadonlyArray<{ value: string; label: string }> = [
  { value: 'theme__light', label: '明亮' },
  { value: 'theme__dark', label: '暗色' },
  { value: 'theme__gray', label: '灰色' },
  { value: 'theme__sepia', label: '护眼' },
]
