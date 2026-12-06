/**
 * 后台页的写操作编排（F14）。
 *
 * 从 `AdminView.vue` 拆出：本模块承载「弹确认框 → 调接口 → 提示 → 刷新」
 * 这类动作序列，页面组件只负责模板与 Tab 编排。
 *
 * 与 `useAdmin.ts` 的分工：
 * - `useAdmin.ts` 只做「取数 + 写接口 + 状态维护」，不弹提示；
 * - 本模块负责交互决策（确认框、成功/失败提示、级联刷新），
 *   并把 401 / 403 统一转成「无权限」信号交给页面。
 */

import { ElMessage, ElMessageBox } from 'element-plus'

import { useAdmin } from '@/composables/useAdmin'
import type { AdminSpaceOut } from '@/api/types'

/** 后台页动作编排。 */
export interface AdminActions {
  /** 删除文档库。 */
  removeSpace: (space: AdminSpaceOut) => Promise<void>
  /** 新建用户。 */
  createUser: (payload: {
    account: string
    password: string
    email?: string | null
    real_name?: string
  }) => Promise<void>
  /** 启用 / 禁用用户。 */
  setUserStatus: (memberId: number, status: number) => Promise<void>
  /** 重置用户密码。 */
  resetPassword: (memberId: number, password: string) => Promise<void>
  /** 授予 / 撤销管理员资格。 */
  setAdmin: (memberId: number, isAdmin: boolean) => Promise<void>
  /** 删除用户。 */
  removeUser: (memberId: number, account: string) => Promise<void>
  /** 保存配置。 */
  saveOptions: (values: Record<string, string>) => Promise<void>
  /**
   * 清理指定时间之前的操作日志。
   *
   * @param before 时间下界（ISO 字符串）
   * @param dryRun 为 true 时只统计不删除（先让管理员看到会删多少）
   */
  cleanupLogs: (before: string, dryRun?: boolean) => Promise<void>
  /** 重建全文索引。 */
  rebuildIndex: () => Promise<void>
}

/**
 * 创建后台页动作编排。
 *
 * @param admin 后台状态（由 `useAdmin()` 提供）
 * @param reloadUsers 用户列表刷新函数
 * @param reloadSpaces 文档库列表刷新函数
 * @param reloadStats 统计刷新函数
 * @param reloadLogs 日志列表刷新函数
 * @param onPermissionDenied 无权限回调（页面据此展示提示）
 */
export function useAdminActions(
  admin: ReturnType<typeof useAdmin>,
  reloadUsers: () => Promise<void>,
  reloadSpaces: () => Promise<void>,
  reloadStats: () => Promise<void>,
  reloadLogs: () => Promise<void>,
  onPermissionDenied: () => void,
): AdminActions {
  /** 统一处理接口错误：401 / 403 归为「无权限」。 */
  function handleError(error: unknown, fallback: string): void {
    const status = (error as { status?: number } | null)?.status
    if (status === 401 || status === 403) {
      onPermissionDenied()
      return
    }
    ElMessage.error(error instanceof Error ? error.message : fallback)
  }

  /** 删除文档库。 */
  async function removeSpace(space: AdminSpaceOut): Promise<void> {
    const ok = await admin.removeSpace(space.space_id)
    if (!ok) {
      handleError(null, '删除文档库失败')
      return
    }
    ElMessage.success('文档库已删除')
    await reloadSpaces()
    await reloadStats()
  }

  /** 新建用户。 */
  async function createUser(payload: {
    account: string
    password: string
    email?: string | null
    real_name?: string
  }): Promise<void> {
    const user = await admin.createUser(payload)
    if (!user) {
      handleError(null, '新建用户失败')
      return
    }
    ElMessage.success(`用户「${user.account}」已创建`)
    await reloadUsers()
    await reloadStats()
  }

  /** 启用 / 禁用用户。 */
  async function setUserStatus(memberId: number, status: number): Promise<void> {
    const ok = await admin.setUserStatus(memberId, status)
    if (!ok) {
      handleError(null, '用户状态修改失败')
      return
    }
    ElMessage.success(status === 1 ? '用户已禁用' : '用户已启用')
    await reloadUsers()
    await reloadStats()
  }

  /** 重置用户密码。 */
  async function resetPassword(memberId: number, password: string): Promise<void> {
    const ok = await admin.resetPassword(memberId, password)
    if (!ok) {
      handleError(null, '重置密码失败')
      return
    }
    ElMessage.success('密码已重置')
  }

  /** 授予 / 撤销管理员资格。 */
  async function setAdmin(memberId: number, isAdmin: boolean): Promise<void> {
    const ok = await admin.setAdmin(memberId, isAdmin)
    if (!ok) {
      handleError(null, '管理员资格修改失败')
      return
    }
    ElMessage.success(isAdmin ? '已授予管理员资格' : '已撤销管理员资格')
    await reloadUsers()
  }

  /** 删除用户。 */
  async function removeUser(memberId: number, account: string): Promise<void> {
    try {
      await ElMessageBox.confirm(
        `确定要删除用户「${account}」吗？该用户创建的文档库、文档与历史版本会转移给当前管理员，内容不会丢失。`,
        '删除用户',
        { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return
    }
    const ok = await admin.removeUser(memberId)
    if (!ok) {
      handleError(null, '删除用户失败')
      return
    }
    ElMessage.success(`用户「${account}」已删除`)
    await reloadUsers()
    await reloadStats()
  }

  /** 保存配置。 */
  async function saveOptions(values: Record<string, string>): Promise<void> {
    const ok = await admin.saveOptions(values)
    if (!ok) {
      handleError(null, '配置保存失败')
      return
    }
    ElMessage.success('配置已保存')
    // 配置里的站点名 / 公告会影响顶栏与首页公告，需同步刷新公开配置
    const { useAppStore } = await import('@/stores/app')
    await useAppStore().loadOptions()
  }

  /**
   * 清理指定时间之前的操作日志。
   *
   * 两步走：先试运行（`dry_run`）看看会删多少，再由管理员决定是否真删。
   * 误删日志无法恢复，所以接口本身也只支持按时间下界清理。
   */
  async function cleanupLogs(before: string, dryRun = false): Promise<void> {
    const deleted = await admin.cleanupLogs(before, dryRun)
    if (deleted < 0) {
      handleError(null, '日志清理失败')
      return
    }
    ElMessage.success(dryRun ? `将清理 ${deleted} 条日志` : `已清理 ${deleted} 条日志`)
    if (!dryRun) {
      await reloadLogs()
    }
  }

  /** 重建全文索引。 */
  async function rebuildIndex(): Promise<void> {
    try {
      await ElMessageBox.confirm(
        '索引是派生数据，重建会重新扫描全部文档正文。数据量大时可能耗时较久，确定要重建吗？',
        '重建全文索引',
        { confirmButtonText: '重建', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return
    }
    const ok = await admin.rebuildIndex()
    if (!ok) {
      handleError(null, '索引重建失败')
      return
    }
    ElMessage.success('全文索引已重建')
    await reloadStats()
  }

  return {
    removeSpace,
    createUser,
    setUserStatus,
    resetPassword,
    setAdmin,
    removeUser,
    saveOptions,
    cleanupLogs,
    rebuildIndex,
  }
}
