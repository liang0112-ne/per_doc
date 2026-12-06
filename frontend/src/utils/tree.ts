/**
 * 文档树操作的纯函数工具。
 *
 * 抽出来单独成文件的原因：这些是**与组件无关**的树算法，
 * 单元测试可以在没有 DOM 的环境下直接验证。
 *
 * 关键约定：
 * - 后端树的顶层是「根节点」，前端用 `stripRootNode` 剥离（见 `contract.ts`）；
 * - 拖拽落点分为三类：某个节点之前（同级插入）、某个节点之后（同级插入）、
 *   某个节点之内（成为其子节点）；
 * - 环校验在拖拽开始时做，避免发出必然被后端拒绝的请求。
 *
 * 与 `contract.ts` 的分工：`contract.ts` 管「后端契约口径修正」
 * （根节点剥离、计数修正、摘要清理），本文件管「树结构算法」。
 */

import type { TreeNodeOut } from '@/api/types'
import { collectDescendantIds } from './contract'

/** 拖拽落点类型。 */
export type DropPosition = 'before' | 'after' | 'inside'

/**
 * 查找节点在树中的位置信息。
 *
 * 拖拽时需要知道目标节点的同级列表与父级 id。
 *
 * @param nodes 树
 * @param documentId 目标节点 id
 * @param siblings 当前层级的节点数组（顶层调用时传入根数组）
 * @param parentId 当前层级的父级 id（顶层为 0）
 */
export function findNodePath(
  nodes: TreeNodeOut[],
  documentId: number,
  siblings: TreeNodeOut[] = nodes,
  parentId = 0,
): { node: TreeNodeOut; siblings: TreeNodeOut[]; parentId: number } | null {
  for (const node of nodes) {
    if (node.document_id === documentId) {
      return { node, siblings, parentId }
    }
    const found = findNodePath(node.children, documentId, node.children, node.document_id)
    if (found) {
      return found
    }
  }
  return null
}

/**
 * 按 id 查找节点（含递归）。
 */
export function findNodeById(nodes: TreeNodeOut[], documentId: number): TreeNodeOut | null {
  const path = findNodePath(nodes, documentId)
  return path ? path.node : null
}

/**
 * 取某个节点的子节点列表。
 */
export function childrenOf(nodes: TreeNodeOut[], documentId: number): TreeNodeOut[] {
  const node = findNodeById(nodes, documentId)
  return node ? node.children : []
}

/**
 * 取某个节点的父级 id。
 *
 * 顶层节点的父级为 0（后端会解析到库根节点）。
 */
export function parentIdOf(nodes: TreeNodeOut[], documentId: number): number {
  const path = findNodePath(nodes, documentId)
  return path ? path.parentId : 0
}

/**
 * 判断目标节点是否位于给定节点的子树内。
 */
export function isDescendantOf(node: TreeNodeOut, targetId: number): boolean {
  return collectDescendantIds(node).includes(targetId)
}

/**
 * 计算同级落点的序号（从 1 开始）。
 *
 * @param siblings 同级节点数组
 * @param referenceId 参照节点 id
 * @param position 落点位置
 * @param movedId 被拖动的节点 id（从同级列表中排除，避免序号错位）
 */
export function computeOrder(
  siblings: TreeNodeOut[],
  referenceId: number,
  position: DropPosition,
  movedId: number,
): number {
  // 排除被拖动的节点自身，避免「拖到自己前面」导致序号错位
  const others = siblings.filter((item) => item.document_id !== movedId)
  const index = others.findIndex((item) => item.document_id === referenceId)
  if (index < 0) {
    return others.length + 1
  }
  return position === 'before' ? index + 1 : index + 2
}

/**
 * 判断一次拖拽是否合法。
 *
 * 规则：
 * 1. 不能拖到自己身上；
 * 2. 不能拖进自己的子树（会形成环，后端也会拒绝）；
 * 3. 目标节点必须存在。
 *
 * @param nodes 完整树
 * @param draggedId 被拖动的节点 id
 * @param targetId 参照节点 id
 * @param position 落点位置
 */
export function canDrop(
  nodes: TreeNodeOut[],
  draggedId: number,
  targetId: number,
  position: DropPosition,
): boolean {
  if (draggedId === targetId) {
    return false
  }
  const dragged = findNodeById(nodes, draggedId)
  const target = findNodeById(nodes, targetId)
  if (!dragged || !target) {
    return false
  }
  // 拖进自己的子树会成环
  if (position === 'inside' && isDescendantOf(dragged, targetId)) {
    return false
  }
  return true
}

/**
 * 把树按 id 展开为「id → 节点」映射，便于快速查父级与同级。
 */
export function indexTree(nodes: TreeNodeOut[]): Map<number, TreeNodeOut> {
  const map = new Map<number, TreeNodeOut>()
  const walk = (list: TreeNodeOut[]) => {
    for (const node of list) {
      map.set(node.document_id, node)
      walk(node.children)
    }
  }
  walk(nodes)
  return map
}

/**
 * 收集树中所有节点的 id。
 */
export function collectAllIds(nodes: TreeNodeOut[]): number[] {
  const ids: number[] = []
  for (const node of nodes) {
    ids.push(node.document_id)
    ids.push(...collectAllIds(node.children))
  }
  return ids
}
