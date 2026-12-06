/// <reference types="vite/client" />

declare module '*.vue' {
  import type { DefineComponent } from 'vue'

  const component: DefineComponent<Record<string, unknown>, Record<string, unknown>, unknown>
  export default component
}

/**
 * `markdown-it-task-lists` 没有官方类型声明。
 *
 * 插件的 `use` 签名为 `(md: MarkdownIt, options?: TaskListOptions) => void`，
 * 这里给出最小准确声明，避免用 `any` 掩盖类型错误。
 */
declare module 'markdown-it-task-lists' {
  import type MarkdownIt from 'markdown-it'

  interface TaskListOptions {
    /** 是否启用 */
    enabled?: boolean
    /** 是否用 label 包裹复选框 */
    label?: boolean
    /** label 放在复选框之后 */
    labelAfter?: boolean
  }

  const taskLists: (md: MarkdownIt, options?: TaskListOptions) => void
  export default taskLists
}

interface ImportMetaEnv {
  /** 接口基础路径，空值表示走 Vite 代理 */
  readonly VITE_API_BASE?: string
  /** 后端服务地址，仅 dev 代理使用 */
  readonly VITE_API_TARGET?: string
  /** 开发服务器端口 */
  readonly VITE_DEV_PORT?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
