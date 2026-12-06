# per_doc 前后端接入契约

> 本文档原为 `docs/ARCHITECTURE.md` 的 §6.5，是后端 → 前端的**活契约**。
> 接口清单与状态码口径以本文为准；历史完成记录见 `docs/history/ARCHITECTURE-2026-12.md`。

> 本节是 B14 收尾时对全部 40 个接口做的契约探针结果，是前端（F3 API 层）的**权威依据**。
> 探针方式：以前端视角把每个接口真实调用一遍，核对状态码、响应字段、空值口径与权限边界。

### 6.5.1 接口总览（58 个）

> 原为 40 个，F17 收口后新增 18 个（资料更新 / 头像增删查 / 删除用户 / 设置管理员 / 任意两版本互比 / 日志按用户筛选等）。下表为 F17 收口后的口径。

| 域 | 接口数 | 前端对应文件 |
|---|---|---|
| 认证 | 10 | `api/auth.ts` |
| 文档库 | 8 | `api/spaces.ts` |
| 文档 | 8 | `api/documents.ts` |
| 历史 | 6 | `api/history.ts` |
| 附件 | 5 | `api/attachments.ts` |
| 后台 | 13 | `api/admin.ts` |
| 导出 | 3 | `api/documents.ts` |
| 系统 | 2 | `api/http.ts` |
| 渲染 | 1 | `api/documents.ts` |
| 搜索 | 1 | `api/search.ts` |
| 配置 | 1 | `api/auth.ts` |
| **合计** | **58** | |

### 6.5.2 统一约定

| 约定 | 说明 |
|---|---|
| **响应体** | 业务错误统一为 `{ code, message, detail }`；`detail` 可能为 `null`、字符串、对象或数组（422 校验错误时是数组），前端类型需为 `unknown` + 类型守卫 |
| **成功响应** | 直接返回数据对象 / 数组，不包 `{ data: ... }` |
| **分页响应** | 统一 `{ total, page, page_size, items }`（`/api/spaces` 与 `/api/spaces/{key}/attachments` 无分页，用 `{ total, items }`） |
| **时间字段** | ISO 8601 字符串（含时区），可能为 `null`（`modify_time` / `last_login_time`） |
| **枚举字段** | `is_private` / `is_open` / `status` 均为 `int`（不是 bool）；`is_open`：0 收起 / 1 展开 / 2 空目录 |
| **布尔字段** | 只有 `is_owner` / `is_dir` / `granted` / `enabled` / `is_admin` / `editable` / `is_public` 是真正的 `boolean` |

### 6.5.3 状态码口径

| 状态码 | 触发场景 | 前端处理 |
|---|---|---|
| 200 / 201 | 成功 | — |
| 400 | 业务规则拒绝（导出未启用、根节点不可删、移动成环、密码不一致） | `ElMessage.error(message)` |
| 401 | 未登录 / 会话过期 | 跳登录页 + `redirect` 参数 |
| 403 | 已登录但无权限（游客访问私有库、非管理员进后台、非创建者改库、CSRF 失败） | 显示「无权限」提示页 |
| 404 | 资源不存在 | 显示 404 页 |
| 409 | 乐观锁冲突 | 提示「文档已被其他会话修改」并刷新 |
| 422 | 参数校验失败 | `detail` 是数组，逐条展示 |

> ⚠️ **游客访问后台返回 401 而非 403**：`require_admin` 依赖 `current_user`，未登录时先抛 `AuthError`。前端按 401 跳登录页即可，不必单独处理「游客访问后台」。

### 6.5.4 三个必须知道的接入陷阱

#### 陷阱一：登录会更换 CSRF Token

```
GET  /api/auth/csrf      → token_A   (匿名会话)
POST /api/auth/login     → token_B   (登录响应里带 csrf_token)
```

`token_A ≠ token_B`。用 `token_A` 发写操作一律 **403「CSRF 校验失败」**。

**前端必须**：

1. 应用启动时调 `GET /api/auth/csrf`，把 token 存起来（`localStorage`）；
2. 登录成功后，用 `LoginResponse.csrf_token` **覆盖**缓存的 token；
3. 登出后重新调 `GET /api/auth/csrf` 取新 token（会话已变）；
4. 收到 403 且 message 含「CSRF」时，重新取一次 token 再重试一次。

已登录状态下 `GET /api/auth/csrf` 返回的 token 与登录时一致，可重复调用。

#### 陷阱二：根节点是真实文档，会污染统计与列表

建库时自动插入一个 `identify = "root"` 的根节点和一篇「空白文档」：

| 接口 | 是否含根节点 | 说明 |
|---|---|---|
| `GET /api/spaces/{key}/tree` | ✅ 含（顶层唯一节点） | 前端**按 `identify === 'root'` 识别**并隐藏/折叠 |
| `GET /api/spaces/{key}/documents` | ✅ 含 | 前端需自行过滤 |
| `SpaceBrief.doc_count` | ✅ 含 | 新建空库显示「2 篇文档」 |
| `SpaceTreeOut.total` | ✅ 含 | 同上 |
| `GET /api/search` | ✅ 含 | 搜「root」会命中根节点 |
| `AdminStatsOut.document_count` | ✅ 含 | 后台统计偏大 2 |

**前端约定**：

- 树组件识别根节点：`node.identify === 'root'`，只渲染它的 `children` 作为顶层列表，**不要把根节点本身作为可见条目**；
- 文档数展示：`doc_count - 1`（减去根节点）—— 或接受这个口径（原型上的「文档数」本就是粗略指标）；
- 搜索结果：过滤掉 `document_name === 'root'` 的条目。

**根节点的写保护**（后端已实现，前端不必重复判断，但可提前禁用按钮）：

| 操作 | 结果 |
|---|---|
| 删除根节点 | 400「根节点不可删除」 |
| 移动根节点 | 400（成环校验拦截） |
| 改根节点 `identify` | 409（标识冲突保护） |
| 改根节点 `document_name` | ⚠️ **200，允许** —— 前端不要提供改名入口 |

#### 陷阱三：`parent_id = 0` 会被解析到根节点

`POST /api/spaces/{key}/documents` 传 `parent_id: 0` 时，后端会**自动改写成根节点的 id**（落库 `parent_id = 根节点id`）。前端可以直接传 `0` 表示「顶层」，不需要先查根节点 id。

移动接口 `POST .../move` 的 `parent_id: 0` 同理。

### 6.5.5 上传与下载

| 项 | 值 |
|---|---|
| 上传 | `POST /api/attachments`，`multipart/form-data`，字段：`file`（文件）、`space`（文档库标识，**不是 id**）、`document_id`（可选） |
| 下载 | `GET /api/attachments/{id}/download` —— `AttachmentOut.http_path` 已是这个路径，前端直接用 |
| 响应 | 201，`AttachmentOut` |
| 大小上限 | `max_upload_size`（字节，默认 104857600 = 100MB），超限返回 400 |

> `space` 传的是**标识**（字符串，如 `api-docs`），不是数字 id —— 传错会 404。

### 6.5.6 导出

`GET /api/export/formats` 返回 `{ enabled: false, formats: ["pdf"] }`。`enable_export` 默认**关闭**，此时导出接口返回 400「导出功能未启用」。

**前端必须**先调 `formats` 判断 `enabled`，为 `false` 时**不显示**导出按钮。

### 6.5.7 私有库访问流程

```
GET  /api/spaces/{key}/access   → { granted: false }      游客查授权状态
POST /api/spaces/{key}/access   → { granted: true }       提交访问密码（password）
```

授权通过后写入 `per_doc_access` Cookie（HttpOnly，前端读不到也不需要读），后续请求自动携带。密码错误返回 **403**。

### 6.5.8 CORS 与 Cookie

| 项 | 值 |
|---|---|
| 预检 | `Access-Control-Allow-Origin: <具体源>`、`Allow-Credentials: true`、`Allow-Headers: content-type,x-csrf-token` |
| 默认白名单 | `cors_origins = ["*"]`（`allow_credentials=True` 时会回显实际 Origin 而非 `*`，行为正确） |
| 前端 dev | Vite 代理 `/api` → `http://localhost:8181` **推荐**；直连则需设 `PER_DOC_CORS_ORIGINS=http://localhost:5173` |
| Cookie 属性 | `httponly=True`、`samesite=lax`、`path=/`、默认非 `secure`（本地 http 调试 OK，生产需 `PER_DOC_SESSION_COOKIE_SECURE=true`） |
| 前端要求 | Axios 必须 `withCredentials: true` |

### 6.5.9 关键响应字段速查

| Schema | 字段 |
|---|---|
| `LoginResponse` | `user: MemberOut`、`csrf_token: string` |
| `MemberOut` | `member_id, account, real_name, email, phone, avatar, status, create_time, last_login_time`（**无 password**） |
| `SpaceOut` | `space_id, space_name, identify, group_name, description, cover, editor, theme, is_private, auto_save, history_count, order_index, member_id, create_time, modify_time, doc_count, is_owner` |
| `SpaceBrief` | `space_id, space_name, identify, group_name, description, cover, is_private, member_id, create_time, modify_time, doc_count, is_owner` |
| `SpaceListOut` | `total, items: SpaceBrief[], groups: string[]` |
| `DocumentOut` | `document_id, document_name, identify, space_id, parent_id, order_sort, markdown, content, version, is_open, view_count, member_id, create_time, modify_time` |
| `TreeNodeOut` | `document_id, document_name, identify, parent_id, order_sort, is_open, is_dir, version, children[]` |
| `SpaceTreeOut` | `space: TreeSpaceOut`、`tree: TreeNodeOut[]`、`total` |
| `RenderResultOut` | `html: string`、`toc: TocItem[]`（`{ level, text, id }`） |
| `HistoryOut` | `history_id, document_id, document_name, action, action_name, version, member_id, modify_name, modify_time, modify_at` |
| `DiffOut` | `document_id, history_id, lines, added, removed, identical` |
| `SearchResultOut` | `total, page, page_size, keyword, scope(all/space), engine(fts/like), items` |
| `SearchItemOut` | `document_id, document_name, space_id, space_name, space_identify, parent_id, version, snippet, score, modify_time` |
| `AttachmentOut` | `attachment_id, space_id, document_id, file_name, file_ext, file_size, http_path, create_time, create_at` |
| `ExportFormatOut` | `enabled: boolean`、`formats: string[]` |
| `PublicOptionsOut` | `site_name, site_description, logo, default_cover, allow_register, markdown_theme` |
| `AdminStatsOut` | `user_count, active_user_count, space_count, private_space_count, document_count, attachment_count, storage_bytes, history_count, log_count, index_count` |
| `AdminOptionOut` | `option_key, option_value, title, value_type, is_public, editable` |
| `AdminUserOut` | `member_id, account, real_name, email, phone, status, create_time, last_login_time, is_admin` |
| `AdminSpaceOut` | `space_id, space_name, identify, group_name, is_private, member_id, doc_count, create_time` |
| `AdminLogOut` | `log_id, user_id, username, action, detail, ip, create_time` |

### 6.5.10 探针发现并已修复的问题

| 问题 | 处理 |
|---|---|
| 根节点计入 `doc_count` / `total` / 搜索命中 | 已在 §6.5.4 明确前端口径（前端过滤，后端不改） |
| 根节点可被改名 | 前端不提供改名入口（后端「根节点不可删除」已实现，改名是低危缺口，不动后端） |
| `default_cover` 默认值 `/static/images/default-cover.svg` 后端不提供该静态资源 | 前端 F7 需自行提供默认封面（用渐变占位或前端静态资源），**不要**直接引用后端这个路径 |
| 游客访问后台返回 401 而非 403 | 前端按 401 统一跳登录页即可 |

### 6.5.11 后端侧遗留（不阻塞前端）

> **已于 2026-11-28 收口**：静态资源挂载项已由「遗留待办」转为基础设施落地（见 §6.5.13）。其余两项仍属部署阶段确认项。

- ~~`default_cover` / `logo` 的默认值指向 `/static/images/*`，后端未挂载 `StaticFiles`。前端应自带默认资源，或后续在后端加挂载（部署阶段处理）。~~ → **已解决**：后端已挂载 `/static`（`app/core/static_assets.py` 的 `seed_static_assets()` 落地默认 SVG），前端仍保留自带兜底，不依赖后端静态资源
- ~~根节点改名未被后端拦截（低危：改名不影响结构，`identify` 仍为 `root`，仅展示名变化）~~ → **已在 §5.4 A-4 完成**（`document_service.update_document` 判定 `identify == root` 时抛 `ValidationError("根节点不可改名")`）
- 导出依赖 `xhtml2pdf` + `reportlab` 与中文字体，生产部署需确认（属 F14–F16 / 部署阶段）。

### 6.5.12 前端已落地的契约处理（F3 实现结果）

> 本节记录 F3 实现时对上述契约的**实际处理方式**，供后续模块（F4–F16）直接复用，不必重新推导。

| 契约陷阱 | 前端落地方式 | 位置 |
|---|---|---|
| 登录更换 CSRF Token | `login()` 内 `setCsrfToken(result.csrf_token)` 自动覆盖；另有「403 → 重取 Token → 重放一次」兜底 | `api/auth.ts` / `api/http.ts` |
| 根节点污染统计 | `stripRootNode` / `fixDocCount` / `filterRootSearchItems` 三个纯函数统一处理 | `utils/contract.ts` |
| `parent_id = 0` 解析到根节点 | 前端直接传 `0` 表示顶层，不需先查根节点 id | `api/documents.ts` |
| 游客访问后台返回 401 | `ApiError.status === 401`，按登录页跳转处理（不区分 401/403） | `api/http.ts` |
| `default_cover` 无对应静态资源 | 前端需自带默认封面；后端该字段当前**不可直接使用** | ✅ 已在 F7 实现（渐变占位封面） |
| `export` 默认关闭 | 先调 `GET /export/formats`，`enabled=false` 时不显示导出按钮 | ✅ 已在 F10 实现（`fetchExportFormats`） |
| 附件 `space` 传标识非 id | `uploadAttachment(file, space: string, documentId?)` 签名已强制标识类型 | `api/attachments.ts` |
| 乐观锁冲突 409 | `ApiError.isConflict` 判定 | `api/http.ts` |
| 422 的 `detail` 是数组 | `ApiError.detail` 类型为 `unknown`，调用方需类型守卫后逐条展示 | `api/http.ts` |

**接口调用的三条硬约束**

1. 组件**禁止** `import axios`，一律走 `@/api` 的封装函数。
2. 写操作**不需要**手动加 CSRF 头 —— `http` 拦截器自动注入；Token 由应用启动时初始化、登录时覆盖。
3. 401 只在「已登录状态下」跳登录页；游客浏览公开页面时的 401 不触发跳转。
