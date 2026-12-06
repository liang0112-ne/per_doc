/**
 * Skill 管理接口（后台管理页）。
 *
 * 消费后端 `M3.5` 的 `/api/admin/agent/skills/*` 接口：
 * - 列表 / 详情 / 新建 / 修改 / 删除；
 * - 从 URL 安装（市场下载）与只校验不上传。
 *
 * **为什么有两类 Skill**：
 * - `is_user === true` —— 用户私有，正文存在库里，可在线编辑；
 * - `is_user === false` —— 系统自带或市场安装，正文在 agent 的磁盘目录里。
 *
 * 两者在页面上的操作权限不同：用户私有可改可删，市场安装可删不可改
 * （改了也没用 —— 磁盘文件才是权威源）。
 */

import { del, get, post, put } from './http'

/** Skill 清单条目。 */
export interface AgentSkill {
  /** Skill 名 */
  name: string
  /** 描述（模型判断相关性的唯一依据） */
  description: string
  /** 版本号 */
  version: string
  /** 可见范围：`common` / 智能体名 / `user` */
  scope: string
  /** 来源：`builtin` / `market` / `user` */
  source: string
  /** 市场下载来源 */
  source_url: string
  /** 声明允许使用的工具名 */
  allowed_tools: string[]
  /** 是否为用户私有 */
  is_user: boolean
  /** 是否有正文 */
  has_body: boolean
}

/** Skill 详情（含正文）。 */
export interface AgentSkillDetail extends AgentSkill {
  /** `SKILL.md` 正文（不含 frontmatter） */
  body: string
}

/** Skill 列表响应。 */
export interface AgentSkillList {
  items: AgentSkill[]
}

/** Skill 保存请求。 */
export interface AgentSkillPayload {
  /** Skill 名（小写字母 / 数字 / 连字符） */
  name: string
  /** 描述 */
  description: string
  /** `SKILL.md` 正文 */
  body: string
  /** 工具白名单 */
  allowed_tools: string[]
  /** 版本号 */
  version: string
}

/** 市场安装请求。 */
export interface AgentSkillInstallPayload {
  /** 下载地址 */
  url: string
  /** 安装到的 scope */
  scope: string
  /** 是否覆盖同名 Skill */
  replace: boolean
}

/** 市场安装结果。 */
export interface AgentSkillInstallResult {
  /** 是否成功 */
  success: boolean
  /** 安装的 Skill 名 */
  name: string
  /** 安装到的 scope */
  scope: string
  /** 结果说明 */
  message: string
  /** 问题列表 */
  issues: Array<{ code: string; message: string; path: string }>
}

/** 校验结果。 */
export interface AgentSkillValidateResult {
  /** 是否通过校验 */
  ok: boolean
  /** Skill 名 */
  name: string
  /** 描述 */
  description: string
  /** 工具白名单 */
  allowed_tools: string[]
  /** 文件数 */
  file_count: number
  /** 问题列表 */
  issues: Array<{ code: string; message: string; path: string }>
}

/** 读取 Skill 列表。 */
export function listAgentSkills(): Promise<AgentSkillList> {
  return get<AgentSkillList>('/admin/agent/skills')
}

/** 读取单个 Skill 详情（含正文）。 */
export function getAgentSkill(name: string): Promise<AgentSkillDetail> {
  return get<AgentSkillDetail>(`/admin/agent/skills/${encodeURIComponent(name)}`)
}

/** 新建一个用户私有 Skill。 */
export function createAgentSkill(payload: AgentSkillPayload): Promise<AgentSkillDetail> {
  return post<AgentSkillDetail>('/admin/agent/skills', payload)
}

/** 修改一个用户私有 Skill。 */
export function updateAgentSkill(
  name: string,
  payload: AgentSkillPayload,
): Promise<AgentSkillDetail> {
  return put<AgentSkillDetail>(
    `/admin/agent/skills/${encodeURIComponent(name)}`,
    payload,
  )
}

/** 删除一个 Skill。 */
export function deleteAgentSkill(name: string): Promise<{ success: boolean }> {
  return del<{ success: boolean }>(`/admin/agent/skills/${encodeURIComponent(name)}`)
}

/** 从 URL 安装一个 Skill（市场下载）。 */
export function installAgentSkill(
  payload: AgentSkillInstallPayload,
): Promise<AgentSkillInstallResult> {
  return post<AgentSkillInstallResult>('/admin/agent/skills/install', payload)
}

/** 只校验不上传（预览用）。 */
export function validateAgentSkill(url: string): Promise<AgentSkillValidateResult> {
  return post<AgentSkillValidateResult>('/admin/agent/skills/validate', { url })
}
