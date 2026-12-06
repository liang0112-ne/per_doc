# per_doc 前端模块档案

> 本档案收录 per_doc 前端各模块（F 系列）的完成记录、关键决策与遗留条目。
> 前后端接入契约见 `docs/modules/CONTRACT.md`；当前系统状态见 `docs/ARCHITECTURE.md`。
> 统计口径：`python -m scripts.count_legacy_todos`。

### F1 工程骨架（2026-11-26）

**状态**：✅ 已完成（2026-11-26）　**依赖**：无

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/package.json` | 依赖与脚本（dev / build / type-check / lint / check:registry） |
| `frontend/vite.config.ts` | Vite 配置：`@` 别名、dev 代理 `/api` → `http://localhost:8181` |
| `frontend/tsconfig.json` / `tsconfig.node.json` | TS strict 配置与 `@/*` 路径映射 |
| `frontend/eslint.config.js` | ESLint 扁平配置（Vue 3 + TS） |
| `frontend/.prettierrc.json` | Prettier 格式规则（无分号、单引号、行宽 100） |
| `frontend/.env.development` | 开发环境变量（`VITE_API_BASE` / `VITE_API_TARGET`） |
| `frontend/index.html` | SPA 入口 |
| `frontend/src/main.ts` | 应用入口：Pinia → Router → Element Plus 顺序装配 |
| `frontend/src/App.vue` | 根组件（仅路由出口） |
| `frontend/src/router/index.ts` | 6 个页面路由 + 404 兜底，页面全部动态导入 |
| `frontend/src/env.d.ts` | Vite 环境变量类型声明 |
| `frontend/src/assets/styles/variables.css` | 设计变量（含暗色模式覆盖） |
| `frontend/src/assets/styles/main.css` | 全局基础样式与通用布局类 |
| `frontend/src/views/*.vue` | 6 个页面 + 404 的占位组件 |

#### 关键决策

1. **dev 走 Vite 代理而非直连后端**：`/api` 代理到 `http://localhost:8181`，前端与后端同源，Cookie（`per_doc_session` / `per_doc_access`）与 CSRF 头无需额外的跨域配置。生产环境由反向代理承载同一套路径。
2. **Pinia 必须在 Router 之前 `app.use`**：路由守卫需要读取 store，若先装 Router，首次导航会在 Pinia 未就绪时触发。
3. **Element Plus 图标全量注册**：`plugins/base.ts` 的 `ToolbarExtension.icon` 定义为「图标组件名」字符串，工具栏需要按名动态取图标，全量注册是最直接的方式。代价是打包体积增加约 100KB（gzip 后约 30KB），后续若在意可改为按需注册。
4. **页面路由全部动态导入**：6 个页面均为占位实现，但保留动态导入结构，后续填充真实实现时无需改动路由文件。
5. **CSS 变量与原型同源**：`variables.css` 的取值直接抄自 `prototype/assets/style.css`，实现阶段与原型保持视觉一致。
6. **`tsconfig.json` 不 include `vite.config.ts`**：配置文件的类型检查交给 `tsconfig.node.json`，避免 `composite` 项目引用导致的 TS6305 错误。
7. **ESLint 扁平配置**：`eslint.config.js` 使用 `tseslint.config()` 组合 `@eslint/js` + `typescript-eslint` + `eslint-plugin-vue`，规则中对「未使用变量」降级为警告（前端常用于占位），禁止 `any` 由 TypeScript strict 兜底。

#### 自测结果

| 项 | 结果 |
|---|---|
| `npm run type-check`（vue-tsc） | ✅ 0 错误 |
| `npm run lint`（eslint） | ✅ 0 问题 |
| `npm run build` | ✅ 构建成功，7 个页面均独立 chunk |
| dev server 启动 | ✅ `http://localhost:5173/` 正常响应 |
| 浏览器实测 `/` | ✅ `#app` 挂载、标题「文档库 · per_doc」、占位文案渲染 |
| 浏览器实测 404 兜底 | ✅ 标题「页面不存在 · per_doc」、404 页面渲染 |
| 6 条路由 HTTP 探测 | ✅ 全部 200 |

#### 实现与设计的偏差

1. **Element Plus 图标全量注册而非按需**：见上「关键决策 3」。
2. **Element Plus 引入中文语言包**（`zh-cn`）：设计语言与原型均为中文，Element Plus 默认是英文，此处显式切换。
3. **`tsconfig.json` 关闭了 `exactOptionalPropertyTypes`**：该选项在 Vue 的 `withDefaults` + `defineProps` 场景下会产生大量误报，收益不抵噪音。
4. **未引入 `pinia-plugin-persistedstate`**：主题与树展开状态的持久化属 F4（状态层），届时再引入，避免骨架阶段引入未使用的依赖。
5. **未引入 `markdown-it` / `highlight.js` / `KaTeX` / `DOMPurify`**：Markdown 渲染属 F9，本阶段不提前引入。
6. **未配置 MSW**：前端规则 §11 建议用 MSW 提供假数据，但 F1/F2 阶段无组件需要数据，MSW 随 F3 API 层一并引入。

#### 遗留待办

- F3：API 层需按 §6.5 契约实现 `api/http.ts`（含 CSRF 头注入与 401 跳转），并引入 MSW 做联调假数据 → **已在 F3 完成**
- F4：路由守卫 `router.beforeEach` 待实现 —— `meta.requiresAuth` 已在路由表中声明，但登录态判断依赖 F4 的 `auth` store。F1 阶段只落地路由表与标题设置 → **已在 F4 完成**
- F4：引入 `pinia-plugin-persistedstate`，落地 auth / spaces / document / app 四个 store → **已在 F4 完成**
- F9：引入 `markdown-it` + `highlight.js` + `KaTeX` + `DOMPurify`，落地 `utils/markdown.ts` 与 `MarkdownViewer.vue` → **已在 F9 完成**
- 部署：生产环境 `VITE_API_BASE` 应为空或与反向代理路径一致，不写死后端内网地址

### F2 插件骨架（2026-11-26）

**状态**：✅ 已完成（2026-11-26）　**依赖**：F1

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/plugins/base.ts` | 4 类契约类型 + `PluginMeta`（唯一来源） |
| `frontend/src/plugins/registry.ts` | 3 个插槽的注册 / 注销 / 查询 / 自检视图 |
| `frontend/src/plugins/index.ts` | `registerAll()` 唯一注册入口 |
| `frontend/src/plugins/{renderer,panel,toolbar}/index.ts` | 3 个插槽目录，声明实现约定 |
| `frontend/scripts/check-registry.ts` | 注册表自测脚本（8 条断言） |

#### 契约类型

| 契约 | 关键成员 | 用途 |
|---|---|---|
| `RendererPlugin` | `meta` / `transform(html, context)` | 在内置渲染之后追加自定义处理 |
| `PanelPlugin` | `meta` / `key` / `title` / `component` | 阅读页 / 编辑页右侧挂载面板 |
| `ToolbarExtension` | `meta` / `icon` / `tooltip` / `execute(context)` | 编辑器工具栏追加按钮 |
| `PluginMeta` | `name` / `version` / `description` | 插件元信息（与后端 `PluginMeta` 字段对齐） |

#### 关键决策

1. **契约类型只定义在 `plugins/base.ts`**：与后端 `app/plugins/base.py` 的定位一致（唯一契约来源），避免同一契约在多处声明产生漂移。
2. **注册表用 `Map` 而非数组**：以 `meta.name` 为键，同名重复注册时后注册的**覆盖**先注册的。这比数组 `push` 更安全 —— 数组会让同一插件被叠加执行多次（渲染器插件会被重复 `transform`）。开发期热替换实现时也只需重新注册。
3. **提供 `unregister*(name)`**：前端插件可能有生命周期（如面板随用户登出失效），注册表必须提供摘除能力，否则只能整体重建注册表。
4. **查询函数返回副本**：`allRenderers()` 等返回 `[...map.values()]`，调用方拿到的数组改动不影响注册表内部状态。
5. **渲染器插件契约是「变换后处理」而非「接管渲染」**：内置渲染（markdown-it）由 `utils/markdown.ts` 负责，插件只在其后追加处理。理由是前端不承担完整 Markdown 渲染职责（后端 B8 已有权威渲染实现），前端插件只需处理「后处理」这一层。
6. **`EditorContext` 提供 `insert` 回调**：工具栏扩展不应直接操作编辑器实例（会与具体编辑器实现耦合），而是通过回调把文本交回编辑器插入。这让工具栏扩展与 CodeMirror / textarea 的选择无关。
7. **`PluginMeta` 保留 `version` 与 `description`**：当前无用，但插件清单要在后台（F14）展示，且后续插件热更新需要版本号判定，保留成本极低。
8. **`registerAll()` 目前为空实现**：与后端 `app/plugins/__init__.py` 的 `register_all()` 对称。三个插槽均只有契约与注册表，按 YAGNI 原则不写空壳插件实现。

#### 自测结果

`npm run check:registry` —— 8 条断言全部通过：

| 断言 | 结果 |
|---|---|
| 注册后渲染器 / 面板 / 工具栏可见 | ✅ |
| 同名重复注册不叠加（覆盖而非 push） | ✅ |
| 注销后三类插槽清空 | ✅ |
| 自检视图结构正确 | ✅ |

#### 实现与设计的偏差

1. **注册表用 `Map` 而非前端规则示例中的数组**：见上「关键决策 2」。规则 §12.3 给的是数组写法，本实现按上述理由改为 `Map`，注册 / 查询 / 注销的对外接口签名保持不变。
2. **`registrySnapshot()` 返回插件名数组而非完整对象**：自检视图只需展示「有哪些插件」，返回完整对象会带上组件实例，不便序列化。
3. **未提供 `registerAll()` 的实现级调用入口挂载**：`main.ts` 中暂未调用 `registerAll()`（因为它是空实现）。F9/F11 落位具体插件时，需在 `main.ts` 中调用一次。
4. **未实现插件热更新与版本冲突检测**：契约保留了 `version` 字段，但注册表不做版本比对。理由是当前无插件生态，YAGNI。

#### 遗留待办

- F9：Markdown 渲染组件消费 `allRenderers()`，实现渲染后处理链路 → **已在 F9 完成**
- F11：编辑器工具栏消费 `allToolbars()`，按 `icon` 动态渲染按钮 → **已在 F11 完成**
- F10 / F12：阅读页与编辑页右侧消费 `allPanels()`，面板组件用 `defineAsyncComponent` 懒加载 → **已在 F10 / F12 完成**
- F14：后台管理页可展示 `registrySnapshot()` 的插件清单（对齐后端 `GET /api/plugins`） → **已在 F14 收尾完成**（后台「插件」Tab 展示 renderer / storage / exporter 三类插槽的注册快照）

---

### F3 API 层（2026-11-26）

**状态**：✅ 已完成（2026-11-26）　**依赖**：F1

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/api/types.ts` | 全部请求 / 响应类型，与后端 `app/schemas/*.py` 一一对应 |
| `frontend/src/api/http.ts` | Axios 实例 + 请求/响应拦截器 + `ApiError` + CSRF 生命周期 |
| `frontend/src/api/auth.ts` | 认证接口（6 个）+ 公开配置接口 |
| `frontend/src/api/spaces.ts` | 文档库接口（7 个）+ 文档树接口 |
| `frontend/src/api/documents.ts` | 文档接口（8 个）+ 渲染预览 + PDF 导出 |
| `frontend/src/api/history.ts` | 历史版本接口（5 个） |
| `frontend/src/api/search.ts` | 搜索接口（1 个） |
| `frontend/src/api/attachments.ts` | 附件接口（5 个） |
| `frontend/src/api/admin.ts` | 后台接口（11 个）+ 插件清单 |
| `frontend/src/api/index.ts` | API 层统一出口 |
| `frontend/src/utils/contract.ts` | 契约陷阱处理纯函数（根节点过滤、doc_count 修正、树查找） |
| `frontend/src/router/index.ts` | 接入 401 处理器（会话失效跳登录页） |
| `frontend/scripts/check-api.ts` | 40 接口联调自测脚本（68 条断言） |
| `frontend/scripts/cookie-jar.ts` | Node 环境 Cookie jar（自测脚本专用） |
| `backend/scripts/add_test_admin.py` | 把自测账号加入管理员白名单 |

#### 接口覆盖对照（§6.5.1）

| 域 | 接口数 | 前端文件 | 覆盖 |
|---|---|---|---|
| 认证 | 6 | `api/auth.ts` | ✅ 全部 |
| 文档库 | 7 | `api/spaces.ts` | ✅ 全部 |
| 文档 | 8 | `api/documents.ts` | ✅ 全部 |
| 文档树 | 1 | `api/spaces.ts` | ✅ 全部 |
| 渲染 | 2 | `api/documents.ts` | ✅ 全部 |
| 搜索 | 1 | `api/search.ts` | ✅ 全部 |
| 附件 | 5 | `api/attachments.ts` | ✅ 全部 |
| 导出 | 3 | `api/documents.ts` | ✅ 全部 |
| 配置 | 1 | `api/auth.ts` | ✅ 全部 |
| 后台 | 11 | `api/admin.ts` | ✅ 全部 |
| 系统 | 2 | `api/http.ts` / `api/admin.ts` | ✅ 全部 |

#### 关键决策

1. **CSRF Token 自动重试机制**：收到 403 且 message 含「CSRF」时，自动重新拉取 Token 并重放原请求一次（用 `X-PerDoc-Csrf-Retried` 标记头防死循环）。这从根上消除了 §6.5.4 陷阱一 —— 前端即使漏了覆盖 Token 的动作，写操作也不会失败。刷新 Token 必须走 `http` 实例而非裸 axios，因为 Token 存在会话 Cookie 里，裸请求会拿到匿名 Token 导致重试仍失败。
2. **401 不清除本地 CSRF Token**：401 可能只是「该接口需要登录」（游客访问 `/auth/me`），此时会话与 Token 依然有效，清掉反而让后续写操作丢失 Token。Token 失效由 CSRF 自动重试兜底。
3. **401 只在「原本已登录」时才跳登录页**：引入会话状态标记（`markSessionActive` / `markSessionInactive`）。游客浏览公开页面时 `/auth/me` 返回 401，不应被强制打断；只有已登录用户的会话中途失效才引导重新登录。
4. **`ApiError` 携带结构化信息**：`status` / `code` / `detail` 齐备，并提供 `isConflict`（乐观锁冲突）与 `isCsrfFailure` 两个语义化判定，避免调用方到处比对状态码。
5. **拦截器只对网络错误与 5xx 弹窗**：403 / 404 / 409 交给调用方按业务语义处理（前端规则 §4.2「不要在拦截器和调用方重复弹同一个提示」）。5xx 与网络错误由拦截器统一 `ElMessage.error`。
6. **401 处理用可注入钩子而非直接 import router**：api 层不依赖 router，避免 router 初始化时 import 页面组件形成循环依赖。钩子由 `router/index.ts` 在启动时注册。
7. **契约陷阱收敛到 `utils/contract.ts`**：根节点剥离（`stripRootNode`）、文档数修正（`fixDocCount`）、搜索结果过滤（`filterRootSearchItems`）集中一处，避免每个组件各写一遍导致口径不一致。
8. **`QueryParams` 用 `object` 而非 `Record<string, unknown>`**：接口参数是具名 interface，没有索引签名，赋给 `Record<string, unknown>` 会触发 TS2345。Axios 内部自行序列化。
9. **PDF 导出走原生 `fetch`**：导出返回二进制流而非 JSON，Axios 的响应拦截器会把响应体解包成 data，拿不到 Blob。用 `fetch` 直接取 Blob 并触发下载。
10. **CSRF Token 存储做环境适配**：浏览器用 localStorage（跨刷新保留），Node 自测脚本退化为内存 Map。同一套 API 层在两种环境都能跑，无需为自测另写一份。
11. **`api/index.ts` 是唯一出口**：组件只从 `@/api` 导入，不直接 import 具体文件，便于后续调整模块划分。

#### 自测结果

`npm run check:api`（后端 + dev server 均已启动）—— **68 条断言全部通过**：

| 分组 | 断言数 | 结果 |
|---|---|---|
| 系统与配置 | 2 | ✅ |
| CSRF 生命周期 | 3 | ✅ |
| 认证（含 401 边界、陷阱一） | 7 | ✅ |
| 文档库（CRUD + is_owner） | 6 | ✅ |
| 文档树与文档（含 409 冲突、move/open/publish） | 12 | ✅ |
| 渲染预览 | 2 | ✅ |
| 历史版本（列表/详情/diff/恢复） | 5 | ✅ |
| 搜索（全局 + 库内、scope 与 engine） | 4 | ✅ |
| 附件（上传/元信息/列表/http_path） | 4 | ✅ |
| 导出 | 2 | ✅（导出功能默认关闭，已跳过 PDF 内容验证） |
| 私有库访问 | 3 | ✅ |
| 后台（统计/库/用户/日志/配置/建用户/禁用/重置密码/重建索引） | 10 | ✅ |
| CSRF 自动重试 | 1 | ✅ |
| 清理与登出 | 7 | ✅ |

浏览器端实测（走 Vite 代理，真实 Cookie）：

| 项 | 结果 |
|---|---|
| `GET /auth/csrf` | ✅ 43 位 token，`header_name` 正确 |
| 公开配置读取 | ✅ `site_name=per_doc`，`allow_register=true` |
| 文档库列表 | ✅ 14 个库，分组正确 |
| 登录 → 覆盖 Token | ✅ |
| 创建文档库（写操作） | ✅ `is_owner=true` |
| 创建 / 更新文档（乐观锁） | ✅ version 正确递增 |
| 读取文档树 | ✅ `total=3`，根节点唯一 |
| 删除与登出 | ✅ |

#### 实现与设计的偏差

1. **开发端口从 8181 改为 8281**：本机 `localhost:8181` 被存量 MinDoc（参照实现）占用，且 `localhost` 解析到 IPv6 `::` 会优先命中 MinDoc，导致 Vite 代理打到错误的服务上（实测返回 MinDoc 的登录页 HTML）。per_doc 后端改用 8281 并在 `.env.development` 中写明 `127.0.0.1` 而非 `localhost`。**这是开发环境配置，不影响生产部署**（生产由反向代理决定端口）。
2. **新增 CSRF 自动重试机制**：§6.5.4 陷阱一只要求「登录后用新 token 覆盖缓存」，本实现额外做了「Token 失效时自动重取并重试」。代价是多一次往返请求，收益是彻底消除一类难以定位的 403。
3. **新增会话状态标记**：§6.5.3 只说「401 跳登录页」，但未区分「游客访问受限接口」与「已登录会话失效」。本实现按后者才跳转，避免游客浏览公开页面时被强制踢到登录页。
4. **`ApiError` 增加 `notified` 字段**：标记错误是否已由拦截器提示，供调用方判断是否需要再弹一次窗。
5. **未引入 MSW**：前端规则 §11 建议用 MSW 提供假数据。本模块的验证方式是**真实后端联调**（68 条断言覆盖全部 40 个接口），比 mock 更能验证契约一致性，故未引入 MSW。若后续需要离线开发或前端并行开发时后端未就绪，再引入。
6. **`exportPdf` 未走 `http` 实例**：导出需要 Blob，且不走 CSRF 校验（后端导出是只读操作），故直接用原生 fetch。
7. **`api/types.ts` 中可空字段用 `| null` 而非 `?`**：后端 Pydantic 显式返回 `null` 而非省略字段，前端按 `| null` 处理更准确。

#### 遗留待办

- F4：状态层需在应用启动时调 `GET /api/auth/csrf` 初始化 Token，并调 `GET /auth/me` 恢复登录态（`markSessionActive`） → **已在 F4 完成**
- ~~F4：路由守卫 `router.beforeEach` 需实现 —— `meta.requiresAuth` 已声明，但判断依赖 F4 的 `auth` store~~ → **已在 F4 完成**
- ~~F6：登录页需处理 401「账号或密码错误」，并用 `LoginResponse.csrf_token` 覆盖 Token（`api/auth.ts` 的 `login()` 已内置）~~ → **已在 F6 完成**
- F9：`MarkdownViewer.vue` 消费 `DocumentOut.content`（服务端渲染的 HTML），前端渲染器作为「后处理」层 → **已在 F9 完成，但方案不同**（前端从 `markdown` 源码自行渲染，不复用后端 `content`，理由见 F9 完成记录）
- F12：编辑页需处理 409 —— `ApiError.isConflict` 已就绪，提示「内容已被其他会话修改，是否加载最新版本？」 → **已在 F12 完成**
- F14：后台页消费 `GET /admin/*` 11 个接口；导出按钮显示与否依赖 `GET /export/formats` 的 `enabled` → **已在 F14 完成**（F17 后后台接口扩为 **14 个**：13 个 `/admin/*` + `GET /api/plugins`）
- F7：首页卡片需用 `fixDocCount` 修正文档数，`default_cover` 需前端自带默认资源（后端不提供 `/static/images/*`） → **已在 F7 完成**（前端自带渐变封面；F17 后后端亦提供 `/static` 默认资源，两端并存）
- 部署：生产环境 `VITE_API_BASE` 留空（走同源反向代理）；若跨域则需设 `PER_DOC_CORS_ORIGINS` 为前端实际域名

---

### F4 状态层（2026-11-26）

**状态**：✅ 已完成（2026-11-26）　**依赖**：F3

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/stores/auth.ts` | 登录 / 登出 / 恢复登录态 / 注册 / 改密 |
| `frontend/src/stores/spaces.ts` | 文档库列表、分组归类、当前库、文档树 |
| `frontend/src/stores/document.ts` | 当前文档、草稿、脏标记、乐观锁保存、自动保存 |
| `frontend/src/stores/app.ts` | 主题、侧栏折叠、公开配置 |
| `frontend/src/stores/index.ts` | 状态层统一出口 |
| `frontend/src/bootstrap.ts` | 启动引导：主题 → 公开配置 → 恢复登录态，对外暴露 `readyPromise` |
| `frontend/src/router/index.ts` | 接入 `beforeEach` 守卫（`meta.requiresAuth`） |
| `frontend/src/main.ts` | 装配持久化插件、调用 `registerAll()` 与 `bootstrap()` |
| `frontend/scripts/check-stores.ts` | 状态层联调自测脚本（52 条断言） |

#### 关键决策

1. **守卫必须等启动引导完成**：路由守卫是**同步判定**，而登录态恢复是**异步请求**。若守卫不等待，首次导航会在 `fetchMe()` 返回前就把 `/manage` 判成未登录并跳走 —— 即使用户实际已登录。故 `bootstrap.ts` 导出 `readyPromise`，守卫 `await` 它再做判定。
2. **展开态不落库**：后端树节点带 `is_open` 字段与 `POST .../open` 接口，但展开/收起是纯 UI 偏好，读路径隐式改写会导致「读一次就展开」。本模块只在本地维护展开态，不写后端。
3. **CSRF Token 不在 store 里重复维护**：Token 的生命周期（启动取、登录覆盖、登出重取、403 自动重试）已由 `api/http.ts` 统一管理。store 再存一份会出现两处状态不一致，且登录响应里的新 Token 极易被漏覆盖 —— 这正是 §6.5.4 陷阱一的成因。
4. **文档 store 单独记录 `currentKey`（文档库标识）**：接口路径用的是**标识**而非数字 id，`current.space_id` 是数字，直接拿来拼路径必然 404。故单独存一份字符串标识。
5. **乐观锁冲突不静默重试**：409 时把异常抛给调用方（编辑页弹「内容已被其他会话修改」）。静默重试会覆盖掉别人的修改 —— 那是有损的。
6. **冲突后保留未保存内容**：409 时 `save()` 的 `finally` 只清 `saving` 标志，**不动** `draft` 与 `dirty`。用户的编辑内容必须留在编辑器里，否则一次冲突就丢稿。
7. **自动保存「尽力而为」**：500ms 防抖 + 30s 静默双定时器。自动保存失败**静默**（不弹窗），只有手动保存才提示错误 —— 自动保存每 30 秒可能触发一次，弹窗会变成噪音。
8. **`save()` 的 version 取值可被显式覆盖**：默认用 `current.version`；显式传入 `patch.version` 用于测试冲突路径。这是让 409 可测的唯一入口。
9. **持久化只存「必要字段」**：`auth` 不持久化用户详情（每次启动重新拉取，避免展示过期昵称 / 邮箱）；`app` 只持久化主题与侧栏折叠。持久化用户详情会在用户改昵称后长期显示旧值。
10. **主题初值取系统偏好，持久化插件在启动时覆盖**：插件的水合发生在 store 创建后，因此初值只需给出合理兜底。
11. **`app` store 的浏览器 API 做了环境判断**：`window.matchMedia` / `document.documentElement` 在 Node 自测脚本里不存在，直接访问会抛 `ReferenceError`。统一走 `isBrowser()` 判断。
12. **分组归类在前端做**：`SpaceListOut.groups` 只给出分组名列表，「哪些库属于哪个组」需要按 `group_name` 归类，在前端 computed 中完成，避免多发一次请求。

#### 自测结果

`npm run check:stores`（后端运行中）—— **52 条断言全部通过**：

| 分组 | 断言数 | 覆盖内容 |
|---|---|---|
| app store | 4 | 公开配置、站点名、允许注册标记、主题切换 |
| auth store | 8 | 游客态、注册、恢复登录态、登录、用户同步 |
| spaces store | 12 | 列表、分组、文档数修正、根节点剥离、树查找、建库 |
| document store | 14 | 新建、加载、草稿脏标记、保存、version 递增、409 冲突、冲突后不丢稿 |
| 私有库访问 | 3 | 创建者读权限、提交密码、授权后保持 |
| 清理与登出 | 6 | 删库、登出清空、重取 Token |

浏览器实测（真实后端 + Vite 代理）：

| 项 | 结果 |
|---|---|
| 应用启动 | ✅ 主题已应用（`data-theme="light"`） |
| 访问 `/manage`（未登录） | ✅ 跳转 `/login?redirect=/manage` |
| 登录后 Token 覆盖 | ✅ 登录前后 Token 不同，本地缓存已更新 |
| `GET /auth/me` | ✅ 返回当前用户 |

#### 实现与设计的偏差

1. **新增 `bootstrap.ts` 模块**：设计未指定启动引导的落位。放在 `main.ts` 内会让 `main.ts` 承担「装配 + 引导」两件事；且 `router/index.ts` 需要 `readyPromise`，若引导逻辑在 `main.ts` 里就会形成 router → main → router 的循环依赖。故独立成文件。
2. **新增 `stores/index.ts` 出口**：设计未要求，但与 `api/index.ts` 的「唯一出口」约定对称，组件从 `@/stores` 导入。
3. **`auth` store 不持久化用户信息**：与前端规则 §5.3「只持久化必要字段」一致。规则未逐项列举具体字段。
4. **未实现「多文档库切换时的树缓存」**：当前切库即重新拉树。文档树是唯一事实来源，缓存会引入一致性问题；代价是切库多一次请求，属可接受取舍。
5. **未实现「文档列表分页 / 虚拟滚动」**：树的加载是一次性全量返回（后端 B6 决策），前端按一次性数据处理。文档量极大时的性能优化属 F8 的范围。
6. **`spaces` store 同时返回 `tree` 与 `rawTree`**：`rawTree` 含根节点，仅供调试与契约核对；组件一律消费 `tree`。这是为了让自测脚本能断言「根节点确实被剥离了」。

#### 遗留待办

- F7：首页消费 `spaces` store 的列表与分组；「最近更新」需后端提供按修改时间排序的接口（当前 `SpaceListOut` 无排序参数） → **已在 F7 完成**（前端按 `modify_time` 本地排序取前 3 个库）
- F8：文档树组件消费 `spaces.tree`，拖拽排序走 `POST .../move` → **已在 F8 完成**
- F10 / F12：阅读页与编辑页消费 `spaces.tree` + `document` store → **已在 F10 / F12 完成**
- F11：编辑器工具栏消费 `allToolbars()`；F9 的 `MarkdownViewer.vue` 消费 `allRenderers()` → **已在 F11 完成**
- F14：后台页可直接用 `spaces` store 的加载态，但统计口径需按 §6.5.4 修正根节点 → **已在 F14 完成**

---

### F5 通用组件（2026-11-26）

**状态**：✅ 已完成（2026-11-26）　**依赖**：F1

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/components/EmptyState.vue` | 空状态占位（图标 + 标题 + 说明 + 可选动作按钮） |
| `frontend/src/components/LoadingWrapper.vue` | 加载 / 错误 / 空数据 / 正常内容 四态切换 |
| `frontend/src/components/PageHeader.vue` | 页面标题栏（标题 + 说明 + 右侧操作插槽） |
| `frontend/src/components/DiffViewer.vue` | 版本差异对比（F13 的基础组件） |
| `frontend/src/components/SiteHeader.vue` | 站点顶栏（标识 + 全局搜索 + 主题切换 + 用户菜单） |
| `frontend/src/views/ComponentsDebugView.vue` | 组件自测页（仅开发环境） |

#### 关键决策

1. **`LoadingWrapper` 统一四态切换**：加载中 / 出错 / 空数据 / 正常内容。每个页面各写一遍 `v-if` 分支会导致空状态文案与加载样式不一致，且新页面容易漏掉空态分支。
2. **`DiffViewer` 消费后端 `DiffOut.lines`，不自行计算差异**：后端 B9 已用 `difflib` 算好行级差异（删除在上、新增在下）。前端再算一遍会出现两套口径，且中英文换行处理不一致。
3. **`DiffViewer` 支持紧凑模式**：行号列在抽屉内嵌时是噪音。紧凑模式只隐藏行号，差异着色保留 —— 历史抽屉（F13）与全文对比弹窗可共用同一个组件。
4. **`SiteHeader` 的搜索框跳首页带 `?q=`**：搜索结果页与文档库首页是同一页（原型 `02-home.html` 未单列搜索页）。首页负责按 `q` 参数渲染搜索结果，避免多一个页面与一套路由。
5. **`SiteHeader` 的用户菜单不区分管理员**：后台入口对非管理员显示后会被后端 403 拦下。为隐藏入口而后端无「当前用户是否管理员」的公开接口（F14 才有），故先统一显示，由后台页给出「无权限」提示。
6. **组件自测页仅在开发环境注册**：路由表用 `import.meta.env.DEV` 判断后 `splice` 插入，生产构建时整段被 tree-shaking，产物中无此页面。
7. **自测页放在 `views/` 而非 `components/`**：它是路由级页面，不是可复用组件。

#### 自测结果

浏览器实测（`/__components`）：

| 项 | 结果 |
|---|---|
| EmptyState 渲染 | ✅ 3 个实例（带说明 / 仅标题 / 带按钮） |
| LoadingWrapper 四态 | ✅ 4 个实例（加载 / 错误 / 空 / 正常内容） |
| 错误态重试按钮 | ✅ 点击后动作计数递增 |
| DiffViewer 混合差异 | ✅ 统计 `+2 / -1`，行号列正确 |
| DiffViewer 仅新增模式 | ✅ 统计 `+1 / -0`，行数 2（正常 + 紧凑各 1） |
| DiffViewer 空差异 | ✅ 显示「两个版本内容完全一致」 |
| 紧凑模式 | ✅ 行号列隐藏，着色保留 |
| 模式切换交互 | ✅ 单选按钮状态正确切换 |
| `npm run type-check` | ✅ 0 错误 |
| `npm run lint` | ✅ 0 问题 |
| `npm run build` | ✅ 构建成功，自测页未进入产物 |

#### 实现与设计的偏差

1. **组件清单比设计多了三个**：设计只提「EmptyState / DiffViewer 等」，实际落地 5 个 —— 补了 `LoadingWrapper`（四态统一）、`PageHeader`（页头统一）、`SiteHeader`（顶栏统一）。这三个在 F7–F15 的每个页面都会被复用，提前抽出比各页重复写更省。
2. **未引入 `components/` 下的业务组件**：`DocTree.vue`（F8）、`MarkdownViewer.vue`（F9）、`MarkdownEditor.vue`（F11）、`HistoryDrawer.vue`（F13）属后续模块，按「不夹带其他模块功能」原则不在本模块实现。
3. **`DiffViewer` 未做语法高亮**：差异内容是 Markdown 源码而非 HTML，高亮需引入 markdown-it + highlight.js（F9 一并引入），本模块只做行级着色。
4. **`SiteHeader` 未做移动端抽屉化**：侧栏抽屉化属 F16 移动端适配。
5. **`EmptyState` 的图标用字符串而非组件引用**：Element Plus 图标已在 `main.ts` 全量注册，用字符串 + `<component :is>` 动态取用，避免每个调用点都要 import 图标。

#### 遗留待办

- F8：`DocTree.vue` 的空状态复用 `EmptyState` → **已在 F8 完成**
- F9：`MarkdownViewer.vue` 可复用 `LoadingWrapper` 的加载态 → **保留**：渲染组件是纯展示组件，加载态由父级（阅读页 / 编辑页）承担，组件本身无异步数据源
- F13：`HistoryDrawer.vue` 内嵌 `DiffViewer`（紧凑模式） → **已在 F13 完成**
- F14：后台页的表格空状态复用 `EmptyState` → **已在 F14 完成**
- F16：`SiteHeader` 的搜索框在移动端需折叠为图标 → **已在 F16 完成**（窄屏折叠为图标按钮，点开展开整行输入框）

---

### F6 登录页（2026-11-26）

**状态**：✅ 已完成（2026-11-26）　**依赖**：F3,F4

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/views/LoginView.vue` | 登录 + 注册双模式表单，redirect 跳转 |

#### 关键决策

1. **登录与注册共用一个页面、双模式切换**：两者表单字段高度重叠（账号 / 密码），分两个页面会造成视觉与逻辑重复。原型 `01-login.html` 只有登录，注册入口由 `allow_register` 决定是否显示。
2. **注册入口由 `GET /api/options` 的 `allow_register` 决定**：后端 B13 已把「是否允许注册」做成运行时配置，前端必须在进入页面时读一次 —— 否则关闭注册后前端仍显示注册入口，用户提交才报错。
3. **前端校验规则与后端 `core/identity.py` 对齐**：账号正则 `^[a-zA-Z0-9][a-zA-Z0-9.-]{2,50}$`、密码 8~64 位且含字母与数字。前端校验是为了即时反馈，后端校验才是权威 —— 两套规则必须一致，否则会出现「前端放过但后端拒绝」的困惑。
4. **密码强度用自定义 validator 而非正则**：需要「同时包含字母和数字」这一组合判断，正则表达不了「非空且含字母且含数字」的完整语义。
5. **不自行区分「账号不存在」与「密码错误」**：后端对两种情况返回同一提示（防账号枚举），前端直接展示后端文案。
6. **注册成功后回填账号、回到登录模式**：注册接口不自动登录（后端口径），若让用户重新输入账号密码是多余操作。回填账号后用户只需输密码。
7. **`redirect` 参数做开放重定向防护**：只接受以 `/` 开头且不以 `//` 开头的路径。`//evil.com` 会被浏览器当作协议相对 URL 跳到外站。
8. **已登录用户访问登录页时重定向**：路由守卫在登录态未恢复时也会放行本页（`public`），故在 `onMounted` 里补一次重定向。
9. **顶部错误提示用 `el-alert` 而非 `ElMessage`**：登录失败是需要用户读懂并重试的信息，`ElMessage` 一闪而过；`ElMessage` 只用于「登录成功」这类结果通知。
10. **表单用 `label-position="top"`**：原型 `01-login.html` 是标签在上的竖排布局，Element Plus 的默认 `label-position="right"` 会与原型不一致。

#### 自测结果

浏览器实测（真实后端 + Vite 代理）：

| 项 | 结果 |
|---|---|
| 页面渲染 | ✅ 标题 / 说明 / 用户名 / 密码 / 记住我 / 登录 / 注册入口 |
| 布局 | ✅ 卡片宽 400px 居中，背景 `rgb(247,248,250)` |
| 错误密码 | ✅ 提示「账号或密码错误」，停留在登录页 |
| 正确密码 | ✅ 提示「登录成功」，跳转 `/` |
| 登录后 Token | ✅ 本地缓存已写入新 Token |
| 守卫带 redirect | ✅ 访问 `/manage` → `/login?redirect=/manage` |
| 登录后回跳 | ✅ 登录后跳回 `/manage` |
| 注册模式切换 | ✅ 5 个输入框（账号 / 昵称 / 邮箱 / 密码 / 确认密码） |
| 两次密码不一致 | ✅ 校验提示「两次输入的密码不一致」 |
| 注册成功 | ✅ 提示「注册成功，请登录」，切回登录模式 |
| 注册后账号回填 | ✅ 账号已填入，密码已清空 |
| 新账号登录 | ✅ 登录成功，跳转 `/` |

#### 实现与设计的偏差

1. **未实现「忘记密码」入口**：后端 B4 已明确「不实现邮件找回」（项目边界不含 SMTP），原型上的「忘记密码？」链接无对应后端能力，故未实现。
2. **未实现验证码**：存量系统有 `ENABLED_CAPTCHA` 配置，但 per_doc 已裁剪该能力（B14 迁移时丢弃该配置项），后端无验证码校验接口。
3. **注册表单多两个选填字段**（昵称 / 邮箱）：后端 `RegisterRequest` 支持这两个字段，原型未展示。补上是因字段已在契约中，且选填不影响主流程。
4. **未做「登录失败次数限制」的前端提示**：后端有 `LoginAttemptLimiter`（锁定策略），前端在收到 401 时只展示后端文案。若后端返回锁定提示，前端会一并展示 —— 不额外实现倒计时 UI。
5. **`el-form` 未开启 `scroll-to-error`**：Element Plus 默认会滚动到第一个错误项，当前表单较短，不需要额外处理。

#### 遗留待办

- ~~F7：首页需处理 `?q=` 参数，渲染搜索结果并消费 `SearchResultOut`（含 `filterRootSearchItems` 过滤根节点）~~ → **已在 F7 完成**
- F14：登录页若需区分「管理员 / 普通用户」，需后端提供当前用户的管理员标记（当前只有 `GET /admin/users` 返回 `is_admin`） → **已解决**（`MemberOut` 新增 `is_admin` 计算字段，由 `option_service.is_admin_account()` 按管理员白名单回填；`GET /auth/me` 与 `POST /auth/login` 响应均携带；前端顶栏据此显隐「后台管理」入口，路由守卫 `meta.requiresAdmin` 兜底拦直接输 URL 的访问）
- 部署：生产环境若站点名非 `per_doc`，`document.title` 由 `meta.title` 拼接，后缀仍是 `· per_doc`（若需跟随站点名需改 `router.afterEach`） → **已在 F17 完成**（`router.afterEach` 改为按 `useAppStore().siteName` 动态拼接）

---

### F7 首页（2026-11-27）

**状态**：✅ 已完成（2026-11-27）　**依赖**：F3,F4

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/views/HomeView.vue` | 首页编排：模式切换、数据加载、事件路由 |
| `frontend/src/components/HomeSpaceGrid.vue` | 主区：卡片网格 + 分类分组（含加载 / 错误 / 空三态） |
| `frontend/src/components/HomeAside.vue` | 右栏：最近更新 + 统计 + 新建入口 |
| `frontend/src/components/SpaceCard.vue` | 文档库卡片（自带封面、可见性标签、修正后的文档数） |
| `frontend/src/components/SearchResultList.vue` | 搜索结果列表（摘要、分页、LIKE 降级提示） |
| `frontend/src/components/SpaceCreateDialog.vue` | 新建文档库对话框（表单 + 校验） |
| `frontend/src/composables/useRecentDocuments.ts` | 「最近更新」加载逻辑（并发取数、去重、排序） |
| `frontend/src/utils/contract.ts` | 新增 `cleanSnippet`（摘要清理）、修正 `filterRootSearchItems` |
| `frontend/scripts/check-tree.ts` | F7/F8 共用的契约与树算法自测脚本 |

#### 关键决策

1. **首页双模式由 `?q=` 切换，不单列搜索页**：原型 `02-home.html` 未单列搜索页，顶栏搜索框回车后跳首页并带 `?q=`。单列搜索页会多一个路由与一套骨架，且用户从搜索结果回到库列表需要多一次跳转。
2. **卡片封面由前端自绘，不消费 `space.cover`**：后端 `cover` 默认值指向 `/static/images/default-cover.svg`，但后端未挂载 StaticFiles（§6.5.10）。直接引用会出现裂图，故用「库名首字 + 三档渐变」自绘封面。
3. **「最近更新」只拉修改时间最近的 3 个库**：后端没有「最近更新文档」的接口。对全部库各调一次 `GET .../documents` 在库多时请求数会失控，故按库的 `modify_time` 排序取前 3 个再合并，按文档 `modify_time` 取前 8 条。
4. **根节点从「最近更新」中剔除**：根节点是真实文档，会出现在文档列表里。判定用 `isRootNode`（按 `identify === 'root'`），因为文档列表接口返回了 `identify` 字段。
5. **搜索结果的根节点过滤改用 `parent_id`**：`filterRootSearchItems` 原按 `document_name === 'root'` 过滤，但根节点的**展示名**是「空白文档」，`root` 只是它的 `identify` —— 而搜索结果**不携带 `identify` 字段**，原过滤完全无效。改用 `parent_id === 0` 判定：根节点是树中唯一 `parent_id = 0` 的节点。此缺陷在浏览器实测时发现并修复。
6. **搜索摘要做轻量 Markdown 清理**：后端 `build_snippet` 从 Markdown 源码截取摘要，会带上 `#`、`|`、`` ``` `` 等标记符号。新增 `cleanSnippet` 做视觉清理（去掉标题标记、表格分隔行、围栏标记、表格竖线）。**注意**：后端摘要已把换行压成空格，故清理不能依赖行首锚点定位标题标记。
7. **新建文档库对话框独立成组件**：表单字段与后端 `SpaceCreate` 契约一一对应；标识留空时后端自动推导，前端不做强制校验（纯中文名无法转出 ASCII 前缀，后端会退化为「前缀 + 随机后缀」）。
8. **访问密码校验与 `is_private` 联动**：切到私有时密码必填（用 `validator` 而非 `required`，因为规则依赖 `form.isPrivate`）；公开库不传密码（后端会忽略并丢弃）。
9. **搜索模式下的分页**：消费 `SearchResultOut` 的 `total` / `page` / `page_size`，翻页重新请求而非前端切片。
10. **`engine === 'like'` 时给出提示**：说明「精确匹配未命中，当前为模糊结果」。不暴露具体引擎名，只说明精确度差异。

#### 自测结果

浏览器实测（真实后端 + Vite 代理）：

| 项 | 结果 |
|---|---|
| 首页渲染 | ✅ 标题「全部文档库」、描述「共 14 个文档库 · 25 篇文档」 |
| 卡片网格 | ✅ 14 张卡片，封面首字、可见性标签、文档数正确 |
| 文档数修正 | ✅ 后端 `doc_count=3` 显示「2 篇文档」（已扣根节点） |
| 分类分组 | ✅ 「默认分组」下 14 条链接 |
| 统计 | ✅ 文档总数 25 / 文档库 14 / 分组 1 |
| 最近更新 | ✅ 7 条，根节点已剔除，仅剩正常文档 |
| 搜索模式 | ✅ `?q=用户` 返回 5 条，标题 / 摘要 / 所属库 / 时间齐全 |
| 摘要清理 | ✅ `# 用户登录 POST ...` → `用户登录 POST ...` |
| 根节点过滤 | ✅ 搜索结果不含「空白文档」（根节点） |
| 空状态 | ✅ 无库时显示「还没有文档库」+ 新建按钮 |
| `npm run type-check` | ✅ 0 错误 |
| `npm run lint` | ✅ 0 问题 |
| `npm run build` | ✅ 构建成功 |

#### 实现与设计的偏差

1. **「统计」区只做了 3 项**（原型有 4 项）：原型有「附件」与「本月新增」两项，但后端**没有面向普通用户的统计接口**（`GET /api/admin/stats` 是管理员接口且需白名单）。故只展示能从公开数据算出的「文档总数 / 文档库 / 分组」。
2. **首页拆成 4 个组件 + 1 个 composable**：初版 `HomeView.vue` 单文件 589 行，违反前端规则 §13（单文件超 300 行须拆分）。拆分后：`HomeView` 只做编排（模式切换、数据加载、事件路由），主区（`HomeSpaceGrid`）与右栏（`HomeAside`）各自独立，「最近更新」的加载逻辑（并发取数、去重、排序）抽到 `useRecentDocuments`。拆分过程中 Vue 对 `Record` 的 `v-for` 解构类型推导报错（`space` 被推成 `string | number | boolean`），改为传 `SpaceGroup[]` 数组规避。
3. **未实现「导出整库」入口**：后端 B12 已提供 `GET /api/spaces/{key}/export`，但 `enable_export` 默认关闭，且前端需先调 `GET /api/export/formats` 判断 `enabled` 才能决定是否显示按钮。为避免首页出现点了才报错的按钮，本模块未加入，待 F10（阅读页）统一处理导出入口。
4. **卡片未提供「编辑 / 删除文档库」操作**：原型的卡片上没有这两个入口，文档库管理放在后台页（F14）。首页卡片点击只做「打开文档库」。
5. **未实现文档库卡片的下拉菜单**：原型的卡片也没有，保持一致。
6. **「最近更新」不覆盖无文档的库**：库列表按 `doc_count > 0` 过滤，空库不进候选（避免对空库发无谓请求）。

#### 遗留待办

- F8：文档树组件消费 `spaces.tree`，拖拽排序走 `POST .../move` → **已在 F8 完成**
- F10：阅读页顶栏的「导出 PDF」按钮需先调 `GET /api/export/formats` 判断 `enabled`，为 `false` 时不显示 → **已解决**（2026-11-29 复核：`useReaderWrite.ts` 动态 import 后判断 `enabled`，`ReaderToolbar.vue` 按 `exportVisible` 显隐）
- F14：后台页可展示附件数与存储占用（复用 `AdminStatsOut`） → **已在 F14 收尾完成**（统计卡片已含附件数与存储占用）
- 部署：站点公告（`site_description`）在首页以 `el-alert` 展示，为空时整块不渲染 → **已解决**（2026-11-29 复核：`HomeView.vue` 的 `v-if="appStore.siteDescription"` 已实现，属展示口径确认）

---

### F8 文档树组件（2026-11-27）

**状态**：✅ 已完成（2026-11-27）　**依赖**：F4

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/components/DocTree.vue` | 树容器：数据 + 交互 + 落点计算 + 事件编排 |
| `frontend/src/components/DocTreeNode.vue` | 递归节点组件：展开 / 选中 / 拖拽 / 行内操作 |
| `frontend/src/assets/styles/tree.css` | 树的全局样式（递归组件共用，避免 scoped 规则膨胀） |
| `frontend/src/utils/tree.ts` | 树算法纯函数：查找、同级序号计算、环校验、索引 |
| `frontend/scripts/check-tree.ts` | 自测脚本（37 条纯函数断言 + 13 条接口联调断言） |

#### 关键决策

1. **组件不调 API，只抛事件**：前端规则 §4.1 要求组件不直接 import axios。`DocTree` 计算好落点后抛 `move` 事件（携带 `id` / `parentId` / `order`），由父组件（阅读页 / 编辑页）调用 `document store` 的 `moveDocument`。组件因此可在任何页面复用。
2. **树算法抽成纯函数放 `utils/tree.ts`**：落点判定与序号计算是**与 DOM 无关**的算法，抽出来后可在 Node 环境直接单测（`npm run check:tree`），无需起浏览器。与 `contract.ts` 的分工是：`contract.ts` 管「后端契约口径修正」，`tree.ts` 管「树结构算法」。
3. **落点分三区判定**：指针落在行的上 25% 为 `before`（同级插入到该节点之前）、下 25% 为 `after`（同级之后）、中间 50% 为 `inside`（成为其子节点）。这是文件树的通用交互，且落点区域随行高自适应，无需固定像素偏移。
4. **环校验在前端做，后端做二次防线**：拖拽前用 `canDrop` 校验（不能拖到自己、不能拖进自己的子树）。后端 `validate_move` 仍会沿 `parent_id` 向上回溯校验，两层防线不冲突 —— 前端拦截是为了给出友好提示，后端拦截是为了防绕过。
5. **展开态存本地，不写后端**：后端有 `is_open` 字段与 `POST .../open` 接口，但展开/收起是纯 UI 偏好，每次展开都发写请求不划算（读路径隐式改写更会导致「读一次就展开」的意外行为）。首次拿到数据时自动展开顶层节点，之后用户的手动展开状态不再被打乱。
6. **递归组件显式声明 `name`**：`defineOptions({ name: 'DocTreeNode' })`，便于 Vue DevTools 调试与递归自引用（前端规则 §3.3）。
7. **`order` 参数语义按后端实际实现对齐**：后端 `move_document` 的 `target_order` 是「在同级（排除自身）列表中的 1-based 插入下标」，而非「最终的 `order_sort` 值」。前端的 `computeOrder` 按此口径实现：目标在同级列表中的下标（排除被拖动节点）+ 1（before）或 + 2（after）。这一点在联调时用真实接口验证过 —— 最初的实现误按「最终 order_sort」理解，导致序号偏移一位。
8. **行内操作按钮 hover 才显示**：与常见文件树一致，减少视觉噪音。按钮为原生 `button` 而非 Element Plus 组件，避免嵌套组件带来的样式与体积开销。
9. **落点提示用绝对定位的线条**：`before` / `after` 渲染为 2px 横线，`inside` 渲染为整行高亮的边框。样式全部走 CSS 变量，遵守「禁止硬编码颜色」。
10. **树样式提到全局 `assets/styles/tree.css`**：递归组件的每一层都会生成一份 scoped 属性选择器，规则重复且随层级加深而膨胀；且树容器与树节点的样式规则共用。故统一放全局并统一 `pd-tree-` 前缀（前端规则 §13 要求单文件不超 300 行，`DocTreeNode.vue` 拆样式前为 376 行）。

#### 自测结果

`npm run check:tree` —— **50 条断言全部通过**：

| 分组 | 断言数 | 覆盖内容 |
|---|---|---|
| 树查找 | 13 | 按 id 查找、路径父级 / 同级、子节点列表、索引、id 收集 |
| 环校验 | 7 | 拖到自己、拖进直接子节点、拖进深层后代、拖到别的分支 |
| 同级序号计算 | 5 | 拖到首 / 末节点前后、排除被拖动节点后不偏移 |
| 契约口径修正 | 8 | 根节点识别、文档数修正、剥离根节点幂等、搜索结果过滤 |
| 摘要清理 | 4 | 标题标记、表格分隔行、围栏标记、空串 |
| 接口联调 | 13 | 建库 → 建文档 → 移动排序 → 拖入子级 → 成环被拒 → 根节点写保护 → 删除 → 清理 |

浏览器实测（`/__components` 自测页）：

| 项 | 结果 |
|---|---|
| 递归渲染 | ✅ 5 个节点 3 层结构正确 |
| 选中态 | ✅ 点击「数据字典」后高亮切换，事件正常冒泡 |
| 展开 / 折叠 | ✅ 点击带子节点的行后子节点收起 |
| 落点判定 | ✅ 上 25% → `is-before`、中间 → `is-inside`、下 25% → `is-after` |
| 落点序号 | ✅ `before` → 父级 0 序号 1；`after` → 父级 0 序号 2；`inside` → 父级为目标 id 序号 null |
| 行内操作 | ✅ 新建子文档（父级 2）、删除（接口说明）事件均正确 |
| 空树 | ✅ 显示「这个文档库还没有文档」 |
| `npm run type-check` | ✅ 0 错误 |
| `npm run lint` | ✅ 0 问题 |
| `npm run build` | ✅ 构建成功 |

#### 实现与设计的偏差

1. **未使用虚拟滚动**：前端规则 §9 建议「大列表用虚拟滚动」。文档树是一次性全量返回（后端 B6 决策），节点数在数百量级时 DOM 渲染无压力，故本模块不引入虚拟滚动。若单库文档数超过千级，需在 F10 / F12 重新评估。
2. **拖拽用原生 HTML5 Drag & Drop，未引入拖拽库**：原生 API 满足「节点内排序 + 跨层级移动」的需求，且零依赖。代价是移动端（触屏）不支持拖拽 —— 移动端可用行内「新建子文档」替代，属已知取舍。
3. **未实现「拖拽到树外空白区移到顶层」**：原型未体现该交互，未实现。需要时可扩展 `DocTree` 容器自身的 drop 事件。
4. **删除操作在组件内只抛事件，不弹确认框**：确认框属于父页面的职责（不同页面的确认文案不同）。父页面收到 `remove` 事件后应弹确认框再调接口。
5. **树容器未内置「新建文档」按钮**：原型的树上方有一个「＋ 新建文档」按钮，但该按钮的层级归属（顶层 / 某个节点下）取决于页面上下文，故由父页面提供。
6. **`utils/tree.ts` 与 `utils/contract.ts` 存在少量重叠**：两者都有「查找节点」的能力（`findTreeNode` / `findNodeById`）。保留两份是因为 `contract.ts` 的版本服务于契约核对（早期 F3/F4 遗留），`tree.ts` 的版本返回更完整的位置信息。后续可合并，属技术债。

#### 遗留待办

- F10 / F12：阅读页与编辑页接入 `DocTree`，把 `move` 事件接到 `document store` 的 `moveDocument`，把 `remove` 事件接到删除确认弹窗 → **已解决**（2026-11-29 复核：阅读页已接（`ReaderView.vue` 的 `onMove` / `onRemove`）；**编辑页已在 §5.4 A-1 完成** —— `EditorView.vue` 接入 `useTreeWrite.ts` 的 `createDoc` / `moveDoc` / `removeDoc`）
- F10 / F12：树的「新建文档」按钮由父页面提供，传入当前选中节点作为父级 → **已解决**（2026-11-29 复核：`ReaderSidebar.vue` / `DocTree.vue` 的 `create` 事件已实现；编辑页接线见 A-1）
- F12：编辑页树需在保存后刷新（移动不改变内容，但排序会变） → **已在 §5.4 A-2 完成**（`EditorView.vue` 的 `onSave` 保存成功后调 `useEditorTree` 的 `refreshTree()`）
- F9：树节点若要显示「有未保存改动」标记，需消费 `document store` 的 `dirty` 状态 → **已在 §5.4 A-3 完成**（`DocTree.vue` / `DocTreeNode.vue` 消费 `dirty`，`useEditorTree.ts` 计算 `dirtyId`）

---

---

### F9 渲染组件（2026-11-27）

**状态**：✅ 已完成（2026-11-27）　**依赖**：F2

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/utils/markdown.ts` | Markdown 渲染管线（前端唯一渲染入口）：markdown-it 配置、代码高亮、锚点与目录收集、XSS 净化、插件插槽消费 |
| `frontend/src/utils/markdown-math.ts` | 数学公式规则（行内 `$...$` / 块级 `$$...$$`）与 KaTeX 调用 |
| `frontend/src/components/MarkdownViewer.vue` | 渲染组件：把 Markdown 渲染成安全 HTML 并展示，向上抛出目录 |
| `frontend/src/assets/styles/highlight.css` | highlight.js 主题引入 |
| `frontend/src/assets/styles/katex.css` | KaTeX 官方样式引入 |
| `frontend/src/assets/styles/variables.css` | 新增 `--pd-bg-code`（代码块底色，明暗两套） |
| `frontend/scripts/check-markdown.ts` | 自测脚本（67 条断言） |
| `frontend/scripts/dom-setup.ts` | Node 环境 DOM 垫片（jsdom），供 DOMPurify 在自测脚本中工作 |
| `frontend/package.json` | 新增依赖 `markdown-it` / `highlight.js` / `katex` / `dompurify` / `markdown-it-task-lists`；新增 `check:markdown` 脚本 |

#### 关键决策

1. **前端自带渲染管线，不复用后端已渲染的 `content` 字段**：后端 `DocumentOut.content` 存的是后端渲染器（markdown-it-py + Pygments）产出的 HTML。若阅读页直接渲染它，则公式只有 `.math.inline` 标记而无排版、代码高亮用的是 Pygments 主题而非前端主题，且锚点 slug 规则由后端决定，与前端目录的 `id` 生成逻辑可能漂移。故前端**从 `markdown` 源码重新渲染**，保证「阅读页 / 编辑页预览」用同一套管线（前端规则 §8 的硬要求），也与后端渲染结果互为校验。
2. **XSS 防护做两道防线**：第一道是 markdown-it 的 `html: false`（原始 HTML 被转义为文本）；第二道是 DOMPurify 净化（兜住渲染器插件插入的 HTML）。两道防线**分开测试** —— 若只在渲染流程里测，第一道会把第二道的失效掩盖掉，故 `sanitizeHtml` 单独导出并直接对其做断言。
3. **DOMPurify 白名单必须保留 `input`**：任务列表的复选框是 `<input>` 元素。初版把它列入 `FORBID_TAGS`，导致 `- [x]` 的勾选状态被整个剥离 —— 这是实测发现的真实缺陷，已修正为只禁 `form` / `button` / `script` 等。
4. **KaTeX 的 MathML 结构需加入白名单**：`ADD_TAGS` 补齐 `math` / `mrow` / `mi` 等标签，否则公式在无 MathML 支持的浏览器上会退化成纯文本。
5. **公式规则要防误判货币符号**：行内公式要求内容首尾无空白（`$ 100 $` 不算公式），`$100 和 $200` 也不匹配（首尾空白判定 + 首个 `$` 后紧跟非空白）；块级公式必须找到收尾的 `$$`，否则整块按普通文本处理。
6. **锚点 slug 规则与后端对齐**：`slugify` 保留中文（`\p{Letter}`）、转小写、空格转短横线，与后端 `anchors_plugin` 默认规则一致，使「后端导出的 PDF 目录」与「前端阅读页目录」形态一致。重复标题自动去重（`标题` → `标题-2`）。
7. **目录由渲染过程顺带收集，不做二次解析**：`heading_open` 渲染规则里同时生成 `id` 与收集目录项，保证目录 `id` 与正文标题 `id` 天然一致（自测脚本对「目录项在正文中存在对应 id」逐条断言）。
8. **公式逻辑单独成文件**：`utils/markdown.ts` 加入公式规则后超过 300 行，拆出 `utils/markdown-math.ts`（前端规则 §13）。
9. **DOMPurify 在 Node 下需 DOM 垫片**：自测脚本用 jsdom 构造最小 DOM，且渲染管线必须**动态导入**（静态 `import` 会在垫片安装前被求值，导致净化器拿到 `undefined window`）。

#### 实测结果

- `npm run check:markdown`：**67 条断言全部通过**（slugify 6 + 基础结构 5 + 行内元素 4 + 代码高亮 2 + 数学公式 4 + XSS 防护 12 + 目录提取 5 + 目录与正文 id 一致 2 + 空输入 2 + 插件插槽 3 + 插件上下文 1 + 净化器直接验证 7）。
- 浏览器实测：标题 / 表格 / 代码高亮（6 个 span）/ 任务列表（勾选态保留）/ 引用 / KaTeX（2 个公式，含 1 个块级）/ 外链 `target="_blank" rel="noopener noreferrer"` 全部正确。

#### 实现与设计的偏差

1. **原方案列的 `MarkdownEditor.vue` 用了 CodeMirror 6**：F9 不涉及编辑器，编辑器属 F11，故此处未引入 CodeMirror 依赖。
2. **`utils/markdown.ts` 未放在 `plugins/` 下**：渲染管线的「插槽契约」在 `plugins/base.ts`，但管线本身是核心能力而非插件，故放在 `utils/`（规则 §8 明确要求「渲染配置集中在一个 `utils/markdown.ts`」）。
3. **后端 `render/preview` 接口暂未被前端使用**：编辑页预览（F11/F12）本可直接调后端接口，但那样预览样式就与阅读页不一致（后端渲染无 KaTeX 排版）。F11 将改用本地管线渲染。

#### 遗留待办

- F11 / F12：编辑器预览栏复用 `MarkdownViewer.vue`，保证与阅读页「样式完全一致」 → **已解决**（2026-11-29 复核：`EditorPreviewPane.vue` 复用同一渲染组件）
- F12：代码块「复制按钮」尚未实现（原型有），需在 `MarkdownViewer` 基础上加事件委托，或由渲染管线输出复制按钮 → **已在 F17 完成**（渲染管线 `utils/markdown.ts` 的 fence 规则输出按钮，`MarkdownViewer.vue` 用事件委托处理复制）
- F11：图片上传后需把 `AttachmentOut.http_path` 插入 Markdown（指向带鉴权的下载接口，§6.5.5） → **已解决**（2026-11-29 复核：`useAttachmentUpload.ts` 按类型插 `![]()` / `[]()`）
- 部署：`highlight.css` / `katex.css` 引入的是第三方官方样式，含硬编码色值（属外部资源，不违反「禁止硬编码颜色」规则）；暗色模式下 highlight.js 的 GitHub 主题需做反色适配（当前未做） → **已在 F17 完成**（`highlight.css` 对 `span.hljs-*` token 做 `invert(1) hue-rotate(180deg)` 反色，底色由 CSS 变量控制不受影响）

### F10 阅读页（2026-11-27）

**状态**：✅ 已完成（2026-11-27）　**依赖**：F8,F9

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/views/ReaderView.vue` | 阅读页：三栏布局编排、路由参数同步、目录定位 |
| `frontend/src/composables/useReader.ts` | 阅读页业务逻辑：加载 / 打开 / 新建 / 删除 / 移动 / 导出 / 私有库授权 |
| `frontend/src/components/ReaderSidebar.vue` | 左栏：新建文档按钮 + 文档树 |
| `frontend/src/components/ReaderToolbar.vue` | 工具栏：面包屑、目录开关、导出、编辑 |
| `frontend/src/components/ReaderArticle.vue` | 正文区：标题、Markdown 正文、底部元信息 |
| `frontend/src/components/TocPanel.vue` | 右侧目录面板（层级缩进 + 激活态） |
| `frontend/src/components/PasswordGate.vue` | 私有库访问密码遮罩 |
| `frontend/src/api/documents.ts` | 新增 `fetchExportFormats()`（对应 §6.5.6） |

#### 关键决策

1. **阅读页业务逻辑抽到 `composables/useReader.ts`**：初版 `ReaderView.vue` 单文件 466 行，违反前端规则 §13。拆分后视图只做编排（路由参数 → 状态 → 渲染），所有流程（授权、加载、新建、删除、移动、导出）在 composable 里，与 `useRecentDocuments`（F7）的组织方式一致。
2. **先查访问授权，再请求树**：私有库未授权时后端 `GET /spaces/{key}/tree` 会返回 403。先调 `GET /spaces/{key}/access` 判断 `granted`，未授权则**不请求树**、直接显示密码遮罩 —— 省一次必然失败的请求，也避免控制台报错噪音。
3. **拖拽仅登录用户可用**：游客拖拽会被后端拒绝（写操作需登录 + CSRF），前端直接关闭 `draggable`，不做「拖了再报错」的无效交互。
4. **导出按钮按后端开关显隐**：调 `GET /export/formats`，`enabled && formats.includes('pdf')` 时才显示（§6.5.6 明确要求）。`enable_export` 默认关闭，故默认状态下看不到导出按钮 —— 这是正确行为，不是缺陷。
5. **当前文档 id 同步到地址栏 `?doc=<id>`**：便于分享链接与刷新后停留在同一篇文档；删除文档时同步清掉该参数。
6. **目录定位用 `scrollIntoView`**：目录项 `id` 与正文标题 `id` 一致（渲染时顺带收集），点击即可滚动定位。CSS 中给标题设了 `scroll-margin-top: 72px`，避免标题被吸顶栏遮住。
7. **私有库未授权时拿不到库名是后端的刻意设计**：`GET /spaces/{key}` 对未授权者返回 403，公开列表 `GET /spaces` 也不含私有库 —— 后端不泄露私有库的存在与名称。因此遮罩标题回退为「私有文档库」。实测确认：授权后 `currentSpace` 由树的 `space` 字段补齐，库名正常显示。

#### 实测结果

- 浏览器实测（三栏布局 / 文档树 / 正文 / 目录 / 工具栏 / 遮罩）：
  - 公开库：三栏渲染正常，文档树剥离根节点后显示 2 个可见节点，选中项高亮；
  - 富文本文档：目录 8 项且层级正确（lv1/lv2/lv3），正文标题 `id` 与目录项一一对应，表格 4 列表头、代码高亮 6 个 span、任务列表勾选态保留、KaTeX 2 个公式（1 个块级）、外链属性正确；
  - 目录点击：`scrollIntoView` 定位成功（滚动容器是 `.pd-reader-body`，`scrollTop` 从 388 → 15）；
  - 地址栏同步：选中不同文档后 URL 变为 `?doc=43`，刷新后仍停留在同一篇文档；
  - 私有库：错误密码 → 提示「密码不正确」，遮罩保留；正确密码 → 遮罩消失、树与文档加载、库名「密码测试库」正常显示。
- `npm run check:markdown` 67 条、`check:tree` 13 条、`check:stores` 52 条、`check:registry` 全部通过；`type-check` / `lint` / `build` 通过；新增文件全部 < 300 行。

#### 实现与设计的偏差

1. **原型的正文宽度 900px 居中 + 右栏 220px**：实现为 `.pd-reader-article { max-width: var(--pd-content-max) }`（900px），右栏 220px，1024px 以下隐藏右栏。
2. **原型的「代码块复制按钮」未实现**：属 F11/F12 的编辑器侧能力，渲染组件暂不含。 → **已在 F17 收尾完成**（`utils/markdown.ts` 的 fence 规则产出复制按钮，`MarkdownViewer.vue` 用事件委托统一处理复制）
3. **原型的「底部显示最后编辑人」未实现**：后端 `DocumentOut` **没有「最后编辑人」字段**（只有 `member_id`），无法显示人名。底部改为显示「最后编辑时间 · 版本 N · 查看历史版本」。补齐「最后编辑人」需后端在 `DocumentOut` 增加 `modify_name` 字段。 → **已解决**（后端补 `modify_name`，前端 `ReaderArticle.vue` 页脚已展示）
4. **「查看历史版本」暂为占位**：历史抽屉属 F13，当前点击提示「历史版本将在 F13 提供」。 → **已在 F13 完成**（点击打开历史抽屉）
5. **移动端侧栏抽屉化未做**：属 F16 移动端适配的范畴，当前 1024px 以下仅隐藏右栏，左侧树在 768px 以下仍占位。

#### 遗留待办

- F13：接入历史抽屉，替换「查看历史版本」的占位提示 → **已在 F13 完成**
- F14：后台页可展示附件数与存储占用 → **已在 F14 收尾完成**（统计卡片已含附件数与存储占用）
- ~~后端：`DocumentOut` 建议补 `modify_name`（最后编辑人），以匹配原型的页脚信息~~ → **已解决**（后端 `DocumentOut` 新增 `modify_name` 字段，来源为 `Document.modifier` 关系的 `Member.nickname` / `account`；前端 `ReaderArticle.vue` 页脚已展示）
- F16：移动端把左侧文档树改为抽屉式（左滑出），当前仅做了隐藏 → **已在 F16 完成**（`ReaderView` 用 `MobileSidebarDrawer` 承载树）
- 部署：`enable_export=false` 时前端不显示导出按钮；开启后需确认中文字体路径（§6.5.11）

### F9 / F10 复核（2026-11-27）

**状态**：✅ 已完成（2026-11-27）　**依赖**：F2

#### 复核背景

F9 / F10 首轮实现完成后，调试页 `views/ComponentsDebugView.vue` 在一次收尾编辑中被写坏
（script 块被截断、演示数据丢失）。本轮先修复该文件，再对 F9 / F10 做完整的回归验证。

#### 修复内容

- `views/ComponentsDebugView.vue`：重建 `<script setup>` 块，把演示数据（差异行 / 树结构 /
  Markdown 样例）改为从 `views/components-debug-data.ts` 导入，消除原先硬编码在组件里的重复定义。
- `views/components-debug-data.ts`：抽出 `DiffMode` 类型与 `MIXED_LINES` / `EMPTY_LINES` /
  `INSERT_ONLY_LINES` / `TREE_NODES` / `MARKDOWN_SAMPLE`，供调试页直接消费。

#### 回归验证结果

| 项 | 结果 |
|---|---|
| `npm run type-check` / `lint` / `build` | 全部通过 |
| `npm run check:markdown` | 67 条通过 |
| `npm run check:tree` | 13 条通过 |
| `npm run check:stores` | 52 条通过 |
| `npm run check:registry` | 全部通过 |
| 单文件行数 | 新增/改动文件均 < 300 行（§13） |

浏览器实测（后端 `uvicorn` + 前端 `vite dev` 同跑）：

- 组件自测页 `/__components`：MarkdownViewer 渲染出 6 项目录（lv1–lv3 层级正确）、
  任务列表复选框勾选态保留、行内公式已排版（KaTeX）、外链 `rel="noopener noreferrer"`；
- 公开库阅读页 `/s/:key`：三栏渲染正常，文档树剥离根节点后显示 2 个节点；
  正文目录 3 项且与正文 `id` 一一对应（`标题一` / `二级标题` / `三级标题`）；
  表格 1 个、代码高亮 4 个 span、任务列表 2 个复选框、KaTeX 2 个公式、外链属性正确；
- URL 同步：选中文档后地址栏变为 `?doc=28`，刷新后仍停留在同一篇文档；
- 私有库阅读页：遮罩正常显示；错误密码 → 「密码不正确」且遮罩保留；
  正确密码 → 遮罩消失、树与文档加载、地址栏自动带上 `?doc=32`；
- 乐观锁：直接以过期 `version` 调 `PUT` 返回 409（「文档已被其他会话修改」），
  与 `ApiError.isConflict` 的约定一致，为 F12 的冲突提示提供依据。

#### 遗留观察

1. **目录点击在短文档下无位移属正常**：`.pd-reader-body` 是滚动容器，当正文高度不超过容器
   高度时 `scrollIntoView` 不会产生 `scrollTop` 变化。文档足够长时定位有效（F9 完成记录中
   已实测 `scrollTop` 从 388 → 15）。
2. **测试用的富文本 Markdown 已回滚**：验证过程中写入 `search-smoke-1b5fd34a` 的
   「空白文档」（id=28）内容已清空还原，私有库对应文档（id=32）同样清空，未留残留数据。

---

### F11 编辑器组件（2026-11-27）

**状态**：✅ 已完成（2026-11-27）　**依赖**：F9

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/utils/editor-actions.ts` | 编辑器动作纯函数：行内包裹 / 行首前缀 / 插入类动作 + 内置动作表 |
| `frontend/src/composables/useCodeMirror.ts` | CodeMirror 6 实例生命周期：创建 / 销毁 / 选区读写 / 只读与占位符切换 |
| `frontend/src/components/EditorToolbar.vue` | 工具栏：内置按钮 + 插槽扩展按钮（遍历 `allToolbars()`） |
| `frontend/src/components/MarkdownEditor.vue` | 编辑器组件：CodeMirror 挂载 + 工具栏接线 + 图片附件上传插入 |
| `frontend/src/api/attachments.ts` | 新增 `uploadAttachmentWithProgress()`（带上传进度） |
| `frontend/src/plugins/registry.ts` | 新增 `registryVersion` 响应式版本号 |
| `frontend/src/components/MarkdownViewer.vue` | 渲染结果显式依赖 `registryVersion` |
| `frontend/scripts/check-editor.ts` | 编辑器动作自测脚本（25 条断言） |

#### 关键决策

1. **引入 CodeMirror 6 作为编辑器内核**：依赖 `codemirror` / `@codemirror/lang-markdown` / `@codemirror/language-data` / `@codemirror/view` / `@codemirror/state` / `@codemirror/commands` / `@codemirror/autocomplete`。原设计即写明 CodeMirror，本轮落地。
2. **动作逻辑抽成纯函数，不与 CodeMirror 耦合**：粗体、标题、表格等语义本质是「选区 → 替换文本」的字符串变换，抽到 `utils/editor-actions.ts` 后可在无 DOM 环境直接断言（`check:editor` 25 条），也让内置按钮与插槽扩展共用同一套「替换选区」语义。
3. **CodeMirror 生命周期独立成 composable**：`MarkdownEditor.vue` 需同时承担工具栏交互、文件上传、插槽消费三件事，若内联 CodeMirror 初始化细节会超 300 行（前端规则 §13）。`useCodeMirror.ts` 只管实例与选区，不含业务语义。
4. **用 `Compartment` 隔离可重配置扩展**：只读态、占位提示各自独立成槽位，props 变化时只重配置对应槽位，不重建 `EditorView` —— 重建会丢失光标位置与撤销栈。
5. **插槽扩展与内置动作产出统一为「替换选区」**：插槽的 `execute(context)` 返回字符串，内置动作返回 `TextEdit`（文本 + 光标落点），两者在编辑器组件内统一转成 `replaceSelection`。扩展作者无需关心编辑器实现。
6. **上传成功后把 `http_path` 直接写进 Markdown 源码**（§6.5.5）：图片写 `![名](http_path)`，其他文件写 `[名](http_path)`。`http_path` 是后端返回的带鉴权下载路径，源头正确，前端不做重写。
7. **上传走 `http` 实例而非裸 XHR**：复用请求拦截器（自动带 CSRF Token）与 `withCredentials`（会话 Cookie），否则私有库上传会 403；`onUploadProgress` 在浏览器底层同样是 XHR 的 upload 事件，进度反馈不需额外依赖。
8. **文件选择框常驻 DOM**：用组件内的隐藏 `<input type="file">` 而非临时创建的元素，保证自动化测试与无障碍场景都能稳定拿到它。

#### 实测结果

- `npm run check:editor`：**25 条断言全部通过**（行内包裹 4 + 行首前缀 4 + 插入类动作 8 + 内置动作表 5）。
- 浏览器实测（`/__components` 组件自测页）：
  - 工具栏 13 个内置按钮全部渲染，图标正常；
  - 选中文本后点「粗体」→ 文本被 `**` 包裹；再点一次 → 解包（不叠加符号）；
  - 无选区时点「粗体」→ 插入 `****`，光标落在中间；
  - 13 个按钮逐个点击均无异常（批量点击后内容正确累积）；
  - 插槽扩展：运行期 `registerToolbar()` 注册后按钮**实时出现**（`registryVersion` 生效），点击后正确插入 Mermaid 代码块。
- `npm run type-check` / `lint` / `build` 全部通过；新增/改动文件均 < 300 行。

#### 实现与设计的偏差

1. **原设计只写了「CodeMirror + 工具栏」，未定义动作层**：本轮新增 `utils/editor-actions.ts` 作为动作的唯一来源。理由是「工具栏按钮的语义」是产品逻辑而非编辑器细节，混进组件会让组件承担两件事。
2. **工具栏在 `components/` 下而非 `components/editor/` 子目录**：项目当前的组件目录是平铺结构（F5/F8/F9 各一个文件），新增子目录会与既有约定不一致。`EditorToolbar.vue` 与 `MarkdownEditor.vue` 同级即可。
3. **未引入 CodeMirror 的搜索面板与多光标编辑**：`@codemirror/search` 未加入依赖。当前场景（单人编辑文档）不需要，若后续需要文档内搜索再按需引入。

#### 遗留待办

- F12：编辑页接线（已完成，见 F12 记录） → **已解决**（见 F12 记录）
- F13：历史抽屉接入后，编辑页顶部「历史版本」按钮可从占位提示改为打开抽屉 → **已在 F13 完成**
- 代码块「复制按钮」仍未实现（原型有），需在 `MarkdownViewer` 基础上加事件委托，或由渲染管线输出复制按钮 → **已解决**（F17：`utils/markdown.ts` 的 fence 规则输出按钮，`MarkdownViewer.vue` 事件委托处理）
- `EditorToolbar.vue` 的 `selection` prop 当前仅用于内置动作计算，插槽扩展通过 `EditorContext.selection` 自行取用，两处取值的时序需保证一致（当前由 `updateListener` 的 `selectionSet` 驱动，无问题） → **保留**（2026-11-29 复核：见 §5.4 的 D-5）

### F12 编辑页（2026-11-27）

**状态**：✅ 已完成（2026-11-27）　**依赖**：F8,F11

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/composables/useEditor.ts` | 编辑页业务逻辑：加载 / 改名 / 保存 / 冲突处理 / 发布 / 离开确认 |
| `frontend/src/views/EditorView.vue` | 编辑页：三栏布局编排、状态栏、路由与文档联动 |
| `frontend/src/stores/document.ts` | `loadDocument` 重置 `lastSavedAt`（切换文档不沿用上一个文档的保存时间） |

#### 关键决策

1. **编辑页复用 `document` store 的自动保存机制**：store 内部已有「500ms 防抖 + 30s 静默」定时器（前端规则 §9），本模块只把草稿变更喂给 `documentStore.updateDraft()`，不重复实现定时逻辑 —— 两处定时器会互相打架。
2. **预览栏复用 `MarkdownViewer.vue`**（前端规则 §8）：保证编辑页预览与阅读页「样式完全一致」。实测两端 h1 字号 26px、正文 15px / line-height 1.75 完全相同。
3. **409 冲突弹「保存冲突」确认框，提供两个明确出口**：
   - 「加载最新版本」→ 丢弃本地草稿并重新拉取文档；
   - 「保留我的修改」→ **保留草稿与脏标记，同时刷新版本号**。

   第二点是对原设计的修正：初版实现只在取消分支保留草稿、不动 version，用户再次保存仍会带过期 version 而永远 409 —— 相当于没有任何办法把自己的内容写进去。修正后刷新版本号，用户再点保存即为「覆盖」，符合「我确认要保留我的内容」这一明确意图。
4. **冲突时绝不动草稿**（§6.5.3）：一次冲突丢稿是不可接受的。`documentStore.save()` 的 `finally` 只清 `saving` 标志，`draft` 与 `dirty` 均保留。
5. **文档名作为本地副本，与内容一起提交**：`nameChanged` 标记决定是否携带 `document_name` 字段，避免每次保存都改写名称导致历史版本里多出无意义的快照。
6. **离开页面双重拦截**：`beforeunload` 拦截刷新/关闭标签页；路由 `watch(documentId)` 在切换文档时重新加载。
7. **树点击切换文档走路由**（`/s/:key/edit/:id`），不引入编辑页内的局部状态 —— 切换文档即切换 URL，刷新后可回到同一篇文档。

#### 实测结果

浏览器实测（后端 `uvicorn` + 前端 `vite dev` 同跑，登录 admin）：

- **三栏布局**：左树 / 中编辑器 / 右预览，顶部操作栏（返回、预览开关、树开关、发布、保存），底部状态栏（保存状态、版本号、编码、字数）；
- **自动保存**：编辑器内插入表格 → 状态栏由「已保存」变为「已保存 16:31:50 / 版本 2」，说明 500ms 防抖保存已生效（版本 1 → 2）；
- **工具栏**：13 个内置按钮逐个点击均正确作用于选区；选中文本加粗 / 解包、无选区插入空标记均符合预期；
- **409 冲突（保留分支）**：外部会话直接改文档使 version 错位 → 点保存弹出「内容已被其他会话修改」→ 选「保留我的修改」→ 提示「已保留本地修改，再次点击「保存」将覆盖对方的版本」，状态栏版本号从 4 刷新为 5，草稿完整保留（18 字）→ 再次点保存 → 「已保存」，版本 7，冲突闭环打通；
- **409 冲突（加载分支）**：再次制造错位 → 选「加载最新版本」→ 草稿替换为服务端内容、版本号 8、预览同步更新；
- **图片上传**：模拟选择 PNG 文件 → 「上传完成」→ Markdown 源码插入 `![shot.png](/api/attachments/8/download)` → 自动保存（版本 9）→ 预览中 `<img>` 渲染且 `fetch` 该路径返回 200；
- **树联动**：点击树中「空白文档」→ URL 变为 `/edit/39`、文档名与内容同步重载；
- **状态栏时间**：切换文档后曾沿用上一个文档的保存时间，已在 `document` store 的 `loadDocument` 中重置 `lastSavedAt` 修复；
- `npm run check:editor` 25 条、`check:registry` 9 条、`check:markdown` 67 条、`check:tree` 13 条、`check:stores` 52 条全部通过；`type-check` / `lint` / `build` 通过；新增文件均 < 300 行。

#### 实现与设计的偏差

1. **原型的「历史版本」按钮在编辑页顶栏未实现**：属 F13 范畴，当前编辑页未提供该按钮（阅读页的「查看历史版本」仍是占位提示）。
2. **原型的编辑区是纯 textarea，实现为 CodeMirror**：功能更强（语法高亮、撤销栈、括号闭合、代码补全），但视觉上与原型的等宽 textarea 略有差异，属可接受的产品升级。
3. **预览栏默认展示，可通过顶栏按钮关闭**：原型的预览栏是固定的。做成可切换是因为小屏（≤1024px）下预览栏已按响应式隐藏，显式开关让用户能主动收起。
4. **未实现「上传进度百分比」的细粒度展示**：进度已在编辑器底部显示百分比（`onUploadProgress`），但未做进度条。
5. ~~**未接入 `GET /api/spaces/{key}/attachments` 的附件列表**：F11 只做「上传后插入 Markdown」，附件的浏览与删除属独立能力，暂未纳入本轮。~~ → **已在 §5.4 A-10 完成**（新增 `EditorAttachmentDrawer.vue`，按 `document_id` 拉取附件列表并支持删除）

#### 遗留待办

- F13：历史抽屉接入后，编辑页可加「历史版本」入口，并在冲突时提供「与该版本对比」 → **已在 F13 完成**（编辑页顶栏加时钟图标入口，恢复后编辑器与版本号同步刷新）
- ~~后端：`DocumentOut` 建议补 `modify_name`（最后编辑人），以匹配原型的页脚信息~~ → **已解决**（后端 `DocumentOut` 新增 `modify_name`，来源为 `Document.modifier` 关系的昵称 / 账号；前端 `ReaderArticle.vue` 页脚已展示「最后编辑人」）
- F16：移动端把左侧文档树改为抽屉式（左滑出） → **已在 F16 完成**（`EditorView` 用 `MobileSidebarDrawer` 承载树）
- 部署：`enable_export=false` 时前端不显示导出按钮；开启后需确认中文字体路径（§6.5.11）

---

### F13 历史抽屉（2026-11-28）

**状态**：✅ 已完成（2026-11-28）　**依赖**：F5,F4

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/composables/useHistory.ts` | 历史版本业务逻辑：列表 / 详情 / 对比 / 恢复 / 删除 5 个动作 + `actionLabel` 文案映射 |
| `frontend/src/components/HistoryDrawer.vue` | 右侧抽屉：编排列表 / 面板与恢复、删除的确认弹窗 |
| `frontend/src/components/HistoryVersionList.vue` | 版本列表（列表项布局 + 「对比 / 恢复 / 删除」操作按钮） |
| `frontend/src/components/HistoryDetailPanel.vue` | 详情 / 差异面板（两种形态互斥切换） |
| `frontend/src/views/ReaderView.vue` | 接线：「查看历史版本」占位提示 → 打开抽屉；恢复后重新拉取文档 |
| `frontend/src/views/EditorView.vue` | 接线：顶栏新增「历史版本」按钮（时钟图标）；恢复后静默刷新编辑器 |
| `frontend/src/composables/useEditor.ts` | 新增 `refresh()`：静默刷新文档（不弹提示），供恢复历史版本后调用 |
| `frontend/scripts/check-history.ts` | 联调自测脚本（34 条断言） |

#### 关键决策

1. **抽屉结构为「列表 + 下方详情面板」而非全屏替换**：版本列表需要始终可见（用户常在多个版本间来回对比），详情放在下方 45% 高度区域，两者可同时看到。
2. **详情与差异是同一面板的两种形态**：面板标题在「版本内容预览 / 与当前内容的差异」间切换，用 `props.diff !== null` 作为判定条件 —— 数据驱动而非额外的布尔状态，避免两处状态不一致。
3. **详情用前端 Markdown 渲染而非后端 HTML**：快照详情接口同时返回 `markdown` 与 `content`（渲染 HTML）。用前端 `MarkdownViewer.vue` 可保证与阅读页样式完全一致，且能复用渲染器插槽（前端规则 §8）；后端 HTML 仅供 PDF 导出使用。
4. **切版本时自动退出差异视图**：初版实现中点列表项时差异面板仍占据视图，用户点了看不到变化。修复为 `onSelect` 时若处于差异态则先 `emit('close-diff')`。这是浏览器实测发现的，非代码审查可察觉。
5. **恢复后必须重新拉取文档，不能只信返回值**：恢复会递增 `version`（乐观锁依据）。阅读页调 `reader.openDocument()` 重新取；编辑页调新增的 `editor.refresh()` 静默刷新（不弹「已加载最新版本」这种与操作不符的文案），两者都同步更新正文与版本号。
6. **`refresh()` 与 `reloadLatest()` 分开**：后者会弹成功提示且语义是「放弃本地草稿」；恢复历史版本本就覆盖了用户内容，若复用它会出现误导性文案，且两者对「丢弃草稿」的提示强度不同。
7. **写操作按钮按登录态显隐**：后端恢复 / 删除需登录（`current_user_optional` + `_require_operator`）。游客态下抽屉只显示「对比」，不给会被后端拒绝的按钮 —— 前端不制造「点了才报错」的体验。
8. **恢复 / 删除均需二次确认**，且恢复的确认文案说明「当前内容会先被存为一条历史版本，恢复后仍可回退」，让用户理解恢复动作本身也可撤销（与后端 B9 的实现一致）。
9. **操作类型文案优先取后端 `action_name`**：后端已给出「创建文档 / 修改文档 / 恢复文档」，前端 `actionLabel` 只在 `action_name` 缺失时用本地映射兜底，避免前后端文案口径不一致。
10. **抽屉内自取数据、由父组件传入 props**：抽屉组件不直接调 api（前端规则 §13 的组件规范），数据经 `useHistory` composable 汇入 props，动作以 emit 抛出。这样抽屉可在阅读页与编辑页两处复用，页面只做编排。
11. **列表与面板拆成独立组件**：初版 `HistoryDrawer.vue` 单文件 417 行，超出前端规则 §13 的 300 行上限。拆出 `HistoryVersionList.vue`（列表项布局与样式）与 `HistoryDetailPanel.vue`（详情 / 差异两种形态），抽屉只留编排逻辑（选择 / 对比 / 恢复 / 删除的触发与确认弹窗），降到 255 行。拆分后三个组件的职责边界更清晰：面板的「详情 / 差异」形态判定只存在于面板内部，抽屉不需要知道差异是怎么渲染的。

#### 实测结果

- `npm run check:history`：**34 条断言全部通过**（列表结构 / 详情 / 对比方向 / 恢复后内容与版本号 / 删除后总数 / 游客只读与写操作被拒）。
- 浏览器实测（后端 `uvicorn` + 前端 `vite dev` 同跑，登录 `f13demo`）：
  - **阅读页**：点「查看历史版本」→ 抽屉打开，列表显示 3 个版本（操作类型 / 时间 / 版本号 / 操作人）；选中某条 → 下方显示该版本 Markdown 渲染正文；
  - **对比**：点「对比」→ 面板切换为 diff 视图，14 行差异（insert 绿 / delete 红），与后端 `DiffOut.added / removed` 一致；
  - **恢复**：弹确认框（文案含「当前内容会先被存为一条历史版本」）→ 确认后正文回到第二版、版本数 3 → 4、提示「已恢复到该历史版本」；
  - **删除**：弹确认框 → 确认后版本数 4 → 3、提示「历史版本已删除」；
  - **游客态**：抽屉只显示「对比」，不显示「恢复 / 删除」；游客直接调删除接口被后端拒绝（401/403）；
  - **编辑页**：顶栏时钟图标 → 抽屉打开；恢复后编辑器内容同步为第二版，状态栏版本号从 4 刷新为 5、字数 47。
- `npm run type-check` / `lint` / `build` 全部通过；新增/改动文件均 < 300 行。

#### 实现与设计的偏差

1. **抽屉宽 760px 而非全屏**：原设计未规定宽度。当前取 760px —— 差异视图需要足够的横向空间展示行号与长行，但全屏会遮挡正文失去参照。
2. **列表为「选中文本行」而非整行可点**：行内嵌了「对比 / 恢复 / 删除」三个操作按钮，整行可点会导致误触。点击区域限定在左侧文本块。
3. **未实现「恢复前预览该版本全文」**：详情面板已能预览，点击「恢复」时不再二次展示全文 —— 内容已在详情面板中可见，再弹一次是重复。
4. **分页用「加载更多」而非独立分页器**：抽屉空间有限，且历史版本通常在 20 条以内。后端接口本身支持 `page` / `page_size`，需要时可换成 `el-pagination`。
5. **未实现「任意两个历史版本互相比」**：后端 `compare` 接口固定「历史版本 vs 当前内容」，前端不额外实现（后端 B9 已明确此边界）。

#### 遗留待办

- F14：后台页可展示历史版本总量（复用 `AdminStatsOut.history_count`） → **已在 F14 完成**（统计概览的「文档」卡片副标题显示「历史 N」）
- ~~后端：`DocumentOut` 仍缺 `modify_name`（最后编辑人），阅读页页脚无法显示编辑者~~ → **已解决**（`DocumentOut` 新增 `modify_name`，取 `Document.modifier` 的昵称 / 账号）
- ~~后端：`compare` 只能对比「历史版本 vs 当前内容」，不支持两版本互比~~ → **已解决**（后端新增 `GET /api/spaces/{key}/documents/{id}/compare?base_history_id=&target_history_id=`，可对比任意两个历史版本）
- ~~后端：历史列表固定按 `history_id` 倒序，不支持按修改人 / 时间排序~~ → **已解决**（历史列表接口支持 `order_by` / `order` / `modify_at` 查询参数）
- F16：抽屉在窄屏（≤768px）需改为全屏宽度，否则 760px 会超出视口 → **已在 F16 完成**（`HistoryDrawer.vue` 窄屏下 `size="100%"`）

---

### F14 后台管理页（2026-11-28）

**状态**：✅ 已完成（2026-11-28）　**依赖**：F3,F4

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/composables/useAdmin.ts` | 后台状态：统计 / 配置 / 用户 / 文档库 / 日志 / 索引重建的取数与写操作，错误统一记入 `error` 与 `errorStatus` |
| `frontend/src/composables/useAdminActions.ts` | 写操作编排：确认框 → 调接口 → 提示 → 级联刷新；401 / 403 转「无权限」信号 |
| `frontend/src/views/AdminView.vue` | 后台主页面：Tab 编排 + 权限判定 + 各 Tab 的数据加载 |
| `frontend/src/components/AdminStatsCards.vue` | 统计概览卡片（5 项 + 文档数口径提示） |
| `frontend/src/components/AdminSpacesTab.vue` | Tab 1「文档库」：列表 / 关键字过滤 / 文档数修正 / 删除（二次确认含级联警告） |
| `frontend/src/components/AdminUsersTab.vue` | Tab 2「用户」：列表 / 过滤 / 启用禁用 / 重置密码 |
| `frontend/src/components/AdminUserDialogs.vue` | Tab 2 的两个对话框（新建用户 / 重置密码）与表单校验规则 |
| `frontend/src/components/AdminOptionsTab.vue` | Tab 3「配置」：按 `value_type` 动态渲染表单（bool / string / int / list）+ 只读项表格 |
| `frontend/src/components/AdminLogsTab.vue` | Tab 4「日志」：审计日志表格 + 操作名筛选 + 时间范围 + 分页 |
| `frontend/scripts/check-admin.ts` | 联调自测脚本（50 条断言） |
| `frontend/package.json` | 新增 `check:admin` 脚本 |

#### 接口覆盖对照（§6.5.1 后台 11 个接口）

| 接口 | 前端调用处 | 覆盖 |
|---|---|---|
| `GET /admin/stats` | `useAdmin.loadStats` → 统计概览卡片 | ✅ |
| `GET /admin/spaces` | `useAdmin.loadSpaces` → Tab 1 | ✅ |
| `DELETE /admin/spaces/{id}` | `useAdmin.removeSpace` → Tab 1 | ✅ |
| `GET /admin/users` | `useAdmin.loadUsers` → Tab 2 | ✅ |
| `POST /admin/users` | `useAdmin.createUser` → Tab 2 | ✅ |
| `PUT /admin/users/{id}/status` | `useAdmin.setUserStatus` → Tab 2 | ✅ |
| `POST /admin/users/{id}/password/reset` | `useAdmin.resetPassword` → Tab 2 | ✅ |
| `GET /admin/options` | `useAdmin.loadOptions` → Tab 3 | ✅ |
| `PUT /admin/options` | `useAdmin.saveOptions` → Tab 3 | ✅ |
| `GET /admin/logs` | `useAdmin.loadLogs` → Tab 4 | ✅ |
| `POST /admin/search-index/rebuild` | `useAdmin.rebuildIndex` → 页头按钮 | ✅ |

#### 关键决策

1. **状态层与动作层分成两个 composable**：`useAdmin.ts` 只做「取数 + 写接口 + 状态维护」，不弹确认框、不弹成功提示 —— 这些是交互决策；`useAdminActions.ts` 承载「确认 → 调用 → 提示 → 级联刷新」的完整序列。理由与 F13 的抽屉同源：把交互决策从状态层剥出后，状态层的每个函数都能被无 DOM 的自测脚本直接调用断言（`check:admin` 的 49 条断言正是这么跑的）。
2. **composable 不抛异常，而是把失败写进 `error` / `errorStatus`**：页面需要区分「401 / 403 无权限」与「一般失败」两种语义 —— 前者要展示「没有后台管理权限」横幅并隐藏全部 Tab，后者要弹错误提示。若 composable 直接抛异常，页面每次调用都要写一遍 `try / catch`，且容易漏掉某条路径。`errorStatus` 是后端 HTTP 状态码，页面据此判定。
3. **权限判定只看 401 / 403 两个状态码**：后端对未登录返回 401（`未登录或登录已过期`）、对非白名单账号返回 403（`没有后台管理权限`）。前端不区分「未登录」与「无权限」两种文案 —— 两者最终都引导用户去登录或联系维护者。
4. **配置表单按后端 `value_type` 动态渲染**：后端为每个配置项给出 `value_type`（`string` / `int` / `bool` / `list`）与 `editable`，前端据此选择输入控件（开关 / 输入框 / 数字框 / 逗号分隔文本框），不硬编码配置键名。`editable` 为 false 的项渲染为只读表格，不给保存入口。
5. **只提交「可编辑且被改动」的项**：后端按白名单校验，提交未改动的项没有意义，还可能把只读项写脏。表单维护本地草稿副本，保存时逐项比对服务端值，只提交有差异的键；无改动时保存按钮置灰。这样一次「改站点名」的操作在后端日志里只留下 `keys=site_name`，而不是把 9 个配置项全部重写一遍。
6. **「附件大小上限」按字节存储、按 MB 展示**：后端 `max_upload_size` 是字节（`104857600`），直接展示给用户不直观，界面换算为 MB 并保留原始字节数在提示里，避免用户填错单位。该提示与该项自身的说明文案**同时展示**（两个独立的 `v-if`），初版误用 `v-else-if` 导致 MB 提示永远不显示 —— 浏览器实测发现。
7. **文档数按「库数」修正**：后端 `document_count` 含各库的根节点，实际文档要减去库数。页面在统计卡片下方给出显式提示（`文档数含各库根节点，实际文档为 N 篇`），与 F4 记录的 §6.5.4 陷阱同源。
8. **Tab 懒加载**：四个 Tab 的数据在首次切入时才请求（`loaded` 记录已加载的 Tab），避免打开后台页就发 4 个请求。
9. **禁用自己的按钮**：后端禁止禁用自己（否则操作者立刻失去后台入口），前端把该行的「禁用」按钮置灰，不制造点了才报错的体验。
10. **索引重建需二次确认并说明代价**：索引是派生数据，重建会全量扫描正文，数据量大时耗时较久。确认框文案明确说明这一点，避免误触。
11. **保存配置后刷新公开配置**：配置里的 `site_name` / `site_description` 会影响顶栏与首页公告，保存成功后需调 `appStore.loadOptions()` 同步，否则用户看到的是旧值。
12. **对话框状态留在对话框组件内部**：新建用户 / 重置密码两个对话框的「是否打开」「待重置的用户」由 `AdminUserDialogs.vue` 自己持有，父组件通过 `defineExpose` 暴露的 `openCreate` / `openReset` 触发 —— 不把「待重置的用户」当作 prop 传入，避免前端规则明令禁止的「修改 props 对象的属性」。
13. **单文件拆分到 300 行以内**：初版 `AdminUsersTab.vue` 444 行、`AdminView.vue` 398 行，均超前端规则 §13 的 300 行上限。拆出 `AdminUserDialogs.vue`（两个对话框 + 校验规则，262 行）、`AdminStatsCards.vue`（统计卡片，116 行）、`useAdminActions.ts`（写操作编排，157 行），主页面降到 237 行、用户 Tab 降到 244 行。F13 的 `HistoryDrawer.vue` 同步拆出 `HistoryVersionList.vue`（167 行）与 `HistoryDetailPanel.vue`（100 行），抽屉降到 255 行。

#### 实测结果

- `npm run check:admin`：**50 条断言全部通过**（统计字段齐全 / 配置按类型保存并还原 / 单键保存不影响其它配置项 / 非法配置值与未知键被后端拒绝 / 用户新建·禁用·启用·重置密码 / 关键字过滤 / 文档库过滤 / 日志按操作名筛选 / 索引重建后条目数不为 0 / 游客 401 与非管理员 403 均被拒）。
- 浏览器实测（后端 `uvicorn` + 前端 `vite dev` 同跑）：
  - **管理员登录**（`f13demo`）→ 登录后自动跳回 `/manage`（`redirect` 参数生效），统计卡片显示「用户 16 / 文档库 1 / 文档 3 / 附件 2 / 操作日志 533 / 索引 3」，下方提示「文档数含各库根节点，实际文档为 2 篇」；
  - **Tab 1 文档库**：表格显示 F13 演示库（标识 `f13-demo` / 分组「演示」/ 文档数 2 / 状态 公开），操作列有「删除」；
  - **Tab 2 用户**：16 行用户，管理员账号带「管理员」标签，状态列区分「启用 / 禁用」，操作列有「禁用 / 重置密码」；
  - **新建用户**：弹窗填账号 `uitest01` 与密码 → 「用户「uitest01」已创建」→ 列表末尾出现该行；
  - **重置密码**：弹窗含「将重置用户「uitest01」的密码」警示 → 填两遍新密码 → 「密码已重置」；
  - **Tab 3 配置**：9 个配置项按类型渲染（站点名称 / 首页公告为文本框，允许注册为开关，附件大小上限为数字框，管理员账号为逗号分隔文本框）；附件大小上限同时显示「单位为字节」说明与「约 100 MB」换算提示；改站点名称保存 → 「配置已保存」，后端日志显示 `系统配置已更新 (keys=site_name)`（只提交了改动的那一个键），改回后确认数据库值已还原；
  - **Tab 4 日志**：日志表格含时间 / 用户 / 操作 / 详情 / IP，操作列显示后端的中文操作名（登录 / 管理用户 / 更新·修改配置 / 重建索引 / 登出），详情列显示接口路径；
  - **重建全文索引**：点按钮 → 确认框「索引是派生数据，重建会重新扫描全部文档正文…」→ 确认 → 「全文索引已重建」，统计卡片「索引」计数刷新；
  - **非管理员访问**：用普通账号 `f14user` 登录 → `/manage` 只显示「没有后台管理权限」警示横幅，全部 Tab 与统计卡片均不渲染；
  - **后端口径核对**：游客直调 `GET /api/admin/stats` 返回 401（`未登录或登录已过期`），已登录非管理员返回 403（`没有后台管理权限`），与前端判定口径一致。
- 全部自测脚本通过：`check:registry` / `check:api`（68 条）/ `check:stores`（52 条）/ `check:tree`（13 条）/ `check:editor`（25 条）/ `check:markdown`（67 条）/ `check:history`（34 条）/ `check:admin`（50 条）。
- `npm run type-check` / `lint` / `build` 全部通过；F13 / F14 新增与改动的 Vue 文件均 < 300 行。

#### 实现与设计的偏差

1. **后端无「删除用户」接口**：后端 B13 的用户管理只提供新建 / 启用禁用 / 重置密码，没有删除（账号注销涉及数据归属，比停用复杂得多）。前端据此不提供「删除用户」入口，改用「禁用」停用账号。自测脚本的清理动作也改为「禁用」而非删除。
2. **配置项以「可编辑项表单 + 只读项表格」两段呈现**：后端返回的配置里既有可改项（站点名、公告、开关）也有只读项（如 `default_cover` 之外的系统项）。若全部渲染成表单，只读项会给用户「能改」的错觉。分段呈现更诚实。
3. **统计概览放在页头而非独立 Tab**：原设计把「统计」作为一个 Tab，本实现放在页头卡片区 —— 统计是全局概览，放在 Tab 里会被折叠掉，且与「重建索引」按钮同处页头更符合操作直觉。
4. **日志 Tab 不用 `el-date-picker` 的默认快捷筛选**：只提供起止时间范围与操作名关键字，后端接口只支持这两个维度，前端不虚构后端不支持的筛选项（如按用户筛选的输入框在接口不支持时只会静默失效）。
5. **未展示后端插件清单（`GET /api/plugins`）**：F1 遗留待办提到「后台页可展示插件清单」。本轮未做 —— 插件清单属于「系统信息」，与后台的四组管理职责不同，且当前插件只有 3 个内置实现，展示价值有限。待 F15 设置页或后续「系统信息」区再补。 → **已解决**（后台页新增独立「插件」Tab，展示 renderer / storage / exporter 三类插槽的注册快照）
6. **「保存配置」按钮在无改动时禁用**：初版无条件可点，保存会把全部 9 个可编辑项重写一遍（后端日志留下 `keys=` 一长串），既无意义又会增加写冲突面。改为逐项比对服务端值、无差异时禁用按钮。代价是用户改了值又改回原样时按钮也是禁用的 —— 这与「无改动」的语义一致，是可接受的。

#### 本轮修复的真实缺陷（浏览器 / 自测发现，非代码审查可察觉）

1. **`AdminLogsTab.vue` 的 `</style>` 被误写成 `</script>`**：整个 `<style>` 块被解析成脚本内容，导致 Vite 编译报「Element is missing end tag」，**后台页完全白屏**。`vue-tsc` 与 `eslint` 都不报错（前者只做类型检查，后者不解析模板）—— 只有实际跑起来才暴露。故 F14 的验证必须包含浏览器实测，不能只靠类型检查。
2. **`AdminOptionsTab.vue` 的 MB 换算提示永远不显示**：说明文案与 MB 换算用了 `v-if` / `v-else-if` 串联，而 `max_upload_size` 恰好**有**自己的说明文案（「单位为字节；修改后立即生效」），于是永远走不到 MB 分支。改为两个独立的 `v-if` 同时展示。
3. **`HistoryDetailPanel.vue` 漏写 `<script setup lang="ts">` 开头标签**：从 `HistoryDrawer.vue` 拆分时只复制了脚本体的注释开头，导致整个文件被当成模板解析，读历史版本的页面同样白屏。**拆分后必须逐个文件检查 SFC 块结构**（脚本 → 模板 → 样式），不能只依赖 `vue-tsc`。

#### 遗留待办

- F14：设置页（个人资料 / 修改密码 / 头像）尚未开发 → **已在 F15 完成**（资料只读展示 + 修改密码；头像上传后端无接口，未提供入口）
- F16：移动端适配尚未开发；后台页的统计卡片与四 Tab 表格在窄屏下需改为单列 → **已在 F16 完成**（统计卡片单列 + 表格包 `.pd-table-scroll` 横向滚动）
- ~~后端：`GET /admin/logs` 不支持按 `user_id` 筛选，前端日志 Tab 因此只有操作名与时间范围两个筛选维度~~ → **已解决**（后端 `GET /admin/logs` 新增 `user_id` 查询参数，前端 `AdminLogsTab.vue` 加了用户下拉筛选）
- ~~后端：无可删除用户的接口，账号只能停用不能注销~~ → **已解决**（后端新增 `DELETE /api/admin/users/{member_id}`，删除时把空间 / 文档 / 历史归属改挂到操作管理员，避免孤儿数据；前端 `AdminUsersTab.vue` 加了「删除」入口）
- ~~后端：`AdminStatsOut` 无「本月新增」类指标，统计卡片只有 5 项累计值~~ → **已解决**（`AdminStatsOut` 补 `new_user_count` / `new_space_count` / `new_document_count`，前端 `AdminStatsCards.vue` 展示「本月 +N」）
- ~~部署：`md_options.admin_accounts` 是后台准入的唯一依据，新增管理员必须改数据库（`python scripts/add_test_admin.py <账号>`），无界面入口~~ → **已解决**（后端新增 `PUT /api/admin/users/{member_id}/admin` 授予 / 撤销管理员资格，前端 `AdminUsersTab.vue` 加了「设为管理员 / 取消管理员」入口）
- ~~前端规则 §13 的行数上限（**已回归**）：**F13–F16 新增与改动的文件已全部达标**，早前模块的遗留超限文件已在 F16 收尾时一并拆分：`LoginView.vue` 443→258 行（拆出 `LoginForm.vue` / `RegisterForm.vue` + `utils/login-rules.ts`）、`EditorView.vue` 418→270 行（拆出 `EditorPageBar.vue` / `EditorPreviewPane.vue` + `views/editor-view.css`）、`ReaderView.vue` 325→268 行（拆出 `views/reader-view.css`）、`MarkdownEditor.vue` 309→205 行（拆出 `composables/useAttachmentUpload.ts`）。**当前 `src/` 下所有 `.vue` 文件均 < 300 行。**~~ → **已解决**（2026-11-29 复核 + §5.4 A-7 完成：`MarkdownViewer.vue` 472→130 行、`HomeView.vue` 312→240 行、`EditorView.vue` 362→290 行，**当前 `src/` 下所有 `.vue` 文件均 < 300 行**）

---

### F15 设置页（2026-11-28）

**状态**：✅ 已完成（2026-11-28）　**依赖**：F3,F4

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/composables/useProfile.ts` | 设置页业务逻辑：拉取资料 / 修改密码 + 密码强度规则（`passwordProblems`） |
| `frontend/src/views/ProfileView.vue` | 页面编排：资料卡 + 密码卡 |
| `frontend/src/components/ProfileInfoCard.vue` | 个人资料卡（只读展示：头像 / 账号 / 昵称 / 邮箱 / 手机 / 状态 / 注册时间 / 最近登录） |
| `frontend/src/components/ProfilePasswordCard.vue` | 修改密码表单（当前密码 / 新密码 / 确认密码 + 强度指示 + 客户端校验） |
| `frontend/scripts/check-profile.ts` | 联调自测脚本（31 条断言） |
| `frontend/package.json` | 新增 `check:profile` 脚本 |

#### 接口覆盖对照（§6.5 后端 B4 认证接口）

| 接口 | 前端调用处 | 覆盖 |
|---|---|---|
| `GET /auth/me` | `useProfile.loadProfile` → 资料卡 | ✅ |
| `PUT /auth/password` | `useProfile.changePassword` → 密码卡 | ✅ |
| `PUT /auth/profile`（更新资料） | — | ❌ **后端无此接口** |
| `POST /attachments`（头像上传） | — | ❌ **后端无头像专用接口，且附件为文档级** |

#### 关键决策

1. **资料卡做成只读，不虚构「保存资料」入口**：后端 `/auth` 下只有 `login` / `logout` / `me` / `register` / `password` / `csrf` 六个端点，**没有**「更新个人资料」的接口。若前端渲染一个资料编辑表单，提交必然 404 / 405 —— 这类「点了才报错」的入口比不做更糟。故资料只读展示，并在卡片底部明确说明「资料由管理员在后台维护，可修改密码」。
2. **头像显示图片或首字母缩写，不提供上传入口**：后端无头像上传接口（`/attachments` 绑定的是文档库 + 文档，不是用户）。`MemberOut` 里若无头像 URL，则用账号首字母生成首字母头像，保证卡片不留空洞。
3. **密码强度规则与后端 `core/identity.py` 对齐**：长度 8~64 位、至少含一个字母与一个数字。规则抽成纯函数 `passwordProblems()`，可在无 DOM 环境直接断言（`check:profile` 依赖这一点）。
4. **前端预校验不替代后端**：前端校验只为提前反馈，**后端仍是唯一判定方**。前端额外拦下「新旧密码相同」这一条 —— 后端也会拒，但拦在前面能省一次请求。
5. **页面级错误与密码错误分两个状态**：资料加载失败是页面级（展示为警示条），密码修改失败是表单级（展示在表单下方）。共用一个 `error` 会让「资料没加载出来」覆盖掉「密码错误」这种更具体的提示。
6. **`errorStatus` 单独保留 HTTP 状态码**：`useProfile` 捕获 `(err as { status?: number })?.status`，用于区分 401（未登录 → 由 http 拦截器统一跳登录页）与其它失败。初版只存了文案，导致自测脚本无法断言 401 分支 —— 这是 `check:profile` 首次失败的原因。
7. **拆分到 300 行以内**：`ProfileView.vue` 只做编排，资料卡与密码卡各自独立。

#### 实测结果

- `npm run check:profile`：**31 条断言全部通过**（资料字段解析 / 密码强度四条规则 / 客户端校验拦下弱密码与不一致密码 / 后端错误文案透传 / 修改密码后用新密码可登录 / 游客 401 分支）。
- 浏览器实测：设置页展示资料卡（账号 / 昵称 / 邮箱 / 状态标签 / 注册时间 / 最近登录）与密码卡；弱密码提交被前端拦下并给出具体原因；新密码与确认密码不一致被拦下；修改成功后提示「密码已修改」并清空表单；用新密码可重新登录、用旧密码被拒。
- 全部自测脚本通过；`type-check` / `lint` / `build` 通过；新增文件均 < 300 行。

#### 实现与设计的偏差

1. **未实现「编辑个人资料」与「上传头像」**：后端无对应接口，属后端能力缺口而非前端取舍。补齐需后端新增 `PUT /auth/profile` 与 `POST /auth/avatar`。
2. **未展示后端插件清单（`GET /api/plugins`）**：F14 遗留待办提到可放在「系统信息」区。设置页是面向普通用户的，与插件清单的受众不符，本轮仍放在 F14 遗留。 → **已解决**（最终放在 F14 的后台「插件」Tab —— 后台才是管理员受众）
3. **资料卡的「昵称 / 邮箱 / 手机」为只读文本**：真实产品里这些通常是用户可改的，此处受限于后端接口能力。

#### 遗留待办

- 后端：新增 `PUT /auth/profile`（改昵称 / 邮箱 / 手机）与 `POST /auth/avatar`（头像上传），补齐后前端资料卡可改为可编辑 → **已解决**（后端已新增 `PUT /api/auth/profile`、`POST /api/auth/avatar`、`GET /api/auth/avatar/{member_id}`、`DELETE /api/auth/avatar`；前端 `ProfileEditCard.vue` 已落地可编辑资料卡 + 头像上传）
- F16：`ProfileInfoCard` 在窄屏下的字段排列已按单列处理，无需额外改造 → **已解决**（2026-11-29 复核：`ProfileInfoCard.vue` 的 `@media (max-width: 768px)` 已改单列）

---

### F16 移动端适配（2026-11-28）

**状态**：✅ 已完成（2026-11-28）　**依赖**：F6-F15

#### 设计要点

| 文件 | 职责 |
|---|---|
| `frontend/src/composables/useResponsive.ts` | 断点判定：`isMobile` / `isTablet` / `isDesktop`，基于 `matchMedia` |
| `frontend/src/components/MobileSidebarDrawer.vue` | 通用左侧滑出抽屉容器（阅读页与编辑页复用） |
| `frontend/src/components/SiteHeader.vue` | 窄屏下搜索框折叠为图标按钮，点开展开整行输入框 |
| `frontend/src/views/ReaderView.vue` | 窄屏下左侧树改为抽屉；右栏 TOC 在 ≤1024px 隐藏 |
| `frontend/src/views/EditorView.vue` | 窄屏下左侧树改为抽屉；编辑器与预览改为「分时显示」 |
| `frontend/src/components/EditorPageBar.vue` | 编辑页顶栏（窄屏下预览按钮语义由「显隐」切换为「切换视图」） |
| `frontend/src/components/EditorPreviewPane.vue` | 编辑页预览面板（可由 `hidden` prop 控制隐藏） |
| `frontend/src/components/HistoryDrawer.vue` | 窄屏下抽屉宽度改为 100% |
| `frontend/src/components/Admin*Tab.vue` | 后台四个 Tab 的表格包 `.pd-table-scroll`，窄屏横向滚动 |
| `frontend/src/assets/styles/main.css` / `variables.css` | 断点变量、容器内边距缩放、`.pd-grid` 单列、`.pd-table-scroll` |
| `frontend/scripts/check-responsive.ts` | 断点判定自测脚本（25 条断言） |

#### 关键决策

1. **断点定义集中在 `useResponsive` 一处**：前端规则 §7.2 已规定 `768 / 1024 / 1440` 三个断点，但 CSS 与 JS 各写一套会漂移。`BREAKPOINTS` 常量是唯一来源，CSS 侧通过 `variables.css` 的同名变量对齐。
2. **用 `matchMedia` 而非监听 `resize`**：断点判定只在跨过阈值时需要重算，`resize` 事件高频触发会浪费；`matchMedia` 在浏览器内部已做节流，且能精确在跨过 768 / 1024 时回调。
3. **`matchMedia` 缺失时判为宽屏**：`useResponsive` 检测 `typeof window.matchMedia === 'function'`，非浏览器环境（SSR / 自测脚本）退化为宽屏而非抛异常 —— 自测脚本因此能在 Node 环境直接跑断点边界断言。
4. **侧栏抽屉化只在 ≤768px 生效**：平板（768–1024px）保留常驻侧栏。理由是 768px 以上的宽度够放 280px 侧栏，抽屉化反而增加一次点击。
5. **编辑页窄屏用「分时显示」而非并排**：并排会让编辑器与预览各只剩半个屏宽 —— CodeMirror 的编辑体验与预览的可读性都不可接受。改为两者共用同一区域，顶栏按钮切换「编辑 / 预览」两种视图。
6. **分时显示用 props 控制而非 CSS 类**：`.is-hidden-mobile` 这类 scoped 样式类对**子组件的根元素**无效（scoped 会加上父组件的属性选择器，子组件根元素不带该属性）。改为给 `EditorPreviewPane` 传 `hidden` prop，由组件自身的 scoped 样式处理 —— 这是一处只有实际渲染才能发现的问题。
7. **抽屉宽度按断点切换而非固定**：历史抽屉桌面端 760px（差异视图需要横向空间），窄屏下 100%，否则会超出视口。
8. **后台表格用横向滚动而非改列**：四个 Tab 的表格字段多（用户表 8 列、日志表 5 列），窄屏下改成单列会失去表格的对比性。实测发现 `el-table` 自身已内置 `el-scrollbar` 横向滚动（用户表内容宽 890px > 容器 341px 时可横向滑动），因此**不需要**额外包裹 `.pd-table-scroll` 也能滚动。外层包裹只作为兜底（防止 Element Plus 版本差异导致表格撑破页面），实测页面 `scrollWidth === clientWidth`，无横向溢出。
9. **`is-hidden-mobile` 在父组件内仍可用**：编辑器区（`.pd-editor-page-editor`）是 `EditorView` 自己的元素，scoped 样式对它有效 —— 只有子组件根元素才有上面的问题。

#### 实测结果

- `npm run check:responsive`：**25 条断言全部通过**（768 / 768+1 / 1024 / 1024+1 四个边界值 → 断点映射正确、互斥不重叠、无 `matchMedia` 时判宽屏且不抛异常）。
- 浏览器实测（375px 视口 iframe 内嵌实测 + 973px 桌面视口）：
  - **375px**：顶栏搜索折叠为图标按钮（`display: flex`，搜索框 `display: none`，点开展开整行输入框）；阅读页左侧树收进抽屉（顶栏目录按钮唤出，抽屉宽 306px，内含文档树，选中文档后自动收起）；编辑页同样抽屉化，编辑器与预览分时切换（默认编辑器 `flex` / 预览 `none`，点击后编辑器 `none` / 预览 `flex` 且预览占满 373px）；后台页用户表内容宽 890px > 容器 341px，`el-table` 内置 `el-scrollbar` 提供横向滑动；页面 `scrollWidth === clientWidth`，无横向溢出。
  - **973px**：阅读页左侧树常驻（抽屉关闭）、右栏 TOC 隐藏；编辑页预览栏隐藏（≤1024px），顶栏按钮可手动打开。
- 全部自测脚本通过：`check:registry`（9）/ `check:api`（68）/ `check:stores`（52）/ `check:tree`（13）/ `check:editor`（25）/ `check:markdown`（67）/ `check:history`（34）/ `check:admin`（50）/ `check:profile`（31）/ `check:responsive`（25）。
- `npm run type-check` / `lint` / `build` 全部通过；`src/` 下所有 `.vue` 文件均 < 300 行。

#### 实现与设计的偏差

1. **未做移动端手势（滑动边缘唤出抽屉）**：当前通过顶栏按钮唤出抽屉。加手势需处理与 CodeMirror 横向滚动的冲突，收益不抵复杂度。
2. **未做移动端专属底部导航栏**：原型未给出，移动端沿用顶栏导航。
3. **编辑器预览在窄屏是「切换」而非「上下分栏」**：分栏在 375px 宽度下两边都过窄。
4. **首页栅格在窄屏降为单列而非两列**：375px 下两列每列约 170px，卡片内的标题与摘要会被截断。

#### 遗留待办

- ~~后端：`logo` / `default_cover` 指向的 `/static/images/*` 未挂载静态资源，前端目前自带兜底，不消费后端配置值~~ → **已解决**（后端已挂载 `/static` 并落地默认 SVG 资源；前端仍自带兜底，两者并存不冲突）
- ~~后端：`markdown_theme` 是文档级字段，若要支持「按站点切换 Markdown 主题」需前端读取该字段并映射到渲染器的 class~~ → **已解决**（前端新增 `utils/theme.ts` 把 `theme__light` / `theme__dark` / `theme__gray` / `theme__sepia` 映射为 `pd-theme-*` class，配合 `assets/styles/markdown-theme.css` 实现文档级主题；站点级主题由 `md_options.markdown_theme` 决定默认值）
- 部署：`xhtml2pdf` + `reportlab` 与中文字体未确认，导出 PDF 在窄屏与生产环境下均未验证

---

### F17 遗留待办收口（2026-11-28）

**状态**：✅ 已完成（2026-11-28）　**依赖**：F9,F14,F15

#### 收口背景

F13–F16 完成后，`docs/ARCHITECTURE.md` 各模块的「遗留待办」里仍有 12 条未闭环的条目。后端模块（B1–B14）已开发完毕，因此本轮把**所有指向后端的待办补齐**，并同步落地前端入口。

#### 后端新增能力

| 文件 | 职责 |
|---|---|
| `backend/app/api/auth.py` | 新增 `PUT /api/auth/profile`（改昵称 / 邮箱 / 手机）、`POST /api/auth/avatar`（头像上传）、`GET /api/auth/avatar/{member_id}`（头像读取）、`DELETE /api/auth/avatar`（头像清除） |
| `backend/app/services/avatar_service.py` | 头像校验与落盘：写入存储插件的 `avatars/` 命名空间，读出字节流，删除物理文件 |
| `backend/app/services/auth_service.py` | 新增 `update_profile()` |
| `backend/app/api/admin.py` | 新增 `DELETE /api/admin/users/{member_id}`、`PUT /api/admin/users/{member_id}/admin}` |
| `backend/app/services/admin_service.py` | 新增 `delete_member()`（内容改挂操作管理员）、`set_member_admin()`（写 `md_options.admin_accounts`）、`collect_stats()` 补「本月新增」指标 |
| `backend/app/api/history.py` | 新增 `GET .../compare?base_history_id=&target_history_id=`（任意两版本互比）；历史列表支持 `order_by` / `order` / `modify_at` |
| `backend/app/services/history_service.py` | 新增 `compare_two_histories()`，`list_histories()` 支持动态排序与时间过滤 |
| `backend/app/models/member.py` | `md_members` 新增 `avatar_path` 列（物理路径），`avatar` 仍是对外 HTTP URL |
| `backend/app/models/document.py` | 新增 `modifier` 关系（`viewonly=True`，`lazy="selectin"`）与 `modify_name` 属性 |
| `backend/app/core/static_assets.py` | `seed_static_assets()`：把内置静态资源播种到运行期目录（已存在的不覆盖） |
| `backend/app/main.py` | 挂载 `FastAPI.mount("/static", StaticFiles(...))` |
| `backend/app/migrations/versions/0003_add_avatar_path_column.py` | 新增 `avatar_path` 列迁移 |

#### 前端新增能力

| 文件 | 职责 |
|---|---|
| `frontend/src/components/ProfileEditCard.vue` | 可编辑资料卡：昵称 / 邮箱 / 手机 + 头像上传（前端实时校验） |
| `frontend/src/composables/useProfile.ts` | 新增 `updateProfile()` / `uploadAvatar()` 与 `avatarProblems` 校验 |
| `frontend/src/api/auth.ts` / `api/admin.ts` / `api/types.ts` | 补资料更新、头像上传、删除用户、设置管理员的类型与方法 |
| `frontend/src/components/AdminUsersTab.vue` / `composables/useAdminActions.ts` | 新增「设为管理员 / 取消管理员」「删除用户」入口（含确认弹窗） |
| `frontend/src/components/AdminLogsTab.vue` | 新增按用户筛选下拉（后端 `user_id` 参数） |
| `frontend/src/components/AdminStatsCards.vue` | 展示「本月 +N」用户 / 空间 / 文档 |
| `frontend/src/components/AdminPluginsPanel.vue` | 后台「插件」Tab：展示 renderer / storage / exporter 三类插槽的注册快照 |
| `frontend/src/components/SpaceCard.vue` / `HomeSpaceGrid.vue` / `views/HomeView.vue` | 首页卡片「导出整库」入口（按 `GET /export/formats` 的 `enabled` 显隐） |
| `frontend/src/components/ReaderArticle.vue` | 页脚展示「最后编辑人」；应用 Markdown 主题 class |
| `frontend/src/utils/theme.ts` | `markdown_theme` 标识 → `pd-theme-*` class 映射 |
| `frontend/src/assets/styles/markdown-theme.css` | 文档级主题的变量覆盖与元素配色 |
| `frontend/src/assets/styles/highlight.css` | 暗色模式下代码 token 反色适配 |
| `frontend/src/utils/markdown.ts` | fence 规则产出代码块复制按钮；净化配置保持 `button` 禁用 |
| `frontend/src/components/MarkdownViewer.vue` | 代码块复制按钮的事件委托 + 剪贴板写入（含降级方案） |
| `frontend/src/router/index.ts` | `document.title` 跟随 `appStore.siteName` |

#### 关键决策

1. **删除用户时把内容改挂到操作管理员，而不是级联删除**：被删用户的空间 / 文档 / 历史若直接级联，会造成他人文档凭空消失。改挂到执行删除的管理员名下，保证内容不丢。历史日志的 `username` 写为「已删除用户」，保留审计线索但不暴露已注销账号。
2. **头像同时存 `avatar` 与 `avatar_path` 两个字段**：`avatar` 是对外可访问的 HTTP URL（前端 `<img src>` 直接用），`avatar_path` 是存储插件内的物理路径。只有后者能准确从存储插件读回字节 —— 存储插件的命名空间与文件名规则不保证能由 URL 反推。迁移 `0003` 补列。
3. **代码块复制按钮用 `span[role=button]` 而非 `<button>`**：DOMPurify 的净化配置把 `button` 列在 `FORBID_TAGS` 里（防止用户正文伪造按钮伪装成站点控件）。用 `span` + `role` + `tabindex` 既能过净化，又保留可访问性；行为由 `MarkdownViewer.vue` 的事件委托决定，不依赖任何内联事件属性。
4. **复制走 `navigator.clipboard` + `execCommand` 降级**：`navigator.clipboard` 仅在安全上下文（HTTPS / localhost）可用，非安全上下文必须能降级，否则 HTTP 部署下复制功能整体失效。
5. **代码块复制按钮用事件委托而非逐块绑定**：代码块由 `v-html` 渲染，没有 Vue 指令可用；且一个长文档可能有几十个代码块，逐块绑定监听器不划算。容器上挂一个委托监听，用 `closest('[data-copy-code]')` 定位目标。
6. **暗色反色只作用于 `span.hljs-*` token，不作用于整个 `pre`**：token 只有前景色，反相不会破坏底色；底色由 `--pd-bg-code` / `--pd-md-code-bg` 变量控制，与站点亮暗模式联动。反相整个 `pre` 会把底色一起翻掉，需要额外的背景覆盖 hack。
7. **反色用 `invert(1) hue-rotate(180deg)` 组合**：单纯 `invert(1)` 会把蓝色关键字变成橙色，可读性反而下降；补一道 `hue-rotate(180deg)` 把色相转回来，接近深色主题的观感。
8. **`markdown_theme` 做成文档级 class 而非内联样式**：站点暗色模式改的是「页面底色」，文档主题改的是「正文排版配色」，两者正交。内联样式无法参与 CSS 变量覆盖链，因此必须用 class。
9. **文档主题 class 选择器写两遍 `.pd-md-body.pd-md-body`**：`MarkdownViewer.vue` 的 scoped 样式带属性选择器，权重高于单个 class 的全局规则。刻意把权重抬高一档，保证主题覆盖一定生效。
10. **静态资源「播种」而非直接挂载 `app/static`**：配置项 `logo` 可能指向运维放进运行期目录的自定义图片。启动时复制内置资源（已存在的不覆盖）既给了开箱即用的默认资源，又不会把运维改过的文件冲掉。

#### 测试与验证

- 后端新增测试：`tests/test_profile_api.py`、`tests/test_document_modify_name.py`、`tests/test_admin_pending_api.py`、`tests/test_history_compare_api.py`。
- 后端全量：`pytest` **全部通过**（`ruff check` 亦全绿）。
- 前端：`npm run type-check` / `lint` 通过；全部自测脚本通过 —— `check:registry`（9）/ `check:api`（68）/ `check:stores`（52）/ `check:tree`（13）/ `check:editor`（25）/ `check:markdown`（67）/ `check:history`（34）/ `check:admin`（50）/ `check:profile`（31）/ `check:responsive`（25）。
- `src/` 下所有 `.vue` 文件仍 < 300 行（前端规则 §13）。

#### 遗留待办

- 部署：`xhtml2pdf` + `reportlab` 与中文字体未确认，导出 PDF 在生产环境下未验证
- 部署：`PER_DOC_STATIC_DIR` 指向的运行期目录需保证可写，否则静态资源播种失败（日志会给出告警，不影响主流程）
- ~~后续：存量 435 篇文档的 golden 基准文件尚未补齐（B8 / B10 遗留项），补齐后可用于渲染与检索的一致性回归~~ → **已在 §5.4 A-8 完成**（60 篇存量文档的 golden 基准已生成并纳入 pytest 回归）

---
