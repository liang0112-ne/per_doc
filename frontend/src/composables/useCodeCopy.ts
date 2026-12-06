/**
 * 代码块「复制」交互 —— 组合式函数。
 *
 * 从 `MarkdownViewer.vue` 拆出来的原因（前端规则 §13）：
 * 复制逻辑约 90 行，与渲染逻辑无关却混在同一个组件里，
 * 让组件从 200 余行涨到 470 余行。拆成纯逻辑的 composable 后，
 * 组件只保留「渲染 + 事件委托」两件事。
 *
 * 代码块是 `v-html` 渲染出来的，没有 Vue 指令可用，
 * 因此调用方在正文容器上挂事件委托，捕捉 `data-copy-code` 按钮的点击。
 */

/** 复制交互的状态。 */
export interface CodeCopyState {
  /**
   * 处理正文容器上的点击事件。
   *
   * @param event 鼠标事件
   */
  handleBodyClick: (event: MouseEvent) => void
  /**
   * 处理正文容器上的键盘事件（`role=button` 需响应 Enter / Space）。
   *
   * @param event 键盘事件
   */
  handleBodyKeydown: (event: KeyboardEvent) => void
  /** 组件卸载时清理定时器。 */
  dispose: () => void
}

/** 复制成功后按钮回到初始文案所需的等待时长（毫秒）。 */
const RESET_DELAY_MS = 1800

/**
 * 创建代码块复制交互。
 *
 * @param onError 复制失败时的提示回调（默认由调用方接 `ElMessage`）
 */
export function useCodeCopy(onError?: (message: string) => void): CodeCopyState {
  /** 复制状态重置定时器。 */
  let copiedTimer: ReturnType<typeof setTimeout> | null = null

  /**
   * 写剪贴板。
   *
   * `navigator.clipboard` 只在安全上下文（HTTPS / localhost）下可用，
   * 非安全上下文会直接抛错或返回失败，需要降级到 `execCommand`。
   *
   * @param text 待复制文本
   * @returns 是否成功
   */
  async function copyText(text: string): Promise<boolean> {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text)
        return true
      }
    } catch {
      // 落到降级分支
    }
    // 降级方案：临时 textarea + execCommand
    try {
      const area = document.createElement('textarea')
      area.value = text
      area.setAttribute('readonly', 'readonly')
      area.style.position = 'fixed'
      area.style.opacity = '0'
      document.body.appendChild(area)
      area.select()
      const ok = document.execCommand('copy')
      document.body.removeChild(area)
      return ok
    } catch {
      return false
    }
  }

  /** 把按钮文案重置回「复制」。 */
  function resetButton(button: HTMLElement): void {
    button.removeAttribute('data-copied')
    const textEl = button.querySelector('.per-doc-code-copy-text')
    if (textEl) {
      textEl.textContent = '复制'
    } else {
      button.textContent = '复制'
    }
    button.setAttribute('title', '复制')
  }

  /**
   * 执行复制。
   *
   * @param button 复制按钮元素
   */
  async function doCopy(button: HTMLElement): Promise<void> {
    const wrap = button.closest('.per-doc-code-wrap')
    if (!(wrap instanceof HTMLElement)) return
    const pre = wrap.querySelector('pre.per-doc-code')
    if (!(pre instanceof HTMLElement)) return

    // 复制的是源码（未高亮的纯文本），而不是带标签的高亮 HTML。
    // 高亮后的 textContent 与源码基本一致，但为了稳妥，
    // 优先从 code 元素取文本内容。
    const code = pre.querySelector('code')
    const text = (code ?? pre).textContent ?? ''

    const ok = await copyText(text)
    if (!ok) {
      onError?.('复制失败，请手动选择代码')
      return
    }
    button.setAttribute('data-copied', 'true')
    const textEl = button.querySelector('.per-doc-code-copy-text')
    if (textEl) {
      textEl.textContent = '已复制'
    } else {
      button.textContent = '已复制'
    }
    button.setAttribute('title', '已复制')
    if (copiedTimer) clearTimeout(copiedTimer)
    copiedTimer = setTimeout(() => {
      resetButton(button)
    }, RESET_DELAY_MS)
  }

  /** 找到被点击的复制按钮。 */
  function findButton(event: Event): HTMLElement | null {
    const button = (event.target as HTMLElement | null)?.closest?.('[data-copy-code]')
    return button instanceof HTMLElement ? button : null
  }

  /** 处理正文容器上的点击事件。 */
  function handleBodyClick(event: MouseEvent): void {
    const button = findButton(event)
    if (!button) return
    void doCopy(button)
  }

  /** 处理正文容器上的键盘事件。 */
  function handleBodyKeydown(event: KeyboardEvent): void {
    if (event.key !== 'Enter' && event.key !== ' ') return
    const button = findButton(event)
    if (!button) return
    event.preventDefault()
    void doCopy(button)
  }

  /** 组件卸载时清理定时器。 */
  function dispose(): void {
    if (copiedTimer) {
      clearTimeout(copiedTimer)
      copiedTimer = null
    }
  }

  return {
    handleBodyClick,
    handleBodyKeydown,
    dispose,
  }
}
