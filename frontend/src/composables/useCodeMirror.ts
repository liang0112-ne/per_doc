/**
 * CodeMirror 6 实例的生命周期管理 —— 组合式函数。
 *
 * 抽出来的原因：`MarkdownEditor.vue` 需要同时承担「工具栏交互 + 文件上传 +
 * 插槽消费」三件事，若再内联 CodeMirror 的初始化 / 销毁细节会超过 300 行
 * （前端规则 §13）。本模块只管编辑器实例与选区，**不含任何业务语义**。
 *
 * 设计要点：
 * - 用 `Compartment` 隔离「可重配置扩展」（语言、只读、占位符），
 *   避免每次 props 变化都重建整个 EditorView（那会丢失光标与撤销栈）；
 * - 选区变化通过 `updateListener` 的 `selectionSet` 标记感知，
 *   避免每次按键都触发外部更新；
 * - 组件卸载时销毁实例，防止内存泄漏（前端规则 §3.4）。
 */

import { onBeforeUnmount, onMounted, shallowRef, type Ref } from 'vue'
import { Compartment, EditorState, type Extension } from '@codemirror/state'
import {
  EditorView,
  drawSelection,
  highlightActiveLine,
  highlightActiveLineGutter,
  keymap,
  lineNumbers,
  placeholder as placeholderExt,
} from '@codemirror/view'
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands'
import { markdown, markdownLanguage } from '@codemirror/lang-markdown'
import { languages } from '@codemirror/language-data'
import { autocompletion, closeBrackets, closeBracketsKeymap } from '@codemirror/autocomplete'

import { applyChanges } from '@/utils/text-patch'

/** 编辑器句柄。 */
export interface CodeMirrorHandle {
  /** 编辑器视图实例（挂载后才有值）。 */
  view: Ref<EditorView | null>
  /** 取当前全文。 */
  getValue: () => string
  /** 取当前选中文本。 */
  getSelection: () => string
  /**
   * 替换当前选区。
   *
   * @param text 替换后的文本
   * @param cursor 光标相对替换起点的偏移；省略时落在文本末尾
   */
  replaceSelection: (text: string, cursor?: number) => void
  /** 把光标移到指定位置并聚焦。 */
  focusAt: (position: number) => void
  /** 整体替换文档内容（外部数据源变更时用）。 */
  setValue: (value: string) => void
  /** 切换只读态。 */
  setReadonly: (readonly: boolean) => void
  /** 切换占位提示。 */
  setPlaceholder: (text: string) => void
  /** 聚焦编辑器。 */
  focus: () => void
}

/** 组合式函数参数。 */
export interface CodeMirrorOptions {
  /** 初始内容。 */
  doc?: string
  /** 占位提示。 */
  placeholder?: string
  /** 只读。 */
  readonly?: boolean
  /** 内容变化回调（仅用户输入触发）。 */
  onChange?: (value: string) => void
  /** 选区变化回调。 */
  onSelectionChange?: (selection: string) => void
}

/**
 * 创建 CodeMirror 实例句柄。
 *
 * @param container 挂载容器（由组件传入的 template ref）
 * @param options 初始化选项
 */
export function useCodeMirror(
  container: Ref<HTMLElement | null>,
  options: CodeMirrorOptions = {},
): CodeMirrorHandle {
  const view = shallowRef<EditorView | null>(null)

  /** 只读态槽位。 */
  const readonlyCompartment = new Compartment()
  /** 占位提示槽位。 */
  const placeholderCompartment = new Compartment()

  /**
   * 编辑器全文的本地缓存。
   *
   * CodeMirror 的 `doc.toString()` 是 O(n) 拷贝，长文档每次按键都调一次
   * 会明显拖慢输入。这里改为在 updateListener 里按 `update.changes`
   * 增量拼接，把每键的成本降到「本次改动的长度」。
   */
  let textCache = options.doc ?? ''

  /** 只读扩展。 */
  function readonlyExtension(readonly: boolean): Extension {
    return [EditorState.readOnly.of(readonly), EditorView.editable.of(!readonly)]
  }

  /** 占位提示扩展。 */
  function placeholderExtension(text: string): Extension {
    return text ? placeholderExt(text) : []
  }

  onMounted(() => {
    const parent = container.value
    if (!parent) {
      return
    }
    const state = EditorState.create({
      doc: options.doc ?? '',
      extensions: [
        lineNumbers(),
        highlightActiveLineGutter(),
        highlightActiveLine(),
        drawSelection(),
        history(),
        closeBrackets(),
        autocompletion(),
        markdown({ base: markdownLanguage, codeLanguages: languages }),
        keymap.of([...closeBracketsKeymap, ...defaultKeymap, ...historyKeymap, indentWithTab]),
        EditorView.lineWrapping,
        readonlyCompartment.of(readonlyExtension(options.readonly ?? false)),
        placeholderCompartment.of(placeholderExtension(options.placeholder ?? '')),
        EditorView.updateListener.of((update) => {
          if (update.docChanged) {
            // 用增量方式维护全文缓存，避免长文档每次按键都做一次
            // O(n) 的 doc.toString() 全量拷贝
            textCache = applyChanges(textCache, update.changes)
            options.onChange?.(textCache)
          }
          if (update.selectionSet) {
            const range = update.state.selection.main
            options.onSelectionChange?.(update.state.sliceDoc(range.from, range.to))
          }
        }),
      ],
    })
    view.value = new EditorView({ state, parent })
    textCache = state.doc.toString()
  })

  onBeforeUnmount(() => {
    view.value?.destroy()
    view.value = null
  })

  /**
   * 取当前全文。
   *
   * 直接返回增量维护的缓存，不调用 `doc.toString()` ——
   * 后者是 O(n) 全量拷贝，而编辑页的 watch 每次按键都会取一次全文，
   * 长文档下足以造成明显的输入延迟。
   *
   * 缓存的正确性由 updateListener 保证：所有内容变更都经过 CodeMirror 的
   * dispatch，而 dispatch 一定会触发 updateListener。
   */
  function getValue(): string {
    return textCache
  }

  /** 取当前选中文本。 */
  function getSelection(): string {
    const current = view.value
    if (!current) {
      return ''
    }
    const range = current.state.selection.main
    return current.state.sliceDoc(range.from, range.to)
  }

  /** 替换当前选区。 */
  function replaceSelection(text: string, cursor?: number): void {
    const current = view.value
    if (!current) {
      return
    }
    const range = current.state.selection.main
    const position = cursor ?? text.length
    current.dispatch({
      changes: { from: range.from, to: range.to, insert: text },
      selection: { anchor: range.from + position },
    })
    current.focus()
  }

  /** 把光标移到指定位置并聚焦。 */
  function focusAt(position: number): void {
    const current = view.value
    if (!current) {
      return
    }
    const max = current.state.doc.length
    const target = Math.max(0, Math.min(position, max))
    current.dispatch({ selection: { anchor: target } })
    current.focus()
  }

  /** 整体替换文档内容。 */
  function setValue(value: string): void {
    const current = view.value
    if (!current) {
      return
    }
    if (textCache === value) {
      return
    }
    current.dispatch({
      changes: { from: 0, to: current.state.doc.length, insert: value },
    })
  }

  /** 切换只读态。 */
  function setReadonly(readonly: boolean): void {
    const current = view.value
    if (!current) {
      return
    }
    current.dispatch({ effects: readonlyCompartment.reconfigure(readonlyExtension(readonly)) })
  }

  /** 切换占位提示。 */
  function setPlaceholder(text: string): void {
    const current = view.value
    if (!current) {
      return
    }
    current.dispatch({ effects: placeholderCompartment.reconfigure(placeholderExtension(text)) })
  }

  /** 聚焦编辑器。 */
  function focus(): void {
    view.value?.focus()
  }

  return {
    view,
    getValue,
    getSelection,
    replaceSelection,
    focusAt,
    setValue,
    setReadonly,
    setPlaceholder,
    focus,
  }
}
