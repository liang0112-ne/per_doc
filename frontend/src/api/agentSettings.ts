/**
 * 智能体配置接口（后台管理页）。
 *
 * 消费后端 `AG15 / M1` 的 `/api/admin/agent/*` 接口：
 * - 模型档案的增删改查与连通性测试；
 * - 其它分组（检索 / 智能体 / 记忆 / 沙箱 / 联网搜索）的配置读写。
 *
 * **API Key 的回传语义**：读取时后端只返回脱敏值（`****abcd`）。
 * 前端把它原样回传，后端会理解为「不修改现有 Key」——
 * 因此用户只改模型名时，Key 不会被脱敏串覆盖。
 */

import { del, get, post, put } from './http'

/** 模型档案。 */
export interface AgentProfile {
  /** 档案标识 */
  id: string
  /** 展示名 */
  name: string
  /** 端点基地址 */
  base_url: string
  /** 脱敏后的 API Key（`****abcd`） */
  api_key_masked: string
  /** 模型名 */
  model: string
  /** 提供方 */
  provider: string
  /** 采样温度 */
  temperature: number
  /** 最大输出 token */
  max_tokens: number
  /** 单次调用超时（秒） */
  timeout: number
  /** 端点是否支持工具调用 */
  supports_tools: boolean
  /** 是否为默认档案 */
  is_default: boolean
  /** 是否启用 */
  is_active: boolean
  /** 是否已配置 API Key */
  has_api_key: boolean
}

/** 模型档案列表响应。 */
export interface AgentProfileList {
  items: AgentProfile[]
}

/** 模型档案保存请求。 */
export interface AgentProfilePayload {
  /** 档案标识；新增时留空 */
  id?: string | null
  /** 展示名 */
  name: string
  /** 端点基地址 */
  base_url: string
  /** API Key；留空或传脱敏值表示不修改 */
  api_key?: string | null
  /** 模型名 */
  model: string
  /** 提供方 */
  provider?: string
  /** 采样温度 */
  temperature?: number
  /** 最大输出 token */
  max_tokens?: number
  /** 单次调用超时（秒） */
  timeout?: number
  /** 端点是否支持工具调用 */
  supports_tools?: boolean
  /** 是否为默认档案 */
  is_default?: boolean
  /** 是否启用 */
  is_active?: boolean
}

/** 连通性测试结果。 */
export interface AgentProfileTestResult {
  /** 是否连通 */
  success: boolean
  /** 往返耗时（毫秒） */
  latency_ms: number
  /** 结果说明 */
  message: string
  /** 端点回报的模型名 */
  model: string
}

/** 分组配置响应。 */
export interface AgentSettingsGroups {
  groups: Record<string, Record<string, unknown>>
}

/** 单个分组的配置响应。 */
export interface AgentSettingsGroup {
  group: string
  values: Record<string, unknown>
}

/** 读取模型档案列表。 */
export function listAgentProfiles(): Promise<AgentProfileList> {
  return get<AgentProfileList>('/admin/agent/profiles')
}

/** 保存模型档案（新增或更新）。 */
export function saveAgentProfile(payload: AgentProfilePayload): Promise<AgentProfile> {
  return put<AgentProfile>('/admin/agent/profiles', payload)
}

/** 删除模型档案。 */
export function deleteAgentProfile(profileId: string): Promise<{ success: boolean }> {
  return del<{ success: boolean }>(`/admin/agent/profiles/${profileId}`)
}

/**
 * 测试已保存档案的连通性。
 *
 * 免 CSRF：这是一次只读探测，不改动任何状态。
 */
export function testAgentProfile(profileId: string): Promise<AgentProfileTestResult> {
  return post<AgentProfileTestResult>(`/admin/agent/profiles/${profileId}/test`)
}

/**
 * 测试未保存档案的连通性。
 *
 * 供「填完先试一下」使用 —— 不落库，不影响现有配置。
 */
export function testAgentProfileDraft(
  payload: AgentProfilePayload,
): Promise<AgentProfileTestResult> {
  return post<AgentProfileTestResult>('/admin/agent/profiles/test', { profile: payload })
}

/** 读取全部分组配置。 */
export function fetchAgentSettings(): Promise<AgentSettingsGroups> {
  return get<AgentSettingsGroups>('/admin/agent/settings')
}

/** 保存某个分组的配置。 */
export function updateAgentSettings(
  group: string,
  values: Record<string, unknown>,
): Promise<AgentSettingsGroup> {
  return put<AgentSettingsGroup>('/admin/agent/settings', { group, values })
}
