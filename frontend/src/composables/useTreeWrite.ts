/**
 * 文档树的写操作 —— 组合式函数。
 *
 * 与 `useReaderWrite.ts` 的分工：
 * - 本模块管「树结构的变更」（新建 / 重命名 / 删除 / 移动排序），
 *   阅读页与编辑页都要用，故独立出来，避免两处各写一遍；
 * - `useReaderWrite.ts` 管「只属于阅读页的写操作」（导出 PDF）。
 *
 * 拆开的原因：合并后单文件超过 300 行的上限（前端规则 §13），
 * 且树的写操作在两个页面里的行为完全一致 —— 复制一份必然漂移。
 *
 * 职责边界：
 * - 只调 `@/api` 的接口，不直接触碰 store 内部状态；
 * - 每次写操作后重新拉取整棵树，保证前端与服务端结构一致
 *   （本地排序推算是不可靠的，展开态、序号都由服务端裁定）。
 */

import { ElMessage, ElMessageBox } from 'element-plus'

import {
  createDocument as createDocumentApi,
  deleteDocument as deleteDocumentApi,
  moveDocument as moveDocumentApi,
  renameDocument as renameDocumentApi,
} from '@/api'
import { useDocumentStore } from '@/stores/document'
import { useSpacesStore } from '@/stores/spaces'

/** 树的写操作接口。 */
export interface TreeWriteState {
  /** 新建子文档。 */
  createDoc: (key: string, parentId: number) => Promise<number | null>
  /** 重命名文档。 */
  renameDoc: (key: string, id: number, name: string) => Promise<boolean>
  /** 删除文档。 */
  removeDoc: (key: string, id: number, name: string, descendants?: number) => Promise<void>
  /** 移动 / 排序文档。 */
  moveDoc: (key: string, id: number, parentId: number, order: number | null) => Promise<void>
}

/**
 * 创建树的写操作集合。
 */
export function useTreeWrite(): TreeWriteState {
  const spacesStore = useSpacesStore()
  const documentStore = useDocumentStore()

  /**
   * 新建子文档。
   *
   * @returns 新文档 id；用户取消或失败时返回 ``null``
   */
  async function createDoc(key: string, parentId: number): Promise<number | null> {
    let name: string
    try {
      const result = await ElMessageBox.prompt('请输入文档名称', '新建文档', {
        confirmButtonText: '创建',
        cancelButtonText: '取消',
        inputValidator: (value: string) => (value && value.trim() ? true : '名称不能为空'),
      })
      name = result.value.trim()
    } catch {
      // 用户取消
      return null
    }

    try {
      const created = await createDocumentApi(key, { document_name: name, parent_id: parentId })
      await spacesStore.loadTree(key)
      ElMessage.success('文档已创建')
      return created.document_id
    } catch {
      ElMessage.error('创建失败')
      return null
    }
  }

  /**
   * 重命名文档。
   *
   * 走专用的 `PATCH .../rename` 接口而非通用的 `PUT .../documents/{id}`：
   * 后者的乐观锁要求客户端携带 version，而改名入口在文档树上，
   * 树上的 version 可能已过期（例如该文档正在别处编辑），
   * 强制校验 version 会让用户「只想改个名字」却被 409 拒绝。
   *
   * ★ 改名后必须同步编辑器的版本号：
   * 后端改名会自增 version，而编辑页 store 里缓存的是旧 version。
   * 不同步的话，用户接着保存正文就会带着过期 version 撞 409，
   * 表现为「刚改完名字，正文就存不进去了」。
   *
   * @returns 是否重命名成功
   */
  async function renameDoc(key: string, id: number, name: string): Promise<boolean> {
    const trimmed = name.trim()
    if (!trimmed) {
      ElMessage.warning('文档名称不能为空')
      return false
    }
    try {
      const updated = await renameDocumentApi(key, id, { document_name: trimmed })
      await spacesStore.loadTree(key)
      // 同步编辑态的版本号与文档名（该文档正开着编辑页时）
      documentStore.applyRenamed(id, updated.document_name, updated.version)
      ElMessage.success('已重命名')
      return true
    } catch {
      ElMessage.error('重命名失败')
      return false
    }
  }

  /** 删除文档（含全部子文档）。 */
  async function removeDoc(
    key: string,
    id: number,
    name: string,
    descendants = 0,
  ): Promise<void> {
    // 确认文案要给出**具体的影响面**（连带删掉几篇），
    // 而不是一句模糊的「其所有子文档也会一并删除」
    const impact =
      descendants > 0
        ? `其下的 ${descendants} 篇子文档也会一并删除，共 ${descendants + 1} 篇文档受影响，且无法恢复。`
        : '删除后无法恢复。'
    try {
      await ElMessageBox.confirm(`确定要删除「${name}」吗？${impact}`, '删除文档', {
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        type: 'warning',
      })
    } catch {
      // 用户取消
      return
    }

    try {
      const result = await deleteDocumentApi(key, id)
      await spacesStore.loadTree(key)
      ElMessage.success(`已删除 ${result.removed} 个节点`)
    } catch {
      ElMessage.error('删除失败')
    }
  }

  /** 移动 / 排序文档。 */
  async function moveDoc(
    key: string,
    id: number,
    parentId: number,
    order: number | null,
  ): Promise<void> {
    if (parentId < 0) {
      ElMessage.warning('不能把文档移动到它自己的子节点下')
      return
    }
    try {
      await moveDocumentApi(key, id, { parent_id: parentId, order })
      await spacesStore.loadTree(key)
      ElMessage.success('移动成功')
    } catch {
      ElMessage.error('移动失败')
      // 树结构可能已与服务端不一致，重新拉取以回到一致状态
      await spacesStore.loadTree(key)
    }
  }

  return {
    createDoc,
    renameDoc,
    removeDoc,
    moveDoc,
  }
}
