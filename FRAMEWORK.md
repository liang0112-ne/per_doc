# per_doc 框架逻辑总览

> 本文档是 **per_doc 重构后代码的「整体框架与运行逻辑」说明**，
> 面向接手者与后续扩展者。
>
> - 模块级细节（每个模块的完成记录、接口清单、遗留待办）见 `docs/ARCHITECTURE.md`
> - 编码规范见 `.cursor/rules/` 与 `backend/rules/`、`frontend/rules/`
> - 本文档只回答三个问题：**系统由什么组成、请求怎么流转、扩展点在哪里**

---

## 0. 一句话概览

per_doc 是一套 **FastAPI + Vue 3** 的轻量级文档管理系统，核心闭环是
「**文档库（Space） → 文档树（Tree） → Markdown 文档（Document）**」。

它不是一个「什么都能干」的系统，而是**围绕 Markdown 文档录入与管理**构建的最小可用骨架，
并在四个方向上预留了插件插槽：文件解析、向量索引、智能体问答、工具调用。

---

## 1. 目录结构与职责边界

```text
per_doc/
├── backend/                  FastAPI 后端
│   ├── app/
│   │   ├── main.py           应用入口：异常处理器、中间件、静态资源、插件注册
│   │   ├── core/             横切层：配置 / 安全 / 依赖注入 / 异常 / 日志 / 审计
│   │   ├── db/               数据访问基础设施：engine、session、FTS5 原语
│   │   ├── models/           SQLAlchemy 表映射（只声明结构，不写业务）
│   │   ├── schemas/          Pydantic 数据契约（入参 / 出参）
│   │   ├── api/              HTTP 边界：解析 → 校验 → 调 service → 组装响应
│   │   ├── services/         业务核心：规则、事务边界、权限判定
│   │   ├── plugins/          ★ 扩展插槽（Protocol 契约 + 注册表 + 具体实现）
│   │   ├── utils/            纯函数工具（diff / identifier / tokenizer）
│   │   ├── static/           站点静态资源（logo、默认封面）
│   │   └── migrations/       Alembic 迁移脚本
│   ├── scripts/              运维与迁移脚本（init_db / migrate_legacy_data / …）
│   ├── tests/                pytest 单测 + golden 基准文件
│   └── data/                 运行期数据（SQLite、uploads、static）
│
├── frontend/                 Vue 3 + TS + Vite 前端
│   ├── src/
│   │   ├── api/              Axios 封装 + TS 契约类型（HTTP 唯一出口）
│   │   ├── stores/           Pinia：auth / spaces / document / app
│   │   ├── composables/      组合式函数（useEditor / useReader / useHistory / …）
│   │   ├── components/       可复用组件（40+）
│   │   ├── views/            页面级组件（Home / Login / Reader / Editor / Admin / Profile）
│   │   ├── plugins/          ★ 前端扩展插槽（契约 + 注册表）
│   │   ├── router/           路由表 + 守卫
│   │   ├── utils/            纯工具（markdown 渲染、主题、树辅助）
│   │   ├── assets/styles/    全局样式与 CSS 变量
│   │   ├── bootstrap.ts      首屏初始化（主题 / 配置 / 登录态）
│   │   └── main.ts           应用装配
│   ├── scripts/              Node 自测脚本（vite-node）
│   └── rules/frontend.mdc    前端规范
│
├── docs/                     文档导航 + 架构总纲 + 模块档案
│   ├── README.md                文档导航（哪份文档回答什么问题）
│   ├── ARCHITECTURE.md          架构总纲（模块进度 / 待办）
│   ├── modules/                 模块档案（BACKEND / FRONTEND / CONTRACT / REFACTORING / AGENT）
│   └── history/                 归档原文（只读）
├── agent/                    ★ 独立智能体服务（:8382，独立进程 / 独立依赖）
│   ├── app/
│   │   ├── main.py              独立应用入口：异常收敛 + 路由挂载
│   │   ├── core/                配置 / 异常 / 服务间鉴权 / 日志
│   │   ├── llm/                 OpenAI 兼容协议接入 + token 用量采集
│   │   ├── graph/               LangGraph 状态图 / 节点 / checkpointer / HITL 中间件
│   │   ├── agents/              智能体契约 + 注册表 + kb_qa
│   │   ├── tools/               工具契约 + 注册表 + per_doc 工具
│   │   ├── skills/              SKILL.md 解析 + 渐进式加载 + 沙箱脚本执行
│   │   ├── sandbox/             本地子进程沙箱（AST 白名单 + 资源上限）
│   │   ├── retrieval/           检索层（切片 + 向量 + RRF + 索引自愈）
│   │   └── integrations/        per_doc HTTP 客户端（身份透传）
│   ├── skills/                 自带 Skills 目录（本地，可直接编辑）
│   ├── tests/
│   └── data/                   会话库（SQLite，独立文件）
│
├── prototype/                HTML 原型（评审用，非运行时依赖）
└── RULES.md                  规则文件索引
```

> **双服务**：per_doc 后端（:8281）与 agent 服务（:8382）是两个独立进程、独立依赖的 FastAPI 应用。
> 前端只连 per_doc；per_doc 的 `/api/agent/*` 是薄代理层，负责鉴权、转发与错误翻译。
> agent 服务**不直连** per_doc 数据库 —— 它经 per_doc 的 HTTP API 访问文档，并**透传调用者的
> session Cookie**，因此权限判定只有一处实现。详见 `docs/ARCHITECTURE.md` §3.3 与
> `docs/modules/AGENT.md`。

---

## 2. 后端运行逻辑

### 2.1 启动序列

```text
uvicorn app.main:app
   │
   ├─ 1. setup_logging()                 日志格式统一
   ├─ 2. register_all()                  插件注册（唯一入口，见 §5）
   ├─ 3. warn_insecure_defaults()        占位密钥告警（生产必须换 PER_DOC_SECRET_KEY）
   ├─ 4. create FastAPI app
   ├─ 5. add_middleware(CORSMiddleware)  跨域
   ├─ 6. add_middleware(AuditLoggingMiddleware)  写操作统一记入 md_logs
   ├─ 7. include_router(api_router)      业务路由（prefix=/api）
   ├─ 8. ensure_runtime_dirs() + seed_static_assets()  建目录、播种 logo/封面
   └─ 9. mount /static                    站点静态资源
```

**全局异常收敛**（`main.py`）——所有错误统一为 `{ code, message, detail }`：

| 异常 | HTTP | code | 说明 |
|---|---|---|---|
| `AppError` | 由异常自带 | 业务码 | 业务异常，不暴露堆栈 |
| `RequestValidationError` | 422 | 4000 | Pydantic 校验失败，`ctx` 内异常对象转字符串 |
| `SQLAlchemyError` | 500 | 5000 | 屏蔽数据库原始异常，只记日志 |
| `StarletteHTTPException` | 原状态码 | 状态码×10 | 框架级异常 |

### 2.2 请求分层与依赖方向

```text
   HTTP 请求
      │
      ▼
┌─────────────────┐  api/     参数解析、Pydantic 校验、组装响应
│  路由函数        │           ❌ 不写 ORM 查询、❌ 不 commit
└────────┬────────┘
         ▼
┌─────────────────┐  services/ 业务规则、事务边界、权限判定
│  服务函数        │            ❌ 不抛 HTTPException、❌ 不 import Depends
└────────┬────────┘
         ▼
┌─────────────────┐  plugins/   通过 registry 取插件实例
│  插件调用        │            ❌ 核心逻辑不 import 具体插件
└────────┬────────┘
         ▼
┌─────────────────┐  models/ → db/  ORM 映射 → SQLAlchemy → SQLite
└─────────────────┘
```

**依赖方向单向，禁止反向。** `api → services → plugins(base+registry) → models → db`

### 2.3 认证与安全

```text
                    ┌─────────────────────────────────────────┐
                    │  会话（Cookie，itsdangerous 签名）        │
                    │  Cookie 名: per_doc_session               │
                    │  负载: { member_id, remember }           │
                    └─────────────────────────────────────────┘
                    ┌─────────────────────────────────────────┐
                    │  CSRF Token                              │
                    │  GET  /api/auth/csrf → 写 Cookie + 返回体 │
                    │  写操作需回传请求头 X-CSRF-Token          │
                    └─────────────────────────────────────────┘
                    ┌─────────────────────────────────────────┐
                    │  私有库访问凭据（Cookie，签名）           │
                    │  Cookie 名: per_doc_access               │
                    │  负载: 已授权的 space_id 列表             │
                    │  不同 salt，与会话 Cookie 互不通用        │
                    └─────────────────────────────────────────┘
```

| 机制 | 实现 | 位置 |
|---|---|---|
| 密码哈希 | Argon2id | `core/security.py` |
| 存量密码兼容 | 识别旧格式，校验成功后升级为 Argon2id | `core/legacy_password.py` |
| 登录失败锁定 | 5 次 / 900 秒，按账号计数（内存实现） | `core/security.py` `LoginAttemptLimiter` |
| 会话签名 | `URLSafeTimedSerializer`，salt 区分用途 | `core/security.py` |
| 依赖注入 | `current_user` / `current_user_optional` / `require_admin` / `require_csrf` | `core/deps.py` |
| 访问凭据读写 | `read_granted_space_ids` / `write_access_cookie` | `core/session.py` |
| 审计日志 | 写操作中间件统一落 `md_logs` | `core/audit.py` |

### 2.4 全文检索（B10）

per_doc 用 **SQLite FTS5 倒排索引**，不是 `LIKE` 全表扫描：

```text
md_documents（正文，唯一事实来源）
     │  写入时 jieba 搜索引擎模式分词
     ▼
md_documents_fts（FTS5 虚拟表，派生数据）
     列：space_id UNINDEXED | document_name | markdown
```

| 关键约束 | 原因 |
|---|---|
| 写入与查询用**同一套分词逻辑** | 口径不一致则 token 对不上，检索必然漏召回 |
| 索引侧用搜索引擎模式，查询侧用精确模式 | 索引 token 集是查询 token 集的**超集**，保证不漏召回 |
| FTS5 虚拟表不支持外键 | 索引清理由 service 层显式完成 |
| 索引不可用时降级为 LIKE | SQLite 编译可能不含 FTS5，功能不应因此中断 |
| 标题权重 10 / 正文权重 5 | 标题命中更能代表文档主题（bm25） |

**索引同步点**：文档新建 / 更新 / 删除、文档库删除、历史版本恢复。
**自愈**：`ensure_index` 检测到「有文档但索引为空」时自动全量重建。

### 2.5 数据模型（7 张表 + 1 张索引表）

| 表 | 作用 | 关键字段 |
|---|---|---|
| `md_members` | 用户 | `member_id`、`account`、`password`(Argon2id)、`status`、`avatar_path` |
| `md_spaces` | 文档库 | `space_id`、`identify`(URL 标识)、`is_private`、`password`、`auto_save`、`history_count` |
| `md_documents` | 文档 / 目录节点 | `document_id`、`parent_id`、`order_sort`、`markdown`、`content`、`version`、`is_open` |
| `md_history` | 历史版本 | `document_id`、`action`、`version`、`markdown` 快照 |
| `md_attachments` | 附件 | `attachment_id`、`file_name`、`file_path`、`file_size`、`member_id` |
| `md_options` | 站点配置 | `option_key`、`option_value`（后台可改，运行时生效） |
| `md_logs` | 操作日志 | 审计中间件写入 |
| `md_documents_fts` | FTS5 索引 | 派生数据，不设外键 |

---

## 3. 前端运行逻辑

### 3.1 启动序列

```text
main.ts
  │
  ├─ 1. createApp(App)
  ├─ 2. createPinia() + pinia.use(persistedState)   ← 必须先于 Router
  ├─ 3. app.use(pinia)
  ├─ 4. app.use(router)              ← 触发首次导航
  ├─ 5. app.use(ElementPlus, { zhCn })
  ├─ 6. installSiteNameWatcher()     ← 必须晚于 app.use(pinia)
  ├─ 7. registerAll()                前端插件注册
  ├─ 8. void bootstrap()             ← 与 mount 并行
  └─ 9. app.mount('#app')
```

> **⚠️ 关键约束**：`router/index.ts` 在 `import` 阶段被求值，此时 Pinia 尚未安装。
> 因此**模块顶层禁止调用 `useXxxStore()`** —— 会抛
> `getActivePinia() was called but there was no active Pinia`，
> 导致整个应用无法挂载（**白屏**）。
> 需要在顶层取 store 的逻辑，一律改为导出「安装函数」，由 `main.ts` 在
> `app.use(pinia)` 之后调用（见 `installSiteNameWatcher`）。

### 3.2 启动引导与路由守卫

```text
bootstrap()                    ← 与 mount 并行执行
  ├─ applyTheme()              应用主题（纯本地，无网络请求）
  └─ Promise.allSettled([
        loadOptions(),         拉公开配置（站点名/公告/是否允许注册）—— 失败不阻塞
        restoreSession(),      取 CSRF Token → 拉 /auth/me 恢复登录态
     ])
  └─ resolveReady()            释放 readyPromise

router.beforeEach(to)
  ├─ meta.requiresAuth !== true → 直接放行
  ├─ await readyPromise        ★ 等引导完成，否则会把「还没恢复登录态」误判为未登录
  ├─ !isLoggedIn → 跳 /login?redirect=...
  └─ meta.requiresAdmin && !is_admin → 送回首页
```

### 3.3 HTTP 层（唯一出口）

```text
组件 / composable
      │  只 import @/api 的函数，禁止 import axios
      ▼
api/http.ts
  ├─ request 拦截器：写操作自动附加 X-CSRF-Token
  ├─ response 拦截器：
  │    ├─ 403 + CSRF 失败 → 自动重取 Token 并重放一次（带 X-PerDoc-Csrf-Retried 防死循环）
  │    ├─ 401 → 仅当「原本已登录」才跳登录页（游客浏览公开页不打断）
  │    └─ 网络错误 / 5xx → 统一 ElMessage 提示
  └─ 响应体统一解包为 data
```

### 3.4 状态层（Pinia）

| Store | 职责 | 关键状态 / 动作 |
|---|---|---|
| `auth` | 登录态 | `user`、`isLoggedIn`、`login()`、`logout()`、`register()`、`restoreSession()` |
| `spaces` | 文档库与文档树 | 库列表、当前库、`tree`、增删改移动节点 |
| `document` | 当前文档与编辑态 | `currentDoc`、`saving`、自动保存定时器（500ms 防抖 + 30s 静默） |
| `app` | 全局 UI 与配置 | `theme`、`siteName`、`markdownTheme`、`sidebarCollapsed`、`loadOptions()` |

**约定**：store 不直接调 `http`，一律经 `api/` 层函数；store 之间互相引用在**函数内**调用，避免循环依赖。

### 3.5 页面与路由

| 路径 | 页面 | 鉴权 | 说明 |
|---|---|---|---|
| `/` | HomeView | 公开 | 文档库卡片网格 / 分组 / 搜索结果 / 最近更新 |
| `/login` | LoginView | 公开 | 登录 + 注册（同一页切换），支持 redirect 回跳 |
| `/s/:key` | ReaderView | 公开 | 阅读页，三栏：目录树 / 正文 / TOC |
| `/s/:key/edit/:id` | EditorView | 需登录 | 编辑页，三栏：树 / CodeMirror / 预览 |
| `/manage` | AdminView | 需管理员 | 后台：文档库 / 用户 / 配置 / 日志 / 插件 五 Tab |
| `/profile` | ProfileView | 需登录 | 个人设置：资料编辑 / 头像 / 修改密码 |
| `/__components` | ComponentsDebugView | 仅 DEV | 通用组件自测页，生产构建被 tree-shaking 移除 |
| `/:pathMatch(.*)*` | NotFoundView | 公开 | 404 |

所有页面组件用动态导入 `() => import(...)`，减小首屏体积。

### 3.6 Markdown 渲染

`utils/markdown.ts` 是**唯一**渲染配置入口，阅读页与编辑页预览**共用同一个** `MarkdownViewer.vue`：

- markdown-it + highlight.js（代码高亮）+ KaTeX（数学公式）+ 表格 + 任务列表
- 外部链接自动加 `target="_blank" rel="noopener noreferrer"`
- DOMPurify 净化 / `html: false`，防 XSS
- 暗色适配：`highlight.css` 用 `invert(1) hue-rotate(180deg)` 近似反色 github 主题

---

## 4. 前后端交互契约

### 4.1 接口总览

**59 个接口**，统一前缀 `/api`。按域划分：

| 域 | 前缀 | 接口数 | 关键接口 |
|---|---|---|---|
| 认证 | `/auth` | 10 | `login` `logout` `register` `me` `csrf` `password` `profile` `avatar` |
| 文档库 | `/spaces` | 6 | `GET/POST /spaces`、`GET/PUT/DELETE /spaces/{key}` |
| 私有库访问 | `/spaces/{key}/access` | 2 | 校验 / 写入访问密码 Cookie |
| 文档树 | `/spaces/{key}/tree` | 1 | `GET` |
| 文档 | `/spaces/{key}/documents` | 6 | 增删改查 + `move` + `open` + `publish` |
| 历史版本 | `/spaces/{key}/documents/{id}/history` | 6 | 列表 / 详情 / 删除 / 恢复 / 两两对比 |
| 渲染 | `/render/preview` | 1 | Markdown → HTML（预览用） |
| 搜索 | `/search` | 1 | FTS5 全文检索 |
| 附件 | `/attachments` | 4 | 上传 / 下载 / 元信息 / 删除 |
| 导出 | `/export` | 2 | `formats` / 文档导出 / 整库导出 |
| 配置 | `/options` | 1 | 公开配置 |
| 后台 | `/admin` | 10 | 统计 / 用户 / 配置 / 日志 / 索引重建 |
| 系统 | — | 2 | `health` / `plugins` |

### 4.2 三个必须知道的接入陷阱

1. **CSRF Token 必须先取再写**
   写操作需带 `X-CSRF-Token` 请求头。Token 来自 `GET /api/auth/csrf`，
   前端存在 `localStorage['per_doc_csrf_token']`。
   登录会更换 Token，前端拦截器会在 403 时自动重取并重放一次。

2. **私有库要走「两步访问」**
   私有库首次访问返回 401/403 → 前端弹出密码框 → `POST /spaces/{key}/access`
   → 后端写入 `per_doc_access` Cookie → 之后正常访问。

3. **`GET /auth/me` 对游客返回 401 属正常**
   拦截器只在「原本已登录」时才跳登录页，游客浏览公开页不被打断。

### 4.3 状态码口径

| 码 | 含义 |
|---|---|
| 200 / 201 | 成功 / 创建成功 |
| 401 | 未登录、游客访问私有资源 |
| 403 | 无权限（非管理员、游客写操作、CSRF 失败） |
| 404 | 资源不存在 |
| 409 | 乐观锁冲突（内容已被其他会话修改） |
| 422 | 参数校验失败（`code=4000`，`detail` 为字段级列表） |
| 500 | 服务端错误（`code=5000`，不暴露堆栈） |

---

## 5. 扩展插槽

### 5.1 后端插槽

契约**唯一来源**：`backend/app/plugins/base.py`（用 `typing.Protocol`，不强制继承）。

| 插槽 | Protocol | 用途 | 状态 |
|---|---|---|---|
| 文件解析 | `DocumentParser` | PDF / Word / Excel / OCR → Markdown | ⬜ 仅接口 |
| 向量索引 | `VectorIndexer` | 切片 → Embedding → 向量库 | ⬜ 仅接口 |
| 智能体 | `DocumentAgent` | 检索增强问答 | ⬜ 仅接口 |
| 工具 | `AgentTool` | 智能体可调用的外部工具 | ⬜ 仅接口 |
| 渲染器 | `MarkdownRenderer` | Markdown → HTML | ✅ `markdown-it` |
| 导出器 | `DocumentExporter` | PDF / EPUB / DOCX | ✅ `pdf` |
| 存储后端 | `StorageBackend` | 本地 / 对象存储 | ✅ `local-fs` |

**接入五步**：定义 Protocol → 实现 → 注册 → 写单测 → service 通过 registry 调用。

```text
app/plugins/
├── base.py                      ★ 所有 Protocol 的唯一契约来源
├── registry.py                  ★ 唯一注册入口
├── renderer/markdown_it_renderer.py
├── exporter/pdf_exporter.py
├── storage/local_storage.py
├── parser/  indexer/  agent/  tool/     ← 已预留空插槽（只有 __init__.py）
```

查询当前已注册插件：`GET /api/plugins`

### 5.2 前端插槽

契约**唯一来源**：`frontend/src/plugins/base.ts`。三个插槽：

| 插槽 | 契约 | 用途 | 状态 |
|---|---|---|---|
| 渲染器扩展 | `RendererPlugin` | 内置渲染之后追加处理 | ✅ 契约 + 注册表 |
| 侧边面板 | `PanelPlugin` | AI 对话等侧栏 | ✅ 契约 + 注册表 |
| 工具栏扩展 | `ToolbarExtension` | 编辑器按钮 | ✅ 契约 + 注册表 |

**核心组件只遍历注册表**，不 import 具体插件、不硬编码扩展项：

```ts
// MarkdownViewer.vue
import { allRenderers } from '@/plugins/registry'
const rendered = computed(() => {
  let html = renderMarkdown(props.source)
  for (const plugin of allRenderers()) {
    html = plugin.transform(html, { source: props.source })
  }
  return html
})
```

### 5.3 演进路线

```text
当前:
   文档 CRUD → Markdown 存储 → Markdown 渲染 → 页面

未来（不改核心存储逻辑）:
   文档 CRUD → Markdown 存储 → Markdown 渲染 → 页面
                    │              ↑
                    │         渲染器插件
                    ↓
        解析插件 → 向量索引插件 → 智能体插件 → 面板插件（前端）
                                                ↓
                                      工具插件（外部能力）
```

---

## 6. 核心不变式

**后端**

1. `api/` 层不写 ORM 查询，不写 `db.commit()`
2. `services/` 层不抛 `HTTPException`，不 import `Depends`
3. 核心存储逻辑只依赖 `plugins/base.py` 的 Protocol，不 import 具体插件
4. 插件之间不互相 import
5. 事务边界在 service 层；异常统一在 `main.py` 收敛

**前端**

1. 组件不 import `axios`，只走 `api/`
2. 核心组件不 import 具体插件，只遍历 `registry`
3. `store` 不直接调 `http`
4. **模块顶层不调用 `useXxxStore()`**（Pinia 未安装 → 白屏）
5. 阅读页与编辑页预览必须使用同一个 `MarkdownViewer.vue`
6. 禁止硬编码颜色，一律用 `var(--pd-*)`

---

## 7. 本地运行

### 7.0 一键启动（推荐）

```bash
cd per_doc
./start.sh                 # 前台：后端 + 智能体 + 前端
./start.sh -d              # 后台；日志 logs/*.log，用 ./stop.sh 停止
./stop.sh                  # 按 PID 停止（Windows 下按端口反查兜底）
```

- 统一虚拟环境：`per_doc/.venv`（后端与智能体**共用**）
- 统一环境配置：`per_doc/.env`（后端读 `PER_DOC_*`，智能体读 `AGENT_*`）
- PID 落在 `.run/*.pid`，日志落在 `logs/{backend,agent,frontend}.log`
- 端口占用时自动顺延，并同步调整前端代理目标与智能体上游地址

参数：`--restart` / `--install` / `--init-db` / `--backend-only` /
`--agent-only` / `--frontend-only` / `--no-reload` / `--help`

### 7.1 手动启动

```bash
cd per_doc
python -m venv .venv                       # 统一虚拟环境（后端 + 智能体共用）
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env                    # 生产必须改 PER_DOC_SECRET_KEY 与 AGENT_SERVICE_TOKEN

# 后端（:8281）
cd backend && ..\.venv\Scripts\python -m scripts.init_db --admin admin --password '你的密码'
..\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8281 --reload

# 智能体服务（:8382）
cd ../agent && ..\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8382
```

- 开发端口 **8281**（与存量 MinDoc 的 8181 隔离）
- 接口文档：`http://127.0.0.1:8281/docs`
- 健康检查：`GET /api/health`
- 智能体健康检查：`GET http://127.0.0.1:8382/health`

### 7.2 前端

```bash
cd frontend
npm install
npm run dev                    # http://127.0.0.1:5173
```

- dev 走 Vite 代理 `/api` → `http://127.0.0.1:8281`（见 `.env.development`）
- 必须写 `127.0.0.1` 而非 `localhost` —— 后者会解析到 IPv6 `::` 打到错误服务

### 7.3 自测

```bash
# 后端
cd backend && ..\.venv\Scripts\python -m pytest tests -q          # 全量单测

# 智能体
cd agent && ..\.venv\Scripts\python -m pytest tests -q

# 端到端验收（需三个服务都在跑）
cd backend && ..\.venv\Scripts\python -m scripts.e2e_check

# 前端
cd frontend
npm run type-check        # vue-tsc 类型检查
npm run lint              # ESLint
npm run build             # 生产构建

# 前端业务自测脚本（vite-node，含真实 HTTP 联调）
npm run check:registry    # 插件注册表
npm run check:api         # API 层
npm run check:stores      # 状态层
npm run check:tree        # 文档树
npm run check:editor      # 编辑器动作
npm run check:history     # 历史版本
npm run check:admin       # 后台与权限边界
npm run check:agent-settings  # 智能体管理页（模型档案 + 分组配置）
npm run check:profile     # 个人设置
npm run check:responsive  # 响应式
npm run check:markdown    # Markdown 渲染
```

---

## 8. 配置速查

全部配置走 `PER_DOC_` 前缀，读取自**项目根目录的 `.env`**（见 `backend/app/core/config.py`）。
智能体服务的 `AGENT_*` 配置读取**同一份文件**（见 `agent/app/core/config.py`）。

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `PER_DOC_SITE_NAME` | `per_doc` | 站点名 |
| `PER_DOC_HOST` / `PER_DOC_PORT` | `0.0.0.0` / `8281` | 监听地址 |
| `PER_DOC_SECRET_KEY` | 占位值 | **生产必须替换**，否则会话令牌可伪造 |
| `PER_DOC_DB_ADAPTER` / `PER_DOC_DB_PATH` | `sqlite` / `./data/per_doc.db` | 数据库（相对项目根目录） |
| `PER_DOC_SESSION_MAX_AGE` | `604800` | 会话有效期（7 天） |
| `PER_DOC_SESSION_COOKIE_NAME` | `per_doc_session` | 会话 Cookie 名 |
| `PER_DOC_ACCESS_COOKIE_NAME` | `per_doc_access` | 私有库访问凭据 Cookie 名 |
| `PER_DOC_ALLOW_REGISTER` | `true` | 是否开放注册 |
| `PER_DOC_UPLOAD_DIR` | `./data/uploads` | 附件目录 |
| `PER_DOC_MAX_UPLOAD_SIZE` | `104857600` | 单文件上限（100MB） |
| `PER_DOC_ENABLE_EXPORT` | `false` | 是否开启导出 |
| `PER_DOC_EXPORT_FONT` | 空 | PDF 导出中文字体（留空自动探测系统路径） |
| `PER_DOC_CORS_ORIGINS` | `*` | 跨域白名单（逗号分隔） |
| `PER_DOC_AGENT_BASE_URL` | `http://127.0.0.1:8382` | agent 服务地址（代理层出站调用目标） |
| `PER_DOC_AGENT_TIMEOUT` | `120.0` | 调用 agent 服务的超时（秒） |
| `PER_DOC_AGENT_SERVICE_TOKEN` | 空 | per_doc → agent 的服务间共享密钥（fail-closed） |
| `PER_DOC_AGENT_TOKEN_HEADER_NAME` | `X-Agent-Token` | 内部通道鉴权请求头名 |
| `AGENT_SERVICE_TOKEN` | 空 | agent 侧的服务间密钥，**必须与 `PER_DOC_AGENT_SERVICE_TOKEN` 一致** |
| `AGENT_SERVICE_HOST` / `AGENT_SERVICE_PORT` | `127.0.0.1` / `8382` | agent 服务监听地址 |

> 站点运行时配置（站点名、公告、是否允许注册、管理员白名单等）
> 以数据库 `md_options` 表中的值为准，后台修改后立即生效，无需重启。
> `.env` 中的同名项仅在**首次建库**时用于初始化。

### 8.1 agent 服务配置

agent 服务有**独立的配置体系**（`AGENT_` 前缀，读取自 `agent/.env`），
与 per_doc 的 `PER_DOC_` 配置互不重叠。完整清单见 `docs/modules/AGENT.md` §0.3。

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `AGENT_SERVICE_TOKEN` | 空（必填） | 服务间共享密钥，两侧必须一致 |
| `AGENT_SERVICE_HOST` / `AGENT_SERVICE_PORT` | `127.0.0.1` / `8382` | 监听地址 |
| `AGENT_LLM_MAX_RETRIES` | `2` | 网络错误 / 5xx 的重试次数（4xx 不重试） |
| `AGENT_CONFIG_TTL` | `30` | 智能体配置的缓存 TTL（秒）——「改完配置生效」的延迟上界 |
| `AGENT_WRITE_MODE` | `manual` | 落库默认模式：`auto` / `manual` / `mixed` |
| `AGENT_APPROVAL_TTL` | `3600` | 审批挂起超时（秒），超时自动拒绝 |
| `AGENT_SANDBOX_TIMEOUT` | `30` | 脚本墙钟超时（秒） |
| `AGENT_DB_PATH` | `./data/agent.db` | 会话库（SQLite）路径 |

> ⚠️ **模型配置（`base_url` / `api_key` / `model`）不再有环境变量入口**（规则 A12）。
> 唯一权威源是 per_doc 数据库的 `md_agent_settings` 表，
> agent 通过 `POST /api/internal/agent/config` 拉取（TTL 缓存），
> **后台改完最长 `AGENT_CONFIG_TTL` 秒内生效，无需重启任何进程**。
> 管理页：`/manage/agent`。

---

## 9. 与 MinDoc 存量系统的关系

per_doc 是在 mindoc-master 基础上**重构**的独立系统，不共用代码库，但保留了迁移通道：

| 方面 | 说明 |
|---|---|
| 数据迁移 | `backend/scripts/migrate_legacy_data.py` —— 存量 MinDoc 数据导入 per_doc |
| 字段映射 | `backend/scripts/migration/mapping.py` |
| HTML 正文提取 | `backend/scripts/migration/html_text.py` |
| 迁移报告 | `backend/scripts/migration/report.py` —— 输出导入校验报告 |
| 密码兼容 | `core/legacy_password.py` —— 识别并升级存量密码哈希 |
| 端口隔离 | per_doc 用 **8281**，存量 MinDoc 用 8181，互不干扰 |
| 表前缀 | per_doc 统一 `md_` 前缀，与存量表名隔离 |
