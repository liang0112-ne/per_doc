/**
 * 文档树节点的拖拽事件处理 —— 组合式函数。
 *
 * 从 `DocTreeNode.vue` 拆出来的原因（前端规则 §13）：
 * 拖拽的 DOM 事件处理（start / end / over / drop）与落点位置判定
 * 占了组件近三分之一篇幅，且与「重命名 / 删除」这些管理动作互不相干。
 *
 * ★ 拖拽状态仍由父组件（`DocTree.vue`）集中持有：
 * 落点高亮需要「当前唯一的目标节点」，若各节点各存一份，
 * 鼠标从 A 移到 B 时 A 会残留高亮。因此本模块只负责
 * 「把 DOM 事件翻译成回调」，状态归父组件。
 *
 * 落点判定规则（与常见文件树一致）：
 * - 指针落在行的上半部分 → `before`（同级插入到该节点之前）
 * - 落在下半部分 → `after`（同级插入到该节点之后）
 * - 落在中间窄带 → `inside`（成为该节点的子节点）
 */

/** 拖拽落点位置。 */
export type DropPosition = 'before' | 'inside' | 'after'

/** 拖拽经过的事件载荷。 */
export interface DragOverPayload {
  /** 当前悬停的落点目标 id。 */
  targetId: number
  /** 落点位置。 */
  position: DropPosition
}

/** 拖拽放下的事件载荷。 */
export interface DropPayload {
  /** 被拖动的节点 id。 */
  draggedId: number
  /** 落点目标 id。 */
  targetId: number
  /** 落点位置。 */
  position: DropPosition
}

/** 拖拽事件处理的输入。 */
export interface DragOptions {
  /** 是否允许拖拽。 */
  draggable: boolean
  /** 当前节点的 id。 */
  nodeId: number
  /** 是否正在行内重命名（重命名时禁拖拽）。 */
  isRenaming: () => boolean
  /** 拖拽开始回调。 */
  onStart: (id: number) => void
  /** 拖拽结束回调。 */
  onEnd: () => void
  /** 悬停回调。 */
  onOver: (payload: DragOverPayload) => void
  /** 放下回调。 */
  onDrop: (payload: DropPayload) => void
}

/** 拖拽事件处理的输出。 */
export interface DragHandlers {
  /** 拖拽开始处理。 */
  onDragStart: (event: DragEvent) => void
  /** 拖拽结束处理。 */
  onDragEnd: () => void
  /** 拖拽经过处理。 */
  onDragOver: (event: DragEvent) => void
  /** 放置处理。 */
  onDrop: (event: DragEvent) => void
}

/** 拖拽落点判定的高度占比：上下各 25% 为 before / after，中间 50% 为 inside。 */
const EDGE_RATIO = 0.25

/**
 * 计算落点位置。
 *
 * 以行的垂直中线为界：上半 25% 为 before，中间 50% 为 inside，
 * 下半 25% 为 after。
 */
export function resolveDropPosition(event: DragEvent): DropPosition {
  const target = event.currentTarget as HTMLElement | null
  if (!target) {
    return 'inside'
  }
  const rect = target.getBoundingClientRect()
  const ratio = (event.clientY - rect.top) / rect.height
  if (ratio < EDGE_RATIO) {
    return 'before'
  }
  if (ratio > 1 - EDGE_RATIO) {
    return 'after'
  }
  return 'inside'
}

/**
 * 创建拖拽事件处理。
 *
 * @param options 拖拽开关、当前节点 id 与事件回调
 */
export function useTreeDrag(options: DragOptions): DragHandlers {
  /** 拖拽开始。 */
  function onDragStart(event: DragEvent): void {
    if (!options.draggable || options.isRenaming()) {
      event.preventDefault()
      return
    }
    if (event.dataTransfer) {
      event.dataTransfer.effectAllowed = 'move'
      // Firefox 需要设置数据才会触发拖拽
      event.dataTransfer.setData('text/plain', String(options.nodeId))
    }
    options.onStart(options.nodeId)
  }

  /** 拖拽结束。 */
  function onDragEnd(): void {
    options.onEnd()
  }

  /** 拖拽经过：更新落点提示。 */
  function onDragOver(event: DragEvent): void {
    if (!options.draggable) {
      return
    }
    event.preventDefault()
    if (event.dataTransfer) {
      event.dataTransfer.dropEffect = 'move'
    }
    options.onOver({
      targetId: options.nodeId,
      position: resolveDropPosition(event),
    })
  }

  /** 放置。 */
  function onDrop(event: DragEvent): void {
    if (!options.draggable) {
      return
    }
    event.preventDefault()
    event.stopPropagation()
    const raw = event.dataTransfer?.getData('text/plain')
    const draggedId = Number(raw)
    if (!Number.isFinite(draggedId) || draggedId <= 0) {
      return
    }
    options.onDrop({
      draggedId,
      targetId: options.nodeId,
      position: resolveDropPosition(event),
    })
  }

  return { onDragStart, onDragEnd, onDragOver, onDrop }
}
