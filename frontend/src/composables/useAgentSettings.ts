/**
 * 智能体配置的业务逻辑 —— 组合式函数（AG15 / M1）。
 *
 * 消费后端 `/api/admin/agent/*` 的 7 个接口：
 * 模型档案的增删改查 + 连通性测试，5 个配置分组的读写。
 *
 * 职责边界（与 `useAdmin` 一致）：
 * - 本模块只做「取数 + 写操作 + 状态维护」，不弹提示 —— 那是组件层的事；
 * - 组件不直接调 api（前端规则 §3.2 / §13），全部经本模块转发。
 *
 * **为什么单独成模块而不是塞进 `useAdmin`**：智能体配置是独立的功能域，
 * 且 M3.5 之后还要挂 Skills 管理、M6 要挂检索调参 ——
 * 混进 `useAdmin` 会让它变成一个什么都管的大模块。
 */

import { computed, ref, type Ref } from 'vue'

import {
  deleteAgentProfile as deleteAgentProfileApi,
  fetchAgentSettings as fetchAgentSettingsApi,
  listAgentProfiles as listAgentProfilesApi,
  saveAgentProfile as saveAgentProfileApi,
  testAgentProfile as testAgentProfileApi,
  testAgentProfileDraft as testAgentProfileDraftApi,
  updateAgentSettings as updateAgentSettingsApi,
} from '@/api'
import type {
  AgentProfile,
  AgentProfilePayload,
  AgentProfileTestResult,
} from '@/api/agentSettings'

/** 智能体配置状态。 */
export interface AgentSettingsState {
  /** 模型档案列表。 */
  profiles: Ref<AgentProfile[]>
  /** 档案列表加载中。 */
  profilesLoading: Ref<boolean>
  /** 分组配置（键为分组名）。 */
  groups: Ref<Record<string, Record<string, unknown>>>
  /** 分组配置加载中。 */
  groupsLoading: Ref<boolean>
  /** 写操作进行中。 */
  busy: Ref<boolean>
  /** 最近一次连通性测试结果。 */
  lastTestResult: Ref<AgentProfileTestResult | null>
  /** 正在测试的档案 id；空串表示测试草稿。 */
  testingId: Ref<string>
  /** 页面级错误信息。 */
  error: Ref<string>
  /** 页面级错误的状态码；0 表示无错误。 */
  errorStatus: Ref<number>
  /** 是否有可用（启用）的档案。 */
  hasActiveProfile: Ref<boolean>
  /** 加载模型档案列表。 */
  loadProfiles: () => Promise<void>
  /** 保存模型档案。 */
  saveProfile: (payload: AgentProfilePayload) => Promise<boolean>
  /** 删除模型档案。 */
  removeProfile: (profileId: string) => Promise<boolean>
  /** 测试已保存档案的连通性。 */
  testProfile: (profileId: string) => Promise<AgentProfileTestResult | null>
  /** 测试草稿档案的连通性。 */
  testDraft: (payload: AgentProfilePayload) => Promise<AgentProfileTestResult | null>
  /** 加载分组配置。 */
  loadGroups: () => Promise<void>
  /** 保存某个分组的配置。 */
  saveGroup: (group: string, values: Record<string, unknown>) => Promise<boolean>
}

/** 创建智能体配置状态。 */
export function useAgentSettings(): AgentSettingsState {
  const profiles = ref<AgentProfile[]>([])
  const profilesLoading = ref(false)
  const groups = ref<Record<string, Record<string, unknown>>>({})
  const groupsLoading = ref(false)
  const busy = ref(false)
  const lastTestResult = ref<AgentProfileTestResult | null>(null)
  const testingId = ref('')
  const error = ref('')
  const errorStatus = ref(0)

  const hasActiveProfile = computed(
    () => profiles.value.some((item) => item.is_active && item.has_api_key),
  )

  /** 记录错误。 */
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

  /** 加载模型档案列表。 */
  async function loadProfiles(): Promise<void> {
    profilesLoading.value = true
    try {
      const result = await listAgentProfilesApi()
      profiles.value = result.items ?? []
      clearError()
    } catch (err) {
      recordError(err, '模型档案加载失败')
      profiles.value = []
    } finally {
      profilesLoading.value = false
    }
  }

  /** 保存模型档案。 */
  async function saveProfile(payload: AgentProfilePayload): Promise<boolean> {
    busy.value = true
    try {
      await saveAgentProfileApi(payload)
      clearError()
      await loadProfiles()
      return true
    } catch (err) {
      recordError(err, '模型档案保存失败')
      return false
    } finally {
      busy.value = false
    }
  }

  /** 删除模型档案。 */
  async function removeProfile(profileId: string): Promise<boolean> {
    busy.value = true
    try {
      await deleteAgentProfileApi(profileId)
      clearError()
      await loadProfiles()
      return true
    } catch (err) {
      recordError(err, '模型档案删除失败')
      return false
    } finally {
      busy.value = false
    }
  }

  /** 测试已保存档案的连通性。 */
  async function testProfile(profileId: string): Promise<AgentProfileTestResult | null> {
    testingId.value = profileId
    try {
      const result = await testAgentProfileApi(profileId)
      lastTestResult.value = result
      clearError()
      return result
    } catch (err) {
      recordError(err, '连通性测试失败')
      return null
    } finally {
      testingId.value = ''
    }
  }

  /** 测试草稿档案的连通性。 */
  async function testDraft(
    payload: AgentProfilePayload,
  ): Promise<AgentProfileTestResult | null> {
    testingId.value = ''
    try {
      const result = await testAgentProfileDraftApi(payload)
      lastTestResult.value = result
      clearError()
      return result
    } catch (err) {
      recordError(err, '连通性测试失败')
      return null
    } finally {
      testingId.value = ''
    }
  }

  /** 加载分组配置。 */
  async function loadGroups(): Promise<void> {
    groupsLoading.value = true
    try {
      const result = await fetchAgentSettingsApi()
      groups.value = result.groups ?? {}
      clearError()
    } catch (err) {
      recordError(err, '智能体配置加载失败')
      groups.value = {}
    } finally {
      groupsLoading.value = false
    }
  }

  /** 保存某个分组的配置。 */
  async function saveGroup(group: string, values: Record<string, unknown>): Promise<boolean> {
    busy.value = true
    try {
      const result = await updateAgentSettingsApi(group, values)
      groups.value = { ...groups.value, [group]: result.values ?? {} }
      clearError()
      return true
    } catch (err) {
      recordError(err, '智能体配置保存失败')
      return false
    } finally {
      busy.value = false
    }
  }

  return {
    profiles,
    profilesLoading,
    groups,
    groupsLoading,
    busy,
    lastTestResult,
    testingId,
    error,
    errorStatus,
    hasActiveProfile,
    loadProfiles,
    saveProfile,
    removeProfile,
    testProfile,
    testDraft,
    loadGroups,
    saveGroup,
  }
}