/**
 * Node 环境下的 DOM 垫片。
 *
 * `dompurify` 需要真实的 DOM 才能工作，而自测脚本跑在 Node 里。
 * 这里用 jsdom 构造一个最小 DOM 并挂到全局，供 DOMPurify 初始化。
 *
 * 只在自测脚本中使用，不进入生产构建（jsdom 是 devDependency）。
 */

import { JSDOM } from 'jsdom'

/** 安装 DOM 垫片。重复调用是安全的。 */
export function setupDom(): void {
  const g = globalThis as unknown as {
    window?: Window & typeof globalThis
    document?: Document
    Node?: unknown
    HTMLElement?: unknown
    Element?: unknown
    DocumentFragment?: unknown
    NamedNodeMap?: unknown
    HTMLFormElement?: unknown
    DOMParser?: unknown
    HTMLTemplateElement?: unknown
    trustedTypes?: unknown
  }

  if (g.window && g.document) {
    return
  }

  const dom = new JSDOM('<!doctype html><html><body></body></html>', {
    url: 'http://localhost/',
    pretendToBeVisual: true,
  })

  const win = dom.window as unknown as Window & typeof globalThis
  g.window = win
  g.document = win.document
  g.Node = win.Node
  g.HTMLElement = win.HTMLElement
  g.Element = win.Element
  g.DocumentFragment = win.DocumentFragment
  g.NamedNodeMap = win.NamedNodeMap
  g.HTMLFormElement = win.HTMLFormElement
  g.DOMParser = win.DOMParser
  g.HTMLTemplateElement = win.HTMLTemplateElement
}
