/**
 * 后台管理页的业务逻辑 —— 组合式函数（F14）。
 *
 * 消费后端 B13 的 11 个接口：统计 / 配置读写 / 用户管理 / 文档库管理 / 日志 / 索引重建。
 *
 * 职责边界：
 * - 本模块只做「取数 + 写操作 + 状态维护」，不弹确认框、不弹成功提示 ——
 *   这些属于交互决策，留在组件层；
 * - 组件不直接调 api（前端规则 §3.2 / §13），全部经本模块转发。
 *
 * 权限口径（§6.5.3）：后台准入靠后端的管理员白名单，
 * 非管理员访问时后端返回 401 / 403，由页面统一提示「没有后台管理权限」。
 */

import { ref, type Ref } from 'vue'

import {
  cleanupLogs as cleanupLogsApi,
  createUser as createUserApi,
  deleteAdminSpace as deleteAdminSpaceApi,
  deleteUser as deleteUserApi,
  fetchOptions as fetchOptionsApi,
  fetchPlugins as fetchPluginsApi,
  fetchStats as fetchStatsApi,
  listAdminSpaces as listAdminSpacesApi,
  listLogs as listLogsApi,
  listUsers as listUsersApi,
  rebuildSearchIndex as rebuildSearchIndexApi,
  resetUserPassword as resetUserPasswordApi,
  setUserAdmin as setUserAdminApi,
  updateOptions as updateOptionsApi,
  updateUserStatus as updateUserStatusApi,
} from '@/api'
import type {
  AdminLogOut,
  AdminOptionOut,
  AdminSpaceOut,
  AdminStatsOut,
  AdminUserOut,
  PagedResult,
  PluginSnapshot,
} from '@/api/types'

/** 各 Tab 的分页大小。 */
export const ADMIN_PAGE_SIZE = 20

/** 后台状态。 */
export interface AdminState {
  /** 统计概览。 */
  stats: Ref<AdminStatsOut | null>
  /** 统计加载中。 */
  statsLoading: Ref<boolean>
  /** 配置项列表。 */
  options: Ref<AdminOptionOut[]>
  /** 配置加载中。 */
  optionsLoading: Ref<boolean>
  /** 用户列表。 */
  users: Ref<AdminUserOut[]>
  /** 用户总数。 */
  userTotal: Ref<number>
  /** 用户当前页。 */
  userPage: Ref<number>
  /** 用户加载中。 */
  usersLoading: Ref<boolean>
  /** 文档库列表。 */
  spaces: Ref<AdminSpaceOut[]>
  /** 文档库总数。 */
  spaceTotal: Ref<number>
  /** 文档库当前页。 */
  spacePage: Ref<number>
  /** 文档库加载中。 */
  spacesLoading: Ref<boolean>
  /** 日志列表。 */
  logs: Ref<AdminLogOut[]>
  /** 日志总数。 */
  logTotal: Ref<number>
  /** 日志当前页。 */
  logPage: Ref<number>
  /** 日志加载中。 */
  logsLoading: Ref<boolean>
  /** 插件清单（各插槽已注册的插件）。 */
  plugins: Ref<PluginSnapshot>
  /** 插件清单加载中。 */
  pluginsLoading: Ref<boolean>
  /** 写操作进行中。 */
  busy: Ref<boolean>
  /** 页面级错误信息。 */
  error: Ref<string>
  /** 页面级错误的状态码；0 表示无错误。 */
  errorStatus: Ref<number>
  /** 加载统计概览。 */
  loadStats: () => Promise<void>
  /** 加载配置。 */
  loadOptions: () => Promise<void>
  /** 保存配置。 */
  saveOptions: (values: Record<string, string>) => Promise<boolean>
  /** 加载用户列表。 */
  loadUsers: (page?: number, keyword?: string) => Promise<void>
  /** 新建用户。 */
  createUser: (payload: {
    account: string
    password: string
    email?: string | null
    real_name?: string
  }) => Promise<AdminUserOut | null>
  /** 启用 / 禁用用户。 */
  setUserStatus: (memberId: number, status: number) => Promise<boolean>
  /** 重置用户密码。 */
  resetPassword: (memberId: number, password: string) => Promise<boolean>
  /** 授予 / 撤销管理员资格。 */
  setAdmin: (memberId: number, isAdmin: boolean) => Promise<boolean>
  /** 删除用户。 */
  removeUser: (memberId: number) => Promise<boolean>
  /** 加载插件清单。 */
  loadPlugins: () => Promise<void>
  /** 加载文档库列表。 */
  loadSpaces: (page?: number, keyword?: string) => Promise<void>
  /** 删除文档库。 */
  removeSpace: (spaceId: number) => Promise<boolean>
  /** 加载日志。 */
  loadLogs: (page?: number, filters?: LogFilters) => Promise<void>
  /** 清理指定时间之前的操作日志；返回被删除条数，失败返回 -1。 */
  cleanupLogs: (before: string, dryRun?: boolean) => Promise<number>
  /** 重建全文索引。 */
  rebuildIndex: () => Promise<boolean>
}

/** 日志筛选条件。 */
export interface LogFilters {
  user_id?: number
  action?: string
  start_time?: string
  end_time?: string
}

/** 创建后台状态。 */
export function useAdmin(): AdminState {
  const stats = ref<AdminStatsOut | null>(null)
  const statsLoading = ref(false)

  const options = ref<AdminOptionOut[]>([])
  const optionsLoading = ref(false)

  const users = ref<AdminUserOut[]>([])
  const userTotal = ref(0)
  const userPage = ref(1)
  const usersLoading = ref(false)

  const spaces = ref<AdminSpaceOut[]>([])
  const spaceTotal = ref(0)
  const spacePage = ref(1)
  const spacesLoading = ref(false)

  const logs = ref<AdminLogOut[]>([])
  const logTotal = ref(0)
  const logPage = ref(1)
  const logsLoading = ref(false)

  const plugins = ref<PluginSnapshot>({})
  const pluginsLoading = ref(false)

  const busy = ref(false)
  const error = ref('')
  const errorStatus = ref(0)

  /**
   * 记录错误。
   *
   * 状态码取自 `ApiError`，页面据此区分「无权限」与一般失败 ——
   * 后台准入由管理员白名单判定，非管理员访问会返回 401 / 403。
   */
  function recordError(err: unknown, fallback: string): void {
    const status = (err as { status?: number } | null)?.status ?? 0
    errorStatus.value = status
    error.value = err instanceof Error ? err.message : fallback
  }

  /** 清除错误。 */
  function clearError(): void {
    error.value = ''
    errorStatus.value = 0
  }

  /** 加载统计概览。 */
  async function loadStats(): Promise<void> {
    statsLoading.value = true
    try {
      stats.value = await fetchStatsApi()
      clearError()
    } catch (err) {
      recordError(err, '统计加载失败')
    } finally {
      statsLoading.value = false
    }
  }

  /** 加载配置项。 */
  async function loadOptions(): Promise<void> {
    optionsLoading.value = true
    try {
      const result = await fetchOptionsApi()
      options.value = result.items ?? []
      clearError()
    } catch (err) {
      recordError(err, '配置加载失败')
    } finally {
      optionsLoading.value = false
    }
  }

  /**
   * 保存配置。
   *
   * 只提交「可编辑且被改动」的项 —— 后端按白名单校验，
   * 提交未改动的项没有意义，还可能把只读项写脏。
   */
  async function saveOptions(values: Record<string, string>): Promise<boolean> {
    busy.value = true
    try {
      const result = await updateOptionsApi({ values })
      options.value = result.items ?? []
      clearError()
      return true
    } catch (err) {
      recordError(err, '配置保存失败')
      return false
    } finally {
      busy.value = false
    }
  }

  /** 加载用户列表。 */
  async function loadUsers(page = 1, keyword?: string): Promise<void> {
    usersLoading.value = true
    try {
      const result: PagedResult<AdminUserOut> = await listUsersApi({
        page,
        page_size: ADMIN_PAGE_SIZE,
        ...(keyword ? { keyword } : {}),
      })
      users.value = result.items ?? []
      userTotal.value = result.total ?? 0
      userPage.value = result.page ?? page
      clearError()
    } catch (err) {
      recordError(err, '用户列表加载失败')
      users.value = []
      userTotal.value = 0
    } finally {
      usersLoading.value = false
    }
  }

  /** 新建用户。 */
  async function createUser(payload: {
    account: string
    password: string
    email?: string | null
    real_name?: string
  }): Promise<AdminUserOut | null> {
    busy.value = true
    try {
      const user = await createUserApi(payload)
      clearError()
      return user
    } catch (err) {
      recordError(err, '新建用户失败')
      return null
    } finally {
      busy.value = false
    }
  }

  /** 启用 / 禁用用户。 */
  async function setUserStatus(memberId: number, status: number): Promise<boolean> {
    busy.value = true
    try {
      await updateUserStatusApi(memberId, { status })
      clearError()
      return true
    } catch (err) {
      recordError(err, '用户状态修改失败')
      return false
    } finally {
      busy.value = false
    }
  }

  /** 重置用户密码。 */
  async function resetPassword(memberId: number, password: string): Promise<boolean> {
    busy.value = true
    try {
      await resetUserPasswordApi(memberId, { password })
      clearError()
      return true
    } catch (err) {
      recordError(err, '重置密码失败')
      return false
    } finally {
      busy.value = false
    }
  }

  /** 授予 / 撤销管理员资格。 */
  async function setAdmin(memberId: number, isAdmin: boolean): Promise<boolean> {
    busy.value = true
    try {
      await setUserAdminApi(memberId, isAdmin)
      clearError()
      return true
    } catch (err) {
      recordError(err, '管理员资格修改失败')
      return false
    } finally {
      busy.value = false
    }
  }

  /** 删除用户。 */
  async function removeUser(memberId: number): Promise<boolean> {
    busy.value = true
    try {
      await deleteUserApi(memberId)
      clearError()
      return true
    } catch (err) {
      recordError(err, '删除用户失败')
      return false
    } finally {
      busy.value = false
    }
  }

  /** 加载插件清单。 */
  async function loadPlugins(): Promise<void> {
    pluginsLoading.value = true
    try {
      plugins.value = await fetchPluginsApi()
      clearError()
    } catch (err) {
      recordError(err, '插件清单加载失败')
    } finally {
      pluginsLoading.value = false
    }
  }

  /** 加载文档库列表。 */
  async function loadSpaces(page = 1, keyword?: string): Promise<void> {
    spacesLoading.value = true
    try {
      const result: PagedResult<AdminSpaceOut> = await listAdminSpacesApi({
        page,
        page_size: ADMIN_PAGE_SIZE,
        ...(keyword ? { keyword } : {}),
      })
      spaces.value = result.items ?? []
      spaceTotal.value = result.total ?? 0
      spacePage.value = result.page ?? page
      clearError()
    } catch (err) {
      recordError(err, '文档库列表加载失败')
      spaces.value = []
      spaceTotal.value = 0
    } finally {
      spacesLoading.value = false
    }
  }

  /** 删除文档库。 */
  async function removeSpace(spaceId: number): Promise<boolean> {
    busy.value = true
    try {
      await deleteAdminSpaceApi(spaceId)
      clearError()
      return true
    } catch (err) {
      recordError(err, '删除文档库失败')
      return false
    } finally {
      busy.value = false
    }
  }

  /** 加载操作日志。 */
  async function loadLogs(page = 1, filters?: LogFilters): Promise<void> {
    logsLoading.value = true
    try {
      const result: PagedResult<AdminLogOut> = await listLogsApi({
        page,
        page_size: ADMIN_PAGE_SIZE,
        ...(filters ?? {}),
      })
      logs.value = result.items ?? []
      logTotal.value = result.total ?? 0
      logPage.value = result.page ?? page
      clearError()
    } catch (err) {
      recordError(err, '日志加载失败')
      logs.value = []
      logTotal.value = 0
    } finally {
      logsLoading.value = false
    }
  }

  /**
   * 清理指定时间之前的操作日志。
   *
   * @param before 时间下界（ISO 字符串）
   * @param dryRun 为 true 时只统计不删除
   * @returns 被删除（或将被删除）的条数；失败返回 -1
   */
  async function cleanupLogs(before: string, dryRun = false): Promise<number> {
    busy.value = true
    try {
      const result = await cleanupLogsApi({ before, dry_run: dryRun })
      clearError()
      return result.deleted
    } catch (err) {
      recordError(err, '日志清理失败')
      return -1
    } finally {
      busy.value = false
    }
  }

  /** 重建全文索引。 */
  async function rebuildIndex(): Promise<boolean> {
    busy.value = true
    try {
      await rebuildSearchIndexApi()
      clearError()
      return true
    } catch (err) {
      recordError(err, '索引重建失败')
      return false
    } finally {
      busy.value = false
    }
  }

  return {
    stats,
    statsLoading,
    options,
    optionsLoading,
    users,
    userTotal,
    userPage,
    usersLoading,
    spaces,
    spaceTotal,
    spacePage,
    spacesLoading,
    logs,
    logTotal,
    logPage,
    logsLoading,
    plugins,
    pluginsLoading,
    busy,
    error,
    errorStatus,
    loadStats,
    loadOptions,
    saveOptions,
    loadUsers,
    createUser,
    setUserStatus,
    resetPassword,
    setAdmin,
    removeUser,
    loadPlugins,
    loadSpaces,
    removeSpace,
    loadLogs,
    cleanupLogs,
    rebuildIndex,
  }
}
