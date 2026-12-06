/**
 * Skill 管理的业务逻辑 —— 组合式函数（M3.5）。
 *
 * 消费后端 `/api/admin/agent/skills/*` 的 7 个接口。
 *
 * 职责边界（与 `useAgentSettings` 一致）：
 * - 本模块只做「取数 + 写操作 + 状态维护」，不弹提示 —— 那是组件层的事；
 * - 组件不直接调 api（前端规则 §3.2 / §13），全部经本模块转发。
 *
 * **为什么单独成模块而不是塞进 `useAgentSettings`**：
 * Skill 管理有自己的一套状态（安装 URL、校验预览、编辑中的正文），
 * 与模型档案的「配置」语义不同 —— 混在一起会让那个模块变成大杂烩。
 */

import { ref, type Ref } from 'vue'

import {
  createAgentSkill as createAgentSkillApi,
  deleteAgentSkill as deleteAgentSkillApi,
  getAgentSkill as getAgentSkillApi,
  installAgentSkill as installAgentSkillApi,
  listAgentSkills as listAgentSkillsApi,
  updateAgentSkill as updateAgentSkillApi,
  validateAgentSkill as validateAgentSkillApi,
} from '@/api'
import type {
  AgentSkill,
  AgentSkillDetail,
  AgentSkillPayload,
  AgentSkillValidateResult,
} from '@/api/agentSkills'

/** Skill 管理状态。 */
export interface AgentSkillsState {
  /** Skill 列表。 */
  skills: Ref<AgentSkill[]>
  /** 列表加载中。 */
  loading: Ref<boolean>
  /** 写操作进行中。 */
  busy: Ref<boolean>
  /** 安装 / 校验进行中。 */
  installing: Ref<boolean>
  /** 正在编辑的 Skill（详情，含正文）；为空表示新增。 */
  editing: Ref<AgentSkillDetail | null>
  /** 是否处于新增状态。 */
  creating: Ref<boolean>
  /** 最近一次校验结果。 */
  validateResult: Ref<AgentSkillValidateResult | null>
  /** 页面级错误信息。 */
  error: Ref<string>
  /** 页面级错误的状态码；0 表示无错误。 */
  errorStatus: Ref<number>
  /** 加载 Skill 列表。 */
  loadSkills: () => Promise<void>
  /** 读取单个 Skill 详情（含正文）。 */
  openSkill: (name: string) => Promise<boolean>
  /** 开始新增（清空编辑态）。 */
  startCreate: () => void
  /** 取消编辑。 */
  cancelEdit: () => void
  /** 新建一个用户私有 Skill。 */
  createSkill: (payload: AgentSkillPayload) => Promise<boolean>
  /** 修改一个用户私有 Skill。 */
  updateSkill: (name: string, payload: AgentSkillPayload) => Promise<boolean>
  /** 删除一个 Skill。 */
  removeSkill: (name: string) => Promise<boolean>
  /** 从 URL 安装（市场下载）。 */
  install: (url: string, scope: string, replace: boolean) => Promise<boolean>
  /** 只校验不上传（预览用）。 */
  validate: (url: string) => Promise<AgentSkillValidateResult | null>
}

/** 创建 Skill 管理状态。 */
export function useAgentSkills(): AgentSkillsState {
  const skills = ref<AgentSkill[]>([])
  const loading = ref(false)
  const busy = ref(false)
  const installing = ref(false)
  const editing = ref<AgentSkillDetail | null>(null)
  const creating = ref(false)
  const validateResult = ref<AgentSkillValidateResult | null>(null)
  const error = ref('')
  const errorStatus = ref(0)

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

  /** 加载 Skill 列表。 */
  async function loadSkills(): Promise<void> {
    loading.value = true
    try {
      const result = await listAgentSkillsApi()
      skills.value = result.items ?? []
      clearError()
    } catch (err) {
      recordError(err, 'Skill 列表加载失败')
      skills.value = []
    } finally {
      loading.value = false
    }
  }

  /** 读取单个 Skill 详情（含正文）。 */
  async function openSkill(name: string): Promise<boolean> {
    busy.value = true
    try {
      editing.value = await getAgentSkillApi(name)
      creating.value = false
      clearError()
      return true
    } catch (err) {
      recordError(err, 'Skill 详情加载失败')
      return false
    } finally {
      busy.value = false
    }
  }

  /** 开始新增。 */
  function startCreate(): void {
    editing.value = null
    creating.value = true
  }

  /** 取消编辑。 */
  function cancelEdit(): void {
    editing.value = null
    creating.value = false
  }

  /** 新建一个用户私有 Skill。 */
  async function createSkill(payload: AgentSkillPayload): Promise<boolean> {
    busy.value = true
    try {
      await createAgentSkillApi(payload)
      clearError()
      cancelEdit()
      await loadSkills()
      return true
    } catch (err) {
      recordError(err, 'Skill 创建失败')
      return false
    } finally {
      busy.value = false
    }
  }

  /** 修改一个用户私有 Skill。 */
  async function updateSkill(name: string, payload: AgentSkillPayload): Promise<boolean> {
    busy.value = true
    try {
      await updateAgentSkillApi(name, payload)
      clearError()
      cancelEdit()
      await loadSkills()
      return true
    } catch (err) {
      recordError(err, 'Skill 保存失败')
      return false
    } finally {
      busy.value = false
    }
  }

  /** 删除一个 Skill。 */
  async function removeSkill(name: string): Promise<boolean> {
    busy.value = true
    try {
      await deleteAgentSkillApi(name)
      clearError()
      if (editing.value?.name === name) {
        cancelEdit()
      }
      await loadSkills()
      return true
    } catch (err) {
      recordError(err, 'Skill 删除失败')
      return false
    } finally {
      busy.value = false
    }
  }

  /** 从 URL 安装（市场下载）。 */
  async function install(url: string, scope: string, replace: boolean): Promise<boolean> {
    installing.value = true
    try {
      await installAgentSkillApi({ url, scope, replace })
      clearError()
      await loadSkills()
      return true
    } catch (err) {
      recordError(err, 'Skill 安装失败')
      return false
    } finally {
      installing.value = false
    }
  }

  /** 只校验不上传（预览用）。 */
  async function validate(url: string): Promise<AgentSkillValidateResult | null> {
    installing.value = true
    try {
      const result = await validateAgentSkillApi(url)
      validateResult.value = result
      clearError()
      return result
    } catch (err) {
      recordError(err, 'Skill 校验失败')
      return null
    } finally {
      installing.value = false
    }
  }

  return {
    skills,
    loading,
    busy,
    installing,
    editing,
    creating,
    validateResult,
    error,
    errorStatus,
    loadSkills,
    openSkill,
    startCreate,
    cancelEdit,
    createSkill,
    updateSkill,
    removeSkill,
    install,
    validate,
  }
}
