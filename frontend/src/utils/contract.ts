/**
 * 接口契约相关的纯函数工具。
 *
 * 这些函数集中处理后端契约中的「口径陷阱」（§6.5.4），
 * 避免每个组件各写一遍导致口径不一致。
 */

import type { SearchItemOut, SpaceBrief, TreeNodeOut } from '@/api/types'

/**
 * 根节点的标识。
 *
 * 建库时后端会自动插入一个 `identify = "root"` 的根节点作为挂载点。
 * 它是真实文档，会计入 `doc_count` / `total` / 搜索命中，
 * 但不应作为可见条目展示给用户。
 */
export const ROOT_IDENTIFY = 'root'

/** 判断文档是否为根节点。 */
export function isRootNode(node: { identify: string }): boolean {
  return node.identify === ROOT_IDENTIFY
}

/**
 * 从文档树中剥离根节点，返回顶层可见节点列表。
 *
 * 后端的树结构是「根节点 → 顶层文档」两层，根节点是唯一顶层节点。
 * 剥离后返回根节点的 children；若树结构异常（无根节点）则返回原树。
 */
export function stripRootNode(tree: TreeNodeOut[]): TreeNodeOut[] {
  const root = tree.find(isRootNode)
  if (!root) {
    return tree
  }
  return root.children
}

/**
 * 修正文档库计数。
 *
 * `doc_count` 含根节点，展示时减 1（最小为 0，避免新建空库出现负数）。
 */
export function fixDocCount(count: number): number {
  return Math.max(0, count - 1)
}

/**
 * 过滤掉根节点相关的搜索结果。
 *
 * 根节点的展示名是「空白文档」而非 `root`（`root` 是它的 identify，
 * 而搜索结果里不携带 identify 字段），因此按名称过滤并不可靠。
 *
 * 可靠的判定依据是 `parent_id`：根节点是树中唯一 `parent_id = 0` 的节点
 * （正常文档都挂在根节点之下，父 id 大于 0）。
 */
export function filterRootSearchItems(items: SearchItemOut[]): SearchItemOut[] {
  return items.filter((item) => item.document_name !== ROOT_IDENTIFY && item.parent_id !== 0)
}

/**
 * 修正文档库列表项的文档数。
 */
export function fixSpaceDocCount(space: SpaceBrief): number {
  return fixDocCount(space.doc_count)
}

/**
 * 在文档树中按 id 查找节点（含递归）。
 */
export function findTreeNode(tree: TreeNodeOut[], documentId: number): TreeNodeOut | null {
  for (const node of tree) {
    if (node.document_id === documentId) {
      return node
    }
    const found = findTreeNode(node.children, documentId)
    if (found) {
      return found
    }
  }
  return null
}

/**
 * 收集节点的所有后代 id。
 *
 * 用于删除前预览影响范围，或拖拽时判断「能否移到此处」。
 */
export function collectDescendantIds(node: TreeNodeOut): number[] {
  const ids: number[] = []
  for (const child of node.children) {
    ids.push(child.document_id)
    ids.push(...collectDescendantIds(child))
  }
  return ids
}

/**
 * 判断目标节点是否位于给定节点的子树内。
 *
 * 用于拖拽的环校验：把节点拖进自己的后代里会形成环，后端也会拒绝，
 * 前端提前拦截能给出更友好的提示。
 */
export function isDescendantOf(node: TreeNodeOut, targetId: number): boolean {
  return collectDescendantIds(node).includes(targetId)
}

/**
 * 清理搜索摘要中的 Markdown 标记。
 *
 * 后端 `build_snippet` 从 Markdown 源码截取摘要，会带上 `#`、`-`、`|`
 * 等标记符号，直接展示给用户不够干净。此处做一层轻量清理：
 * - 去掉标题标记（`#` ~ `######`）；
 * - 去掉表格分隔行（`|---|---|`）；
 * - 去掉围栏代码块的 ``` 标记；
 * - 去掉行首的列表 / 引用标记。
 *
 * 注意：后端摘要把换行压成了空格（`re.sub(r"\s+", " ")`），
 * 因此这里的清理必须能处理「单行内含多行内容」的情况，
 * 不能依赖行首锚点来定位标题标记。
 *
 * 只做视觉清理，不改变文本语义，也不做完整的 Markdown 解析。
 */
export function cleanSnippet(text: string): string {
  if (!text) {
    return ''
  }
  return (
    text
      // 表格分隔行：`| --- | --- |` 或 `---`
      .replace(/(\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*)/g, ' ')
      // 围栏代码块标记
      .replace(/```[a-zA-Z0-9+#-]*/g, '')
      // 标题标记（可能是多个连续出现）
      .replace(/#{1,6}\s*/g, '')
      // 行首的列表 / 引用标记
      .replace(/^\s{0,3}[-*+]\s+/gm, '')
      .replace(/^\s{0,3}>\s?/gm, '')
      // 表格竖线转为空格
      .replace(/\|/g, ' ')
      .replace(/\s+/g, ' ')
      .trim()
  )
}

/** 格式化文件大小为可读文本。 */
export function formatFileSize(bytes: number): string {
  if (!bytes || bytes <= 0) {
    return '0 B'
  }
  const units = ['B', 'KB', 'MB', 'GB']
  const exponent = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
  const value = bytes / 1024 ** exponent
  return `${value.toFixed(exponent === 0 ? 0 : 1)} ${units[exponent]}`
}

/** 格式化时间戳为「相对时间」，超过 7 天则显示日期。 */
export function formatRelativeTime(value: string | null): string {
  if (!value) {
    return '—'
  }
  const timestamp = new Date(value).getTime()
  if (Number.isNaN(timestamp)) {
    return '—'
  }
  const diff = Date.now() - timestamp
  const minute = 60 * 1000
  const hour = 60 * minute
  const day = 24 * hour

  if (diff < minute) {
    return '刚刚'
  }
  if (diff < hour) {
    return `${Math.floor(diff / minute)} 分钟前`
  }
  if (diff < day) {
    return `${Math.floor(diff / hour)} 小时前`
  }
  if (diff < 7 * day) {
    return `${Math.floor(diff / day)} 天前`
  }
  return new Date(timestamp).toLocaleDateString('zh-CN')
}
