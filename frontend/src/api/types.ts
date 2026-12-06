/**
 * 前后端数据契约类型 —— 与后端 `app/schemas/*.py` 一一对应。
 *
 * 维护约定（前端规则 §4.1）：
 * - 所有请求体 / 响应体类型集中在本文件，组件内禁止写 `any`；
 * - 后端 Pydantic 的 `int` 枚举（is_private / is_open / status）保持为 `number`，
 *   不在前端转成 boolean，避免与后端口径不一致；
 * - 后端仅 `is_owner` / `is_dir` / `granted` / `enabled` / `is_admin` 等是真 boolean；
 * - 可空字段一律用 `| null`，不使用 `?`，因为后端显式返回 `null` 而非省略字段。
 */

/** ISO 8601 时间字符串（后端 datetime 序列化结果）。 */
export type IsoDateTime = string

/** 分页响应通用结构。 */
export interface PagedResult<T> {
  total: number
  page: number
  page_size: number
  items: T[]
}

/** 仅含总数的列表响应（文档库列表 / 附件列表）。 */
export interface TotalResult<T> {
  total: number
  items: T[]
}

/** 业务错误响应体。 */
export interface ApiErrorBody {
  code: number
  message: string
  detail: unknown
}

/* ------------------------------------------------------------------ 认证 */

/** 用户信息。 */
export interface MemberOut {
  member_id: number
  account: string
  real_name: string
  email: string | null
  phone: string | null
  avatar: string | null
  /** 0 启用 / 1 禁用 */
  status: number
  create_time: IsoDateTime
  last_login_time: IsoDateTime | null
  /**
   * 是否为管理员。
   *
   * 管理员身份不是用户表的一列，而是「账号是否在管理员白名单里」，
   * 因此该字段由后端按当前白名单计算后下发。
   */
  is_admin: boolean
}

/** 登录请求。 */
export interface LoginRequest {
  account: string
  password: string
  remember?: boolean
}

/** 登录响应。csrf_token 是登录后写操作必须携带的 Token。 */
export interface LoginResponse {
  user: MemberOut
  csrf_token: string
}

/** 注册请求。 */
export interface RegisterRequest {
  account: string
  password: string
  password_confirm: string
  email?: string | null
  real_name?: string
}

/** 修改密码请求。 */
export interface PasswordChangeRequest {
  old_password: string
  new_password: string
  new_password_confirm: string
}

/**
 * 更新个人资料请求。
 *
 * 传空串表示清空该字段；后端会把 `null` / `""` 统一归一为「空」。
 */
export interface ProfileUpdateRequest {
  real_name?: string | null
  email?: string | null
  phone?: string | null
}

/** 头像上传响应。 */
export interface AvatarResponse {
  avatar: string
}

/** CSRF Token 响应。 */
export interface CsrfResponse {
  csrf_token: string
  header_name: string
}

/** 通用成功标记。 */
export interface SuccessResult {
  success: boolean
}

/* -------------------------------------------------------------- 文档库 */

/** 文档库详情。 */
export interface SpaceOut {
  space_id: number
  space_name: string
  identify: string
  group_name: string
  description: string | null
  cover: string | null
  editor: string
  theme: string
  /** 0 公开 / 1 需访问密码 */
  is_private: number
  /** 0 关闭 / 1 开启自动保存 */
  auto_save: number
  history_count: number
  order_index: number
  member_id: number
  create_time: IsoDateTime
  modify_time: IsoDateTime | null
  doc_count: number
  /** 当前请求者是否为创建者 */
  is_owner: boolean
}

/** 文档库列表项。 */
export interface SpaceBrief {
  space_id: number
  space_name: string
  identify: string
  group_name: string
  description: string | null
  cover: string | null
  is_private: number
  member_id: number
  create_time: IsoDateTime
  modify_time: IsoDateTime | null
  doc_count: number
  is_owner: boolean
}

/** 文档库列表响应。 */
export interface SpaceListOut {
  total: number
  items: SpaceBrief[]
  groups: string[]
}

/** 创建文档库请求。 */
export interface SpaceCreate {
  space_name: string
  identify?: string | null
  description?: string
  group_name?: string
  cover?: string | null
  editor?: string
  theme?: string
  is_private?: number
  access_password?: string | null
  auto_save?: number
  history_count?: number
}

/** 更新文档库请求：只传需要修改的字段。 */
export interface SpaceUpdate {
  space_name?: string | null
  description?: string | null
  group_name?: string | null
  cover?: string | null
  editor?: string | null
  theme?: string | null
  is_private?: number | null
  access_password?: string | null
  auto_save?: number | null
  history_count?: number | null
}

/** 访问密码校验结果。 */
export interface AccessCheckOut {
  granted: boolean
  space_id: number
  identify: string
}

/** 提交访问密码请求。 */
export interface AccessSubmit {
  password: string
}

/* ---------------------------------------------------------------- 文档 */

/** 文档详情。 */
export interface DocumentOut {
  document_id: number
  document_name: string
  identify: string
  space_id: number
  parent_id: number
  order_sort: number
  markdown: string | null
  /** 渲染后的 HTML */
  content: string | null
  /** 乐观锁版本号 */
  version: number
  /** 0 收起 / 1 展开 / 2 空目录 */
  is_open: number
  view_count: number
  member_id: number
  create_time: IsoDateTime
  modify_time: IsoDateTime | null
  /** 文档级 Markdown 主题标识，如 theme__light */
  markdown_theme?: string
  /** 最后编辑人昵称；无匹配用户时为 null */
  modify_name?: string | null
}

/**
 * 保存后的轻量响应。
 *
 * 自动保存走这个契约：只含必要字段，不带正文与渲染 HTML，
 * 避免每次自动保存都把整篇文档传回浏览器（JSON 解析占用主线程）。
 */
export interface DocumentSaveOut {
  document_id: number
  document_name: string
  /** 递增后的版本号，乐观锁依据 */
  version: number
  modify_time: IsoDateTime | null
}

/** 新建文档请求。 */
export interface DocumentCreate {
  document_name: string
  identify?: string | null
  /** 0 表示顶层（后端会解析到库根节点） */
  parent_id?: number
  markdown?: string | null
}

/** 更新文档请求。version 必填，为乐观锁依据。 */
export interface DocumentUpdate {
  document_name?: string | null
  markdown?: string | null
  version: number
  is_open?: number | null
}

/**
 * 文档重命名请求。
 *
 * 不带 version —— 改名是元数据操作，不参与乐观锁竞争。
 * 详见后端 `DocumentRename` 的说明。
 */
export interface DocumentRename {
  document_name: string
}

/** 移动 / 排序请求。 */
export interface DocumentMove {
  /** 0 表示顶层 */
  parent_id: number
  /** 同级位置，从 1 开始；省略表示追加到末尾 */
  order?: number | null
}

/** 删除文档响应，removed 为含后代的节点总数。 */
export interface DeleteDocumentResult {
  success: boolean
  removed: number
}

/* -------------------------------------------------------------- 文档树 */

/** 文档树节点。 */
export interface TreeNodeOut {
  document_id: number
  document_name: string
  identify: string
  parent_id: number
  order_sort: number
  is_open: number
  /** 是否有子节点 */
  is_dir: boolean
  version: number
  children: TreeNodeOut[]
}

/** 文档树所属文档库的基本信息。 */
export interface TreeSpaceOut {
  space_id: number
  space_name: string
  identify: string
  description: string | null
}

/** 文档树响应。 */
export interface SpaceTreeOut {
  space: TreeSpaceOut
  tree: TreeNodeOut[]
  total: number
}

/* -------------------------------------------------------------- 渲染 */

/** 目录项。 */
export interface TocItem {
  /** 标题层级，1 表示 h1 */
  level: number
  text: string
  id: string
}

/** 渲染结果。 */
export interface RenderResultOut {
  html: string
  toc: TocItem[]
}

/** Markdown 预览请求。 */
export interface MarkdownPreviewRequest {
  markdown: string
  toc?: boolean
}

/* -------------------------------------------------------------- 历史 */

/** 历史版本列表项。 */
export interface HistoryBriefOut {
  history_id: number
  document_id: number
  document_name: string | null
  /** create / modify / restore */
  action: string
  action_name: string | null
  member_id: number
  modify_at: number
  modify_name: string | null
  version: number
  modify_time: IsoDateTime | null
}

/** 历史版本详情。 */
export interface HistoryOut extends HistoryBriefOut {
  parent_id: number
  markdown: string | null
  content: string | null
  is_open: number
}

/** 一行差异。 */
export interface DiffLineOut {
  /** equal / delete / insert */
  kind: string
  content: string
  old_line: number | null
  new_line: number | null
}

/** 版本对比结果。 */
export interface DiffOut {
  history_id: number
  document_id: number
  added: number
  removed: number
  identical: boolean
  lines: DiffLineOut[]
}

/* -------------------------------------------------------------- 搜索 */

/** 单条搜索结果。 */
export interface SearchItemOut {
  document_id: number
  document_name: string
  space_id: number
  space_name: string
  space_identify: string
  parent_id: number
  version: number
  snippet: string
  /** 相关度分数，越小越相关 */
  score: number
  modify_time: IsoDateTime | null
}

/** 分页搜索结果。 */
export interface SearchResultOut {
  total: number
  page: number
  page_size: number
  keyword: string
  /** all / space */
  scope: string
  /** fts / like */
  engine: string
  items: SearchItemOut[]
}

/* -------------------------------------------------------------- 附件 */

/** 附件元信息。 */
export interface AttachmentOut {
  attachment_id: number
  space_id: number
  document_id: number | null
  file_name: string
  file_size: number
  file_ext: string | null
  /** 可访问的相对 URL，指向带鉴权的下载接口 */
  http_path: string | null
  create_time: IsoDateTime | null
  create_at: number
}

/* -------------------------------------------------------------- 导出 */

/** 导出能力查询结果。 */
export interface ExportFormatOut {
  enabled: boolean
  formats: string[]
}

/* -------------------------------------------------------------- 配置 */

/** 公开系统配置。 */
export interface PublicOptionsOut {
  site_name: string
  site_description: string
  logo: string
  default_cover: string
  allow_register: boolean
  markdown_theme: string
  /**
   * 是否要求登录后才能浏览内容。
   *
   * 为 true 时文档库 / 文档 / 搜索等接口一律要求登录，
   * 前端应把游客引导到登录页而不是展示空列表。
   */
  require_login: boolean
}

/* -------------------------------------------------------------- 后台 */

/** 后台统计概览。 */
export interface AdminStatsOut {
  user_count: number
  active_user_count: number
  space_count: number
  private_space_count: number
  document_count: number
  history_count: number
  attachment_count: number
  storage_bytes: number
  log_count: number
  index_count: number
  /** 本月新增用户数 */
  new_user_count: number
  /** 本月新增文档库数 */
  new_space_count: number
  /** 本月新增文档数 */
  new_document_count: number
}

/** 单个配置项。 */
export interface AdminOptionOut {
  option_key: string
  option_value: string | null
  title: string
  /** string / int / bool / list */
  value_type: string
  is_public: boolean
  editable: boolean
}

/** 后台配置列表。 */
export interface AdminOptionsOut {
  items: AdminOptionOut[]
}

/** 后台用户列表项。 */
export interface AdminUserOut {
  member_id: number
  account: string
  real_name: string
  email: string | null
  phone: string | null
  /** 0 启用 / 1 禁用 */
  status: number
  create_time: IsoDateTime
  last_login_time: IsoDateTime | null
  is_admin: boolean
}

/** 后台文档库列表项。 */
export interface AdminSpaceOut {
  space_id: number
  space_name: string
  identify: string
  group_name: string
  is_private: number
  member_id: number
  create_time: IsoDateTime
  doc_count: number
}

/** 操作日志列表项。 */
export interface AdminLogOut {
  log_id: number
  user_id: number
  username: string | null
  action: string | null
  detail: string | null
  ip: string | null
  create_time: IsoDateTime
}

/** 后台新建用户请求。 */
export interface AdminUserCreate {
  account: string
  password: string
  email?: string | null
  real_name?: string
}

/** 启用 / 禁用用户请求。 */
export interface AdminUserStatusUpdate {
  status: number
}

/** 重置密码请求。 */
export interface AdminPasswordReset {
  password: string
}

/** 更新系统配置请求。 */
export interface AdminOptionsUpdate {
  values: Record<string, string>
}

/** 插件清单（后端 `GET /api/plugins`）。 */
export interface PluginSnapshot {
  [slot: string]: string[]
}

/* ------------------------------------------------------------------ 智能体 */

/**
 * 引用来源（智能体作答时给出的文档出处）。
 *
 * **契约对齐**：后端 `agent/app/citations/extractor.py` 的 `Citation.to_source()`
 * 与 `docs/modules/AGENT.md` 的事件表。改这里必须同步改那边。
 */
export interface AgentSource {
  document_id: number
  title: string
  space: string
  space_name: string
  snippet: string
  /** 引用编号 —— 对应回答里的 `[KB-x]`（M4 起有） */
  citation_index?: number
  /** 切片 id —— 后续做「定位跳转」要用 */
  chunk_id?: number
  /** 章节路径 —— 引用列表里展示「文档名 > 章节」 */
  heading_path?: string
}

/**
 * 智能体清单条目（后端 `GET /api/agent/agents`）。
 */
export interface AgentSummaryOut {
  name: string
  description: string
  version: string
  /**
   * 能力列表：`read`（读文档）/ `write`（改文档）/ `web`（联网）。
   *
   * 前端切换入口靠它提示「这个智能体会改你的文档」——
   * 只给名字的话用户在两个名字之间只能盲选。
   */
  capabilities?: string[]
  /** 写模式默认（`auto` / `manual` / `mixed`） */
  write_mode?: string
}

/**
 * 审批参数的一处差异（逐字段）。
 *
 * **契约对齐**：agent 侧 `agent/app/approvals/diff.py` 的 `build_diff` 输出。
 */
export interface AgentApprovalDiffItem {
  /** 原始字段名 */
  field: string
  /** 人话标签（如「文档名称」） */
  label: string
  /** 原值（已渲染成展示文本） */
  before: string
  /** 新值（已渲染成展示文本） */
  after: string
  /** 改动性质：`added` / `removed` / `changed` / `text` */
  kind: string
  /** 长文本的体量差异描述（如「+3 行，-1 行」） */
  delta?: string
}

/**
 * 待审批条目（后端 `GET /api/agent/approvals`）。
 *
 * `request_id` 是前端唯一能拿到的标识 —— 服务端内部的恢复锚点
 * （interrupt_id / thread_id）刻意不暴露。
 */
export interface AgentApprovalOut {
  request_id: string
  tool: string
  args: Record<string, unknown>
  description: string
  /** 操作的人话名称（如「新建文档」） */
  action_label: string
  /** 操作的人话摘要（改哪个文档、改成什么） */
  preview: string
  /** 是否是破坏性操作（前端要额外醒目提示） */
  destructive: boolean
  write_mode: string
  expires_at: number
  remaining_seconds: number
  /** 本次提交是否真的改变了状态（幂等判定用） */
  changed: boolean
  /** 批准后执行的结果 */
  result?: Record<string, unknown> | null
  /**
   * 已记录的参数差异。
   *
   * 只有「编辑后批准」（`decision === 'edit'`）才有内容 ——
   * 它是「模型原本要的」与「实际落库用的」之间的逐字段差异。
   * 待审批时此处为空：此时还没有「after」，编辑中的实时 diff 由前端算。
   */
  diff?: AgentApprovalDiffItem[]
  /** 用户编辑后的参数；未编辑时为 null */
  decided_args?: Record<string, unknown> | null
  /** 决策类型（`approve` / `edit` / `reject`）；未决策时为空串 */
  decision?: string
  /** 发起该审批的会话标识 —— 提交决策时必须带上它 */
  conversation_id?: string
}

/** 会话概要。 */
export interface AgentConversationOut {
  /** 会话标识 */
  conversation_id: string
  /** 会话标题（取首条用户消息的截断） */
  title: string
  /** 最后一次使用的智能体名 */
  agent_name: string
  /** 消息条数 */
  message_count: number
  /** 最后更新时间戳（秒） */
  updated_at: number
}

/** 会话里的一条消息。 */
export interface AgentMessageOut {
  /** 角色：`user` / `assistant` */
  role: string
  /** 文本内容 */
  content: string
}
