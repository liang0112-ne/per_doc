/**
 * 编辑器动作 —— 「选区文本 → 替换文本」的纯函数集合。
 *
 * 为什么抽成纯函数：
 * 工具栏按钮的语义（加粗要包什么符号、表格长什么样）本质是字符串变换，
 * 与 CodeMirror 的具体实现无关。抽出来后可在无 DOM 环境直接断言，
 * 也让「内置按钮」与「插槽扩展」共用同一套语义 —— 两者都只产出待插入文本。
 *
 * 与 `plugins/base.ts` 的 `ToolbarExtension` 的关系：
 * 插槽扩展的 `execute(context)` 返回字符串，本模块的动作返回 `TextEdit`
 * （文本 + 光标落点），两者在编辑器组件内统一转成「替换选区」。
 */

/** 一次文本替换：替换选区为 `text`，并把光标放到 `cursor`（相对替换起点）。 */
export interface TextEdit {
  /** 替换后的文本 */
  text: string
  /** 光标相对替换起点的偏移 */
  cursor: number
}

/**
 * 内置工具栏动作。
 *
 * `compute` 只吃「当前选区」，不依赖编辑器实例 —— 这样插槽扩展
 * 只需产出字符串，本地动作只需产出 `TextEdit`，两者可共存于同一工具栏。
 */
export interface EditorAction {
  /** 动作唯一 key */
  key: string
  /** Element Plus 图标组件名 */
  icon: string
  /** 悬浮提示 */
  tooltip: string
  /** 分组，用于工具栏渲染时插入分隔线 */
  group: 'format' | 'block' | 'insert'
  /** 根据选区计算替换内容 */
  compute: (selection: string) => TextEdit
}

/**
 * 用前后缀包裹选区（粗体 / 斜体 / 行内代码）。
 *
 * 已包裹时再执行一次会「解包」—— 用户连续点同一个按钮时不应叠加符号。
 */
export function wrapInline(selection: string, marker: string): TextEdit {
  if (!selection) {
    // 无选区时插入一对空标记，光标停在中间，便于直接输入
    return { text: marker + marker, cursor: marker.length }
  }
  if (
    selection.length >= marker.length * 2 &&
    selection.startsWith(marker) &&
    selection.endsWith(marker)
  ) {
    const inner = selection.slice(marker.length, selection.length - marker.length)
    return { text: inner, cursor: inner.length }
  }
  return { text: `${marker}${selection}${marker}`, cursor: marker.length + selection.length }
}

/**
 * 给选区每一行加行首前缀（引用 / 列表 / 任务列表）。
 *
 * @param selection 选区文本
 * @param prefix 行首前缀；为函数时按行序号生成（有序列表需要递增序号）
 */
export function prefixLines(
  selection: string,
  prefix: string | ((line: string, index: number) => string),
): TextEdit {
  const resolve = (line: string, index: number): string =>
    typeof prefix === 'function' ? prefix(line, index) : prefix

  if (!selection) {
    const head = resolve('', 0)
    return { text: head, cursor: head.length }
  }

  const lines = selection.split('\n')
  const text = lines.map((line, index) => `${resolve(line, index)}${line}`).join('\n')
  return { text, cursor: text.length }
}

/** 插入分隔线。 */
export function insertHorizontalRule(): TextEdit {
  return { text: '\n\n---\n\n', cursor: 5 }
}

/** 插入围栏代码块。 */
export function insertCodeBlock(language = ''): TextEdit {
  const fence = `\`\`\`${language}\n\n\`\`\``
  return { text: fence, cursor: language.length + 4 }
}

/**
 * 插入表格。
 *
 * @param rows 数据行数（不含表头）
 * @param columns 列数
 */
export function insertTable(rows = 3, columns = 3): TextEdit {
  const safeRows = Math.max(1, rows)
  const safeColumns = Math.max(1, columns)
  const header = `| ${Array.from({ length: safeColumns }, (_, i) => `列${i + 1}`).join(' | ')} |`
  const divider = `| ${Array.from({ length: safeColumns }, () => '------').join(' | ')} |`
  const body = Array.from(
    { length: safeRows },
    () => `| ${Array.from({ length: safeColumns }, () => ' ').join(' | ')} |`,
  )
  const text = [header, divider, ...body].join('\n')
  return { text, cursor: text.length }
}

/**
 * 插入链接。
 *
 * 光标落在 URL 括号内，用户可直接粘贴地址。
 */
export function insertLink(text: string, url: string): TextEdit {
  const body = `[${text}](${url})`
  return { text: body, cursor: text.length + 3 }
}

/** 插入图片。 */
export function insertImage(alt: string, url: string): TextEdit {
  const body = `![${alt}](${url})`
  return { text: body, cursor: alt.length + 4 }
}

/** 内置工具栏动作定义。 */
export const BUILTIN_ACTIONS: EditorAction[] = [
  {
    key: 'bold',
    icon: 'EditPen',
    tooltip: '粗体',
    group: 'format',
    compute: (selection) => wrapInline(selection, '**'),
  },
  {
    key: 'italic',
    icon: 'Brush',
    tooltip: '斜体',
    group: 'format',
    compute: (selection) => wrapInline(selection, '*'),
  },
  {
    key: 'heading',
    icon: 'Memo',
    tooltip: '标题',
    group: 'format',
    compute: (selection) => prefixLines(selection, '## '),
  },
  {
    key: 'code',
    icon: 'Cpu',
    tooltip: '行内代码',
    group: 'format',
    compute: (selection) => wrapInline(selection, '`'),
  },
  {
    key: 'quote',
    icon: 'ChatLineSquare',
    tooltip: '引用',
    group: 'block',
    compute: () => prefixLines('', '> '),
  },
  {
    key: 'ul',
    icon: 'List',
    tooltip: '无序列表',
    group: 'block',
    compute: (selection) => prefixLines(selection, '- '),
  },
  {
    key: 'ol',
    icon: 'Finished',
    tooltip: '有序列表',
    group: 'block',
    compute: (selection) => prefixLines(selection, (_line, index) => `${index + 1}. `),
  },
  {
    key: 'task',
    icon: 'Tickets',
    tooltip: '任务列表',
    group: 'block',
    compute: (selection) => prefixLines(selection, '- [ ] '),
  },
  {
    key: 'codeblock',
    icon: 'DocumentCopy',
    tooltip: '代码块',
    group: 'block',
    compute: () => insertCodeBlock(),
  },
  {
    key: 'table',
    icon: 'Grid',
    tooltip: '表格',
    group: 'insert',
    compute: () => insertTable(),
  },
  {
    key: 'hr',
    icon: 'Minus',
    tooltip: '分割线',
    group: 'insert',
    compute: () => insertHorizontalRule(),
  },
  {
    key: 'link',
    icon: 'Link',
    tooltip: '链接',
    group: 'insert',
    compute: (selection) => insertLink(selection || '链接文字', 'https://'),
  },
  {
    key: 'image',
    icon: 'Picture',
    tooltip: '图片',
    group: 'insert',
    compute: (selection) => insertImage(selection || '图片', ''),
  },
]
