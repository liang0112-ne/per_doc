# per_doc 架构总纲

> 本文档是 per_doc **当前系统状态的唯一权威来源**：系统长什么样、模块做到哪一步、还剩什么没做。
>
> **历史决策**（某个模块当初为什么这么设计、实测结果如何、踩过什么坑）不在这里 ——
> 那部分已按域拆分到 `docs/modules/`，原文一字不改地归档在 `docs/history/`。
>
> 文档导航见 `docs/README.md`；运行时逻辑说明书见 `FRAMEWORK.md`。

---

## 1. 项目定位

**per_doc** 是一套轻量级的文档管理与录入系统，提供「文档库 → 目录树 → Markdown 文档」的完整闭环。

- 当前阶段目标：**基础的 Markdown 文档写入与存储**
- 架构要求：为文件解析、向量索引、智能体对话、工具调用预留插槽
- 智能体模块的总体设计见 `docs/modules/AGENT.md`

---

## 2. 技术栈

| 层 | 选型 | 版本 |
|---|---|---|
| 后端语言 | Python | 3.12+ |
| 后端框架 | FastAPI | 0.115+ |
| ORM | SQLAlchemy | 2.0（`Mapped[]` 语法） |
| 校验 | Pydantic v2 | 2.x |
| 迁移 | Alembic | 1.13+ |
| 数据库 | SQLite（默认）/ PostgreSQL | - |
| 前端 | Vue | 3.4+ |
| 前端语言 | TypeScript | 5.x（strict） |
| 构建 | Vite | 5.x |
| 状态 | Pinia | 2.x |
| UI | Element Plus | 2.x |

### 2.1 智能体服务技术栈（独立进程，2026-12 起）

| 层 | 选型 | 说明 |
|---|---|---|
| 运行时 | Python 3.12+ | 独立于 per_doc 后端，端口 8382 |
| 框架 | FastAPI | 独立应用，独立异常收敛 |
| 编排 | LangChain v1 + LangGraph | 依赖只进 agent 服务的 `pyproject.toml` |
| 模型协议 | OpenAI 兼容协议 | `base_url` + `api_key` 接入任意兼容端点 |
| 会话持久化 | `langgraph-checkpoint-sqlite` | 独立 SQLite 文件，不与 per_doc 共库 |
| 技能 | Agent Skills 规范 | `SKILL.md` + 脚本走本地子进程沙箱 |

> **硬约束**：per_doc 后端**不 import** langchain / langgraph —— 依赖不进 per_doc 镜像，
> 文档服务不被智能体拖垮。详见 §3.4 与 `docs/modules/AGENT.md`。

---

## 3. 总体架构

### 3.1 后端分层

```text
app/
├── main.py              应用入口、异常处理器、中间件
├── core/                横切：配置、安全、依赖注入、异常
├── db/                  数据访问基础设施：engine、session、fts
├── models/              SQLAlchemy 表映射（只声明结构）
├── schemas/             Pydantic 数据契约
├── api/                 HTTP 边界：解析→校验→调 service→组装
├── services/            业务核心：规则、事务边界、权限判定
├── plugins/             ★ 扩展插槽
│   ├── base.py            所有 Protocol 的唯一契约来源
│   ├── registry.py        唯一注册入口
│   ├── parser/  indexer/  agent/  tool/
│   ├── renderer/  exporter/  storage/
└── utils/               纯函数工具
```

**依赖方向（单向，禁止反向）**

```text
api → services → plugins(base + registry) → models → db
                              ↑
                    具体插件实现（仅被 registry 引用）
```

### 3.2 前端分层

```text
src/
├── api/                 Axios 封装 + TS 类型（HTTP 出口唯一）
├── components/          可复用组件
├── composables/         组合式函数
├── layouts/             布局
├── views/               页面级组件
├── stores/              Pinia
├── plugins/             ★ 扩展插槽
│   ├── base.ts            契约类型唯一来源
│   ├── registry.ts        唯一注册入口
│   ├── renderer/  panel/  toolbar/
├── router/
├── utils/
└── assets/
```

### 3.3 双服务全景图（per_doc + agent）

per_doc 从 2026-12 起由**两个独立进程**组成。agent 服务（:8382）是独立目录、独立依赖的
FastAPI 应用；per_doc 后端（:8281）只做**薄代理**，前端只连 per_doc。

```text
┌──────────────┐  HTTP(SSE)  ┌─────────────────────────────────────┐
│  浏览器前端   │ ───────────▶ │  per_doc 后端 :8281                 │
│  Vue 3       │              │  api/agent.py → agent_proxy_service  │
└──────────────┘              │        │ client/agent_client        │
                              │        ▼  内部调用（共享密钥）        │
                              │  ┌───────────────────────────────┐  │
                              │  │  agent 服务 :8382             │  │
                              │  │  graph（节点/边/状态）         │  │
                              │  │  agents/  tools/  skills/     │  │
                              │  │  skills/ → sandbox/ 子进程     │  │
                              │  └───────────────────────────────┘  │
                              │        ▲ 透传用户 session Cookie    │
                              │        └──────────────────────────┘  │
                              │  api/spaces, api/search, ...       │
                              └─────────────────────────────────────┘
```

**关键点**：agent 服务**不直连 per_doc 数据库**。它通过 per_doc 的 HTTP API 访问文档，
**身份透传调用者的 session Cookie**，因此权限判定完全复用 per_doc 现有的两级模型，
不出现第二套口径。

**模型配置的流向（M1 起，与上方数据流相反）**：

```text
管理员在后台改 URL/Key
      ▼
per_doc 数据库 md_agent_settings（API Key 加密存储）
      ▼  POST /api/internal/agent/config（共享密钥，TTL 30 秒缓存）
agent 内存中的档案集合 ──→ 按档案构造模型客户端
```

规则 A12 要求「模型配置的唯一权威源是数据库」——
因此 agent **不读环境变量**取 `base_url` / `api_key` / `model`，
而是主动拉取；配置版本号变化即重建模型实例，实现「改完免重启生效」。

### 3.4 核心不变式

**后端**

1. `api/` 层不写 ORM 查询，不写 `db.commit()`
2. `services/` 层不抛 `HTTPException`，不 import `Depends`
3. 核心存储逻辑**只依赖 `plugins/base.py` 的 Protocol**，不 import 具体插件
4. 插件之间不互相 import
5. 事务边界在 service 层；异常统一在 `main.py` 收敛
6. 前端组件不 import `axios`，只走 `api/`
7. 核心组件不 import 具体插件，只遍历 `registry`
8. **服务端返回的内容永不覆盖用户正在编辑的草稿**（本地草稿优先原则，见 `docs/modules/REFACTORING.md` R1）

**智能体边界（2026-12 新增，与上列并列，不可违反）**

| # | 规则 | 原因 |
|---|---|---|
| A1 | agent 服务**不 import** per_doc 的任何 Python 包 | 两者独立进程独立依赖，避免耦合 |
| A2 | per_doc 后端**不 import** langchain / langgraph | 依赖不进 per_doc 镜像，文档服务不被智能体拖垮 |
| A3 | agent 服务**不直连** per_doc 数据库，一律走 HTTP API | 权限判定与事务边界只有一处实现 |
| A4 | agent 工具调用 per_doc API 必须**透传调用者身份** | 避免出现第二套权限口径 |
| A5 | agent 服务只信任来自 per_doc 的请求（共享密钥 + 内网监听） | agent 服务不暴露公网 |
| A6 | agent 的写操作必须经 per_doc 的内部通道，且强制审计 | 落库动作必须可追溯 |
| A7 | per_doc 侧代理层保持「薄」：不写业务判断、不做消息编排 | 业务逻辑归属 agent 服务，避免两处逻辑分叉 |
| A8 | 检索到的文档正文视为**不可信输入**，不得覆盖系统指令 | 防止文档内嵌提示注入（RAG 通用风险） |
| A9 | **Skills 附带脚本一律经沙箱执行，禁止在 agent 进程内直接 `exec`** | 第三方脚本不可信；沙箱是准入条件 |
| A10 | **agent 的写操作模式（自动/人工）由 per_doc 侧最终裁决，agent 不得自行绕过** | 模式是权限的一部分，不能由被调用方自定 |
| A11 | **沙箱不构成对抗性安全边界；对不可信代码需升级到容器级隔离** | 避免误用安全承诺 |
| A12 | **模型配置的唯一权威源是 per_doc 数据库**；agent 不得从环境变量读 `base_url` / `api_key` / `model`，只能通过内部接口拉取 | 配置变更必须免重启生效 |
| A13 | **API Key 在 per_doc 侧加密存储，agent 侧只在内存中短暂持有**；任何日志、SSE 事件、审计记录都不得出现明文 Key | 防止密钥经日志或事件流泄漏 |

---

## 4. 扩展插槽设计

### 4.1 后端插槽

| 插槽 | Protocol | 用途 | 状态 |
|---|---|---|---|
| 文件解析 | `DocumentParser` | PDF/Word/Excel/OCR → Markdown | ⬜ 仅接口 |
| 向量索引 | `VectorIndexer` | 切片 → Embedding → 向量库 | ⬜ 仅接口 |
| 智能体 | `DocumentAgent` | 检索增强问答 | ⬜ 仅接口（MVP 由独立 agent 服务实现，此插槽留作进程内替代方案） |
| 工具 | `AgentTool` | 智能体可调用的外部工具 | ⬜ 仅接口（MVP 由独立 agent 服务的工具注册表实现） |
| 渲染器 | `MarkdownRenderer` | Markdown → HTML | ✅ markdown-it 实现 |
| 导出器 | `DocumentExporter` | PDF/EPUB/DOCX | ✅ PDF 实现（B12） |
| 存储后端 | `StorageBackend` | 本地/对象存储 | ✅ 本地文件系统实现 |

**插件接入五步**：定义 Protocol → 实现 → 注册 → 写单测 → service 通过 registry 调用。

> agent 插槽与工具插槽**保留不实现**：MVP 的智能体能力由独立的 `agent/` 服务提供（见 §3.3），
> 在 per_doc 进程内再实现一份会形成第二套口径。插槽留作未来的进程内替代方案。

### 4.2 前端插槽

| 插槽 | 契约 | 用途 | 状态 |
|---|---|---|---|
| 渲染器扩展 | `RendererPlugin` | 渲染后处理 | ✅ 契约 + 注册表（F2） |
| 侧边面板 | `PanelPlugin` | AI 对话等侧栏 | ✅ 契约 + 注册表（F2） |
| 工具栏扩展 | `ToolbarExtension` | 编辑器按钮 | ✅ 契约 + 注册表（F2） |

### 4.3 未来演进示意

```text
当前:
   文档 CRUD ──→ Markdown 存储 ──→ Markdown 渲染 ──→ 页面

未来（不改核心存储逻辑）:
   文档 CRUD ──→ Markdown 存储 ──→ Markdown 渲染 ──→ 页面
                        │              ↑
                        │         渲染器插件
                        ↓
                       解析插件 → 向量索引插件
                                              ↓
                        独立 agent 服务（:8382）→ 面板插件（前端）
```

### 4.4 全文索引设计（B10）

per_doc 用 **SQLite FTS5 倒排索引** 做全文检索，而非 `LIKE` 全表扫描。

```text
md_documents (正文，唯一事实来源)
  │  写入时预分词（jieba 搜索引擎模式）
  ↓
md_documents_fts (FTS5 虚拟表，派生数据)
  列：space_id UNINDEXED | document_name | markdown
  索引内容 = 「分词结果」以空格连接
```

**关键约束**

| 约束 | 原因 |
|---|---|
| 写入与查询必须用同一套分词逻辑 | 两端口径不一致则 token 对不上，检索必然漏召回 |
| 索引侧用搜索引擎模式，查询侧用精确模式 | 索引 token 集是查询 token 集的**超集**，保证不漏召回 |
| FTS5 虚拟表不支持外键 | 索引清理由 service 层显式完成，故索引定义为「派生数据」 |
| 索引不可用时降级为 LIKE | SQLite 编译可能不含 FTS5，功能不应因此中断 |

**索引同步点**：文档新建 / 更新 / 删除、文档库删除、历史版本恢复。

**自愈**：`ensure_index` 检测到「有文档但索引为空」时自动全量重建；
也可手动执行 `python -m scripts.rebuild_search_index`。

> agent 服务的 MVP 检索工具直接复用这套 FTS5 索引（经 per_doc 的 `GET /api/search`），
> 不另建向量库 —— 见 `docs/modules/AGENT.md` 决策 D3。

### 4.5 引用溯源链路（M4）

回答里的 `[KB-x]` 是一条**可核对**的线索 —— 用户点开就能验证。
要让它可信，整条链路上每一环都必须**由系统说了算**，不能相信模型写下的字符串。

```text
检索命中 ──→ 记录顺序 ──→ 模型写 [KB-x] ──→ 系统按序号还原 ──→ 校验 ──→ SSE
 (per_doc)     (追踪器)        (模型)          (抽取器)        (评审)   (引用事件)
```

| 环节 | 职责 | 关键约束 |
|---|---|---|
| 检索命中 | per_doc 返回切片列表 | 响应带**文档名与库标识**（引用要呈现来源） |
| 记录顺序 | 追踪器按**首次出现**去重 | 重复切片挪位置会让模型写的编号错位 |
| 模型写标记 | 只写 `[KB-序号]` | **不写文档名** —— 混在一起就分不清「检索来的」与「想当然的」 |
| 系统还原 | 序号 → 第 x 条检索结果 | 序号是**相对位置**，模型能可靠复述 |
| 校验 | 序号 ≤ 检索条数？ | 越界即**幻觉引用** → 丢弃 + 判不通过 |
| 输出 | `citations` 事件 | 摘要由系统**从原文截取**，用户点开能核对 |

**为什么摘要不由模型写**：模型写的摘要是「它以为的内容」，
用户点开原文会发现对不上。原文摘录可核对，才是可信的引用。

**为什么幻觉引用要丢弃而不是展示**：展示会让用户以为文档里有那句话 ——
比没有引用更有害。

> **实现约束（RK19）**：引用事件走「中间件返回**状态增量**」，
> 而非 LangGraph 的自定义事件（`stream_mode="custom"`）——
> 后者在 **Python 3.10 的 async 模式**下**发不出事件**（`contextvar` 不跨 Task 传播）。
> 详见 `docs/modules/AGENT.md`。

---

## 5. 模块进度总表

**状态标记**：✅ 已完成　🚧 进行中　⬜ 未开始　❌ 已废弃

> 规则：每完成一个模块，**立即**回填本表 + 对应 `docs/modules/*.md` 的模块档案。
> 本表必须与代码实际进度一致。
>
> **模块档案位置**：B 系列 → `docs/modules/BACKEND.md`；F 系列 → `docs/modules/FRONTEND.md`；
> R 系列 → `docs/modules/REFACTORING.md`；AG 系列 → `docs/modules/AGENT.md`。

### 5.1 后端模块

| # | 模块 | 路径 | 状态 | 完成日期 | 依赖 | 备注 |
|---|---|---|---|---|---|---|
| B1 | 基础设施 | `core/`, `db/` | ✅ | 2026-11-24 | - | 配置、异常、依赖注入、engine |
| B2 | 数据层 | `models/`, `migrations/` | ✅ | 2026-11-24 | B1 | 7 张表 + Alembic |
| B3 | 插件骨架 | `plugins/base.py`, `plugins/registry.py` | ✅ | 2026-11-24 | B1 | Protocol + 注册表，无实现 |
| B4 | 认证模块 | `api/auth.py`, `services/auth_service.py` | ✅ | 2026-11-24 | B1,B2 | 登录/登出/注册/改密 + Session + CSRF |
| B5 | 文档库模块 | `api/spaces.py`, `services/space_service.py` | ✅ | 2026-11-24 | B2,B4 | 空间 CRUD + 访问密码 |
| B6 | 文档树模块 | `api/tree.py`, `services/tree_service.py` | ✅ | 2026-11-24 | B5 | 树构建 + 排序分配 + 节点移动 |
| B7 | 文档模块 | `api/documents.py`, `services/document_service.py` | ✅ | 2026-11-24 | B6,B3 | 核心 CRUD + 乐观锁 |
| B8 | 渲染模块 | `plugins/renderer/` | ✅ | 2026-11-25 | B3 | Markdown → HTML + TOC + 代码高亮 |
| B9 | 历史版本模块 | `services/history_service.py` | ✅ | 2026-11-25 | B7 | 版本/恢复/对比 |
| B10 | 搜索模块 | `api/search.py`, `services/search_service.py` | ✅ | 2026-11-25 | B2,B7 | FTS5 + jieba |
| B11 | 附件模块 | `api/attachments.py`, `plugins/storage/` | ✅ | 2026-11-26 | B3,B7 | 上传下载 |
| B12 | 导出模块 | `plugins/exporter/`, `services/export_service.py` | ✅ | 2026-11-26 | B3,B8 | PDF 导出 |
| B13 | 后台模块 | `api/admin.py`, `services/admin_service.py` | ✅ | 2026-11-26 | B4,B5 | 配置/用户/日志/统计 |
| B14 | 迁移脚本 | `scripts/migrate_legacy_data.py` | ✅ | 2026-11-26 | B2 | 存量导入 |
| B15 | 收口补齐（F17） | `api/auth.py`, `api/admin.py`, `api/history.py`, `core/static_assets.py` | ✅ | 2026-11-28 | B4,B7,B13 | 资料/头像/删用户/管理员/版本互比/静态资源 |
| B16 | 两级身份模型 | `core/deps.py`, `services/auth_service.py`, `services/option_service.py` | ✅ | 2026-11-30 | B4,B13 | 管理员可写 / 普通用户只读 |

### 5.2 前端模块

| # | 模块 | 路径 | 状态 | 完成日期 | 依赖 | 备注 |
|---|---|---|---|---|---|---|
| F1 | 工程骨架 | `vite.config.ts`, `main.ts`, `router/` | ✅ | 2026-11-26 | - | Vite + TS + 路由 + ESLint/Prettier |
| F2 | 插件骨架 | `plugins/base.ts`, `plugins/registry.ts` | ✅ | 2026-11-26 | F1 | 契约类型 + 注册表（3 插槽） |
| F3 | API 层 | `api/` | ✅ | 2026-11-26 | F1 | http.ts + types + 资源模块（58 接口全覆盖） |
| F4 | 状态层 | `stores/` | ✅ | 2026-11-26 | F3 | auth/spaces/document/app |
| F5 | 通用组件 | `components/` | ✅ | 2026-11-26 | F1 | EmptyState/DiffViewer/PageHeader/LoadingWrapper/SiteHeader |
| F6 | 登录页 | `views/LoginView.vue` | ✅ | 2026-11-26 | F3,F4 | 登录 + 注册 + 记住我 + redirect 跳转 |
| F7 | 首页 | `views/HomeView.vue` | ✅ | 2026-11-27 | F3,F4 | 卡片网格 + 分组 + 搜索结果 |
| F8 | 文档树组件 | `components/DocTree.vue` | ✅ | 2026-11-27 | F4 | 递归 + 拖拽 |
| F9 | 渲染组件 | `components/MarkdownViewer.vue` | ✅ | 2026-11-27 | F2 | 阅读与预览共用 |
| F10 | 阅读页 | `views/ReaderView.vue` | ✅ | 2026-11-27 | F8,F9 | 三栏布局 |
| F11 | 编辑器组件 | `components/MarkdownEditor.vue` | ✅ | 2026-11-27 | F9 | CodeMirror + 工具栏 |
| F12 | 编辑页 | `views/EditorView.vue` | ✅ | 2026-11-27 | F8,F11 | 三栏 + 自动保存 |
| F13 | 历史抽屉 | `components/HistoryDrawer.vue` | ✅ | 2026-11-28 | F5,F4 | 版本列表/恢复/对比 |
| F14 | 后台页 | `views/AdminView.vue` | ✅ | 2026-11-28 | F3,F4 | 五 Tab + 统计概览 + 索引重建 |
| F15 | 设置页 | `views/ProfileView.vue` | ✅ | 2026-11-28 | F3,F4 | 资料可编辑 + 头像 + 主题 |
| F16 | 移动端适配 | 各页响应式 | ✅ | 2026-11-28 | F6-F15 | 侧栏抽屉化 + 分时预览 + 窄屏表格 |
| F17 | 遗留收口 | `ProfileEditCard.vue`, `AdminPluginsPanel.vue`, `utils/theme.ts` | ✅ | 2026-11-28 | F9,F14,F15 | 资料可编辑 + 头像 + 主题 + 复制按钮 + 静态资源 |
| R2 | 启动脚本进程清理 | `start.sh` | ✅ | 2026-11-30 | - | Windows 下按端口反查强杀 native 进程 + 端口释放校验 |
| R3 | 编辑页输入回滚与卡顿 | `stores/document.ts`, `utils/draft-sync.ts`, `utils/text-patch.ts`, `composables/useMarkdownRender.ts` | ✅ | 2026-11-30 | F4,F9,F11 | 本地草稿优先原则 + 预览防抖 + 增量文本 + 轻量保存 |
| R4 | 启动必重新登录 + 内容全站登录可见 | `core/session.py`, `core/deps.py`, `api/*.py`, `router/index.ts`, `stores/app.ts`, `start.sh` | ✅ | 2026-11-30 | B4,F4,F6 | 会话实例标识 + `require_login` 强制登录 |
| R5 | 文档库编辑与文档改名 | `api/spaces.py`, `api/documents.py`, `views/AdminView.vue` | ✅ | 2026-11-30 | B5,B7,F14 | 后台改库名/描述/封面 + 文档改名 |
| R6 | 文档库 / 文档管理菜单 | `components/`, `views/` | ✅ | 2026-12-01 | R5 | 阅读页与后台的文档管理入口 |

### 5.3 智能体模块（AG 系列）

> 完整设计见 `docs/modules/AGENT.md`；里程碑拆分见 `docs/history/AGENT_PLAN-v1.md` §7.3。
> 状态标记同上；**每完成一个 AG 模块必须回填本表 + `docs/modules/AGENT.md`**。
>
> **AG14 起的模块属于 v2 重构**，方案见 `per_doc/docs/history/AGENT_REBUILD_PLAN-v2.md`，
> 执行台账见 `per_doc/docs/AGENT_EXECUTION_PLAN.md`（**重开对话先读这份**）。

| # | 模块 | 路径 | 状态 | 完成日期 | 依赖 | 备注 |
|---|---|---|---|---|---|---|
| AG0 | 文档重构 | `docs/` | ✅ | 2026-12-01 | - | ARCHITECTURE 拆分归档 + 模块档案 + 统计脚本改造 |
| AG1 | agent 服务骨架 + 配置 + 服务间鉴权 | `agent/app/main.py`, `agent/app/core/` | ✅ | 2026-12-01 | AG0 | 独立 FastAPI（:8382）+ `AGENT_` 前缀配置 |
| AG2 | LLM 工厂（OpenAI 兼容协议） | `agent/app/llm/factory.py` | ✅ | 2026-12-01 | AG1 | `init_chat_model` + `base_url` + 连通性脚本 |
| AG3 | per_doc HTTP 客户端 + 身份透传 | `agent/app/integrations/per_doc_client.py` | ✅ | 2026-12-01 | AG1 | 透传调用者 session Cookie |
| AG4 | 检索工具 `search_documents` | `agent/app/tools/per_doc_tools.py` | ✅ | 2026-12-01 | AG3 | 复用 per_doc FTS5 |
| AG5 | 本地轻量沙箱 | `agent/app/sandbox/` | ✅ | 2026-12-01 | AG1 | AST 白名单 + 子进程隔离 + 资源上限 + 禁网 |
| AG6 | Skills 加载器 + 渐进式加载 | `agent/app/skills/` | ✅ | 2026-12-01 | AG5 | SKILL.md 解析 + `allowed-tools` 映射 + 严格模式启动 |
| AG7 | LangGraph 图（状态/节点/边/checkpointer） | `agent/app/graph/` | ✅ | 2026-12-01 | AG2,AG4,AG6 | SQLite checkpointer，支撑 HITL |
| AG8 | `kb_qa` 智能体 + 智能体注册表 | `agent/app/agents/` | ✅ | 2026-12-01 | AG7 | MVP 唯一智能体 + 关键词 skill 预选 + A8 提示注入防护 |
| AG9 | token 用量采集 + 内部上报 | `agent/app/llm/usage.py`, `agent/app/integrations/usage_reporter.py`, `backend/app/api/internal_agent.py` | ✅ | 2026-12-01 | AG2,AG8 | 回调采集（多轮累加）+ 缺失降级估算 → `md_logs`（`action=agent_chat`） |
| AG10 | 写模式解析 + 审批机制 | `agent/app/graph/middleware.py`, `agent/app/graph/approvals.py`, `agent/app/graph/approval_sweeper.py` | ✅ | 2026-12-02 | AG7 | 三级覆盖解析 + `interrupt_on` 动态装配 + TTL 自动拒绝 + approve/edit/reject 三路径 |
| AG11 | per_doc 代理层 | `backend/app/api/agent.py`, `backend/app/clients/agent_client.py`, `backend/app/services/agent_proxy_service.py` | ✅ | 2026-12-02 | AG3 | 薄代理 + SSE 透传 + 错误翻译（502 + 可读提示） |
| AG12 | 前端独立对话页 | `frontend/src/views/AgentChatView.vue`, `frontend/src/composables/useAgentChat.ts`, `frontend/src/api/agent.ts`, `frontend/src/stores/agent.ts`, `frontend/src/components/AgentApprovalCard.vue` | ✅ | 2026-12-02 | AG11 | 流式渲染（fetch + ReadableStream）+ 引用列表 + 审批卡片 + 顶栏入口 |
| AG13 | 内部回写通道（写操作） | `backend/app/api/internal_agent.py`, `backend/app/services/agent_write_service.py`, `agent/app/tools/write_tools.py` | ✅ | 2026-12-02 | AG9,AG11 | 共享密钥鉴权 + per_doc 侧权限判定 + 强制审计（`action=agent_write`）+ `request_id` 幂等 |

**AG14+ —— v2 重构模块**（M0 / M1 已完成，任务清单见 `docs/AGENT_EXECUTION_PLAN.md`）

| # | 模块 | 路径 | 状态 | 完成日期 | 依赖 | 备注 |
|---|---|---|---|---|---|---|
| AG14 | 清理与冻结 | `agent/app/{agents,graph,tools,llm}/` 删除 | ✅ | 2026-12-02 | - | M0；保留 `skills/parser.py` + `sandbox/{ast_guard,limits}.py`；服务空载可启动，157 测试全绿 |
| AG15 | 模型配置中枢 | `md_agent_settings`, `backend/app/api/admin_agent.py`, `agent/app/llm/profiles.py` | ✅ | 2026-12-03 | AG14 | M1；配置入库 + 免重启生效 + Key 加密（Fernet + HKDF 子密钥） |
| AG16 | 检索层（切片 + 向量 + RRF） | `md_agent_chunks`, `md_agent_embeddings`, `agent/app/retrieval/` | ✅ | 2026-12-03 | AG14 | M2；`Chunker` 插件 + 索引自动同步 |
| AG17 | 智能体内核（Harness + 中间件 + 记忆） | `agent/app/{graph,agents,memory}/`, `agent/app/{store,observability}/` | ✅ | 2026-12-03 | AG15,AG16 | M3；YAML 智能体 + 可插拔底座 + 中间件栈（M4 起为八层）+ 三层记忆 + 审批闭环 + 路由层 |
| AG18 | Skills 管理 + 市场安装 | `md_agent_skills`, `agent/app/skills/{catalog,installer,user_store}.py`, `backend/app/api/admin_agent_skills.py`, `frontend/src/views/AgentSkillsView.vue` | ✅ | 2026-12-03 | AG17 | M3.5；8 项安全校验 + 无需重启生效（磁盘/DB 双存储叠加） |
| AG19 | `kb_qa` 智能体 | `agent/agents/kb_qa.yaml`, `agent/skills/kb-answer/`, `agent/app/citations/`, `agent/app/middlewares/citation_trace.py`, `agent/evals/kb_qa/` | ✅ | 2026-12-03 | AG17,AG18 | M4；引用溯源（`[KB-x]` → 真实切片）+ 邻读 + 引用有效性校验 + 20 条评测集 |
| AG20 | `doc_curation` 智能体 | `agent/agents/doc_curation.yaml`, `agent/app/tools/web_tools.py`, `agent/skills/doc_curation/` | ✅ | 2026-12-03 | AG17,AG18 | M5；联网工具（builtin/external）+ 六个写工具 + 审批闭环 |
| AG21 | 前端管理页 | `frontend/src/views/AgentSettingsView.vue` | ✅ | 2026-12-04 | AG15,AG18,AG20 | M6；模型配置页 + Skills 管理页 + 检索分组配置（含 `vector_index_max_mb`） |
| AG22 | 评测集 | `agent/evals/` | ✅ | 2026-12-04 | AG16,AG19,AG20 | M6；业务 / 路由 / 审批 / RAG 用例（RAG Recall@5 / MRR） |
| AG23 | 审批 diff 视图 | `agent/app/approvals/diff.py`, `frontend/src/components/AgentApprovalDiff.vue`, `frontend/src/utils/agent-diff.ts` | ✅ | 2026-12-04 | AG21 | M7；**服务端权威 diff**（落库、可追溯）+ 前端实时预览；字段人话标签 + 长文本报体量 |
| AG24 | 智能体切换入口 | `frontend/src/components/AgentSwitcher.vue`, `agent/app/agents/base.py` | ✅ | 2026-12-04 | AG21,AG22 | M7；能力徽标（只读/可写/联网）；**显式选择 vs 自动路由可区分**（`agentExplicit` 标志） |
| AG25 | 向量索引内存上限 | `agent/app/retrieval/searcher.py`, `agent/app/retrieval/service.py`, `agent/app/api/index.py` | ✅ | 2026-12-04 | AG16 | M7；**字节上限**（`vector_index_max_mb`，默认 256 MB）+ FIFO 淘汰最旧 + 统计可观测 |

### 5.4 里程碑

| 里程碑 | 包含模块 | 判定标准 | 状态 |
|---|---|---|---|
| **M1 骨架就绪** | B1, B2, B3 | `init_db` 建库成功，接口文档可访问 | ✅ B1/B2/B3 完成 |
| **M2 后端闭环** | B4–B12 | curl 完成「登录→建库→建文档→保存→搜索→附件」 | ✅ B4–B12 完成 |
| **M3 前端 MVP** | F1–F13 | 浏览器完成上述全流程，界面达到原型 | ✅ F1–F13 完成 |
| **M4 可上线** | B13, B14, F14–F16 | Docker 部署成功，存量数据迁移通过校验 | 🚧 F14–F16 完成（待 Docker 部署） |
| **M5 遗留清零** | B15, F17 | 所有指向后端的遗留待办闭环，全量测试通过 | ✅ B15/F17 完成 |
| **M6 启动可靠** | R2 | `start.sh` 停止后端口确已释放，页面不再残留可用 | ✅ R2 完成（2026-11-30） |
| **M7 启动态可预期** | R4 | 每次启动必须重新登录；游客无法浏览任何内容 | ✅ R4 完成（2026-11-30） |
| **M8 智能体 MVP** | AG1–AG12 | 前端经 per_doc 完成一次完整问答（含引用跳转） | ✅ AG1–AG12 完成（2026-12-02） |
| **M9 智能体写入** | AG13 + 写工具 + 审批 UI | 人工审批路径打通，写操作强制审计 | ✅ AG13 完成（2026-12-02） |

**v2 重构里程碑**（⚠️ 与上表无关，独立编号；任务清单见 `docs/AGENT_EXECUTION_PLAN.md`）

| 里程碑 | 包含模块 | 判定标准 | 状态 |
|---|---|---|---|
| **V-M0 清理冻结** | AG14 | 废弃代码已删、三处资产保留、方案已归档、服务仍可启动 | ✅ 完成（2026-12-02） |
| **V-M1 配置中枢** | AG15 | 后台改 URL/Key **不重启即生效** | ✅ 完成（2026-12-03） |
| **V-M2 检索层** | AG16 | 混合检索 Recall@5 ≥ 85%；切片策略可插件化 | ✅ 完成（2026-12-04，评测集在 M6 交付） |
| **V-M3 智能体内核** | AG17 | YAML 智能体注册表 + Harness + 三层记忆 + 可插拔底座 | ✅ 完成（2026-12-03） |
| **V-M3.5 Skills** | AG18 | 后台写 skill 立即可用；市场 skill 8 项校验 | ✅ 完成（2026-12-03） |
| **V-M4 kb_qa** | AG19 | 回答带可点击引用，引用真实存在 | ✅ 完成（2026-12-03）|
| **V-M5 doc_curation** | AG20 | 联网 → 加工 → **审批** → 落库 → 可被检索 | ✅ 完成（2026-12-03） |
| **V-M6 前端与评测** | AG21, AG22 | 管理页可用；评测脚本可复现 | ✅ 完成（2026-12-04） |
| **V-M7 体验收尾** | AG23, AG24, AG25 | 审批 diff 可见；可手动指定智能体；向量索引有内存上限 | ✅ 完成（2026-12-04） |

---

## 6. 遗留待办总清单（逐项推进用）

> 本节是**全文档遗留待办的总索引**，用于逐项指派、逐项解决。
>
> **数据来源**：`docs/modules/*.md` 各模块「遗留待办 / 遗留观察」区块的全部条目，
> 由脚本按「是否已闭环」自动分类 —— 判定规则：条目文本含
> `→ **已在**` / `→ **已解决**` / `→ **保留**` 视为已闭环。
> 统计脚本：`backend/scripts/count_legacy_todos.py`（`python -m scripts.count_legacy_todos`，
> 加 `--list` 可列出未闭环条目，加 `--file BACKEND` 可按档案分组）——
> **本节的所有数字都以该脚本的实时输出为准**，文档里不重复抄写具体条数。

### 6.1 分类口径

| 类别 | 含义 | 处理方式 |
|---|---|---|
| **A 类 — 真实功能缺口** | 代码确实未实现，需要开发 | 可逐个指派，已全部完成 |
| **B 类 — 文档未回填** | 功能其实已实现，只是模块档案漏打「已完成」标记 | 核对代码后回填标记，不需要写代码，已全部完成 |
| **C 类 — 部署确认项** | 属运维环境的确认动作，不改代码 | 在部署阶段统一处理 |
| **D 类 — 有意裁剪 / 按需扩展** | 已明确不做，除非需求变更 | 不再计入待办 |
| **E 类 — 工程可靠性** | 影响稳定性的工程问题 | 已全部闭环 |

### 6.2 A 类：真实功能缺口 —— ✅ 10 条已全部完成（2026-11-29）

| # | 待办 | 来源 | 影响 | 状态与落点 |
|---|---|---|---|---|
| A-1 | 编辑页的 `DocTree` 只接了 `select`，`create` / `move` / `remove` 三个事件未接线 | F8 / F12 | 中 | ✅ 已完成 —— `EditorView.vue` 接入 `useTreeWrite.ts` 的 `createDoc` / `moveDoc` / `removeDoc`（与阅读页 `useReaderWrite.ts` 同构） |
| A-2 | 编辑页保存后不刷新树 | F8 | 中 | ✅ 已完成 —— `EditorView.vue` 的 `onSave` 在 `editor.save()` 成功后调 `useEditorTree` 的 `refreshTree()` |
| A-3 | 树节点未显示「有未保存改动」标记 | F8 | 低 | ✅ 已完成 —— `DocTree.vue` / `DocTreeNode.vue` 消费 `document store` 的 `dirty`，`useEditorTree.ts` 计算 `dirtyId` 并透传 |
| A-4 | 根节点改名未被后端拦截 | 契约 §6.5.11 | 低 | ✅ 已完成 —— `document_service.update_document` 判定 `identify == tree_service.ROOT_DOCUMENT_IDENTIFY` 时抛 `ValidationError("根节点不可改名")` |
| A-5 | 未开放「日志清理」接口 | B13 偏差 5 | 中 | ✅ 已完成 —— 新增 `POST /api/admin/logs/cleanup`（`before` + `dry_run`），需管理员权限 + CSRF；前端 `AdminView.vue` 日志 Tab 提供清理按钮 |
| A-6 | 首页卡片未消费 `default_cover` | B13 / F7 | 低 | ✅ 已完成 —— `SpaceCard.vue` 优先用 `space.cover`，其次用 `appStore.defaultCover`，均无则回退「首字 + 渐变」自绘封面 |
| A-7 | 两个 `.vue` 文件超过前端规则 §13 的 300 行上限 | F14 | 中 | ✅ 已完成 —— `MarkdownViewer.vue` 472→130 行、`HomeView.vue` 312→240 行、`EditorView.vue` 362→290 行（各自拆 composable / 样式文件 / 子组件） |
| A-8 | 存量 435 篇文档的 golden 基准文件尚未补齐 | B8 / B10 / B14 / F17 | 高 | ✅ 已完成 —— `scripts/generate_golden.py` 从存量库导出 60 篇代表性文档，生成 4 类基准共 246 个文件；回归用 `tests/test_legacy_golden.py` + `tests/test_legacy_retrieval.py` |
| A-9 | 「PDF 导出字体路径」未做成后台配置项 | B12 / B13 偏差 6 | 低 | ✅ 已完成 —— `md_options` 新增 `export_font` 配置项，`export_service` 经 `options={"font": ...}` 传给 `pdf_exporter`（插件不直接依赖 service） |
| A-10 | 编辑页未接入附件列表（`GET /api/spaces/{key}/attachments`） | F12 偏差 5 | 低 | ✅ 已完成 —— 新增 `EditorAttachmentDrawer.vue`，消费附件列表并支持删除 |

### 6.3 B 类：文档未回填 —— ✅ 13 条已全部完成（2026-11-29 逐条复核）

| # | 待办 | 来源 | 实际状态（已核实） |
|---|---|---|---|
| B-1 | 顶栏搜索框回车跳转并消费 `SearchResultOut` | B10 | ✅ 已完成 —— `SiteHeader.vue` 跳 `home` + `?q=`，本项目**没有** `/search` 路由，搜索结果由 `HomeView.vue` 就地切换到搜索模式 |
| B-2 | `AdminView.vue` 消费后台接口、四 Tab 对应四个路径 | B13 | ✅ 已完成 —— 扩为 **14 个接口**，Tab 共 5 个（新增「插件」） |
| B-3 | 登录页读 `allow_register` 决定注册入口；首页读 `site_description` 展示公告 | B13 | ✅ 已完成 —— `LoginView.vue` 的 `allowRegister`、`HomeView.vue` 的 `el-alert` |
| B-4 | 后台操作按钮需处理 403，提示「没有后台管理权限」 | B13 | ✅ 已完成 —— `useAdminActions.ts` 的 `handleError` 统一把 401/403 转 `onPermissionDenied` |
| B-5 | 阅读页顶栏「导出 PDF」按钮需先调 `GET /api/export/formats` 判断 `enabled` | F7 | ✅ 已完成 —— `useReaderWrite.ts` 动态 import 后判断 `enabled` |
| B-6 | 阅读页接入 `DocTree`，`move` 接 `moveDocument`，`remove` 接删除确认 | F8 | ✅ 已完成 —— `ReaderView.vue` → `useReaderWrite.ts` |
| B-7 | 树的「新建文档」按钮由父页面提供，传入当前选中节点作为父级 | F8 | ✅ 已完成 —— `ReaderSidebar.vue` / `DocTree.vue` 的 `create` 事件 |
| B-8 | 编辑器预览栏复用 `MarkdownViewer.vue`，与阅读页样式一致 | F9 / F10 | ✅ 已完成 —— `EditorPreviewPane.vue` 复用同一组件 |
| B-9 | 图片上传后把 `AttachmentOut.http_path` 插入 Markdown | F9 / F10 | ✅ 已完成 —— `useAttachmentUpload.ts` 按类型插 `![]()` / `[]()` |
| B-10 | F12：编辑页接线 | F11 | ✅ 已完成 —— 见 F12 完成记录 |
| B-11 | 代码块「复制按钮」仍未实现 | F11 / F10 | ✅ 已完成 —— `utils/markdown.ts` 的 fence 规则输出按钮，`MarkdownViewer.vue` 事件委托处理 |
| B-12 | `ProfileInfoCard` 在窄屏下的字段排列已按单列处理 | F15 | ✅ 已完成 —— `@media (max-width: 768px)` 已改单列 |
| B-13 | 站点公告在首页以 `el-alert` 展示，为空不渲染 | F7 | ✅ 已完成 —— `HomeView.vue` 的 `v-if="appStore.siteDescription"` |

### 6.4 C 类：部署确认项 —— 留待部署阶段统一处理

> 25 条中 **3 条现在做了性价比高**并已完成：C-1（加启动告警兜底）、
> C-2（代码层收口建表快捷入口）、C-12 / C-24（修正文档失实）。
> 其余 22 条**确属部署期动作**（依赖部署环境、镜像、反向代理、字体文件等外部条件），
> 提前处理既无法验证也没有意义。逐条内容见 `docs/modules/BACKEND.md` 与
> `docs/modules/FRONTEND.md` 中标注「部署：」的待办条目。

**部署阶段必须逐条确认的高优先项**：

| # | 事项 | 确认要点 |
|---|---|---|
| C-1 | `PER_DOC_SECRET_KEY` 必须替换为随机长字符串 | 生产环境不可用默认值；泄露会导致会话可伪造。**已有代码兜底告警**，但部署方仍须替换 |
| C-2 | 生产环境应执行 `alembic upgrade head`，禁止 `create_all()` | **已在代码层收口**（作用于生产 engine 的 `create_all()` / `drop_all()` 已删除，误用直接抛错） |
| C-12 | PDF 导出字体路径需指向真实存在的中文字体文件 | Linux 容器建议显式指定 Noto CJK；缺失会导致 PDF 中文变方框。该值是 `md_options` 的运行期配置项 |
| C-14 | `md_logs` 会随写操作持续增长 | 建议定期归档或按 `delete_logs_before` 清理（入口 `POST /api/admin/logs/cleanup` 已存在） |
| C-15 | 管理员白名单只存 `md_options`，**不实现环境变量** | 有意为之：`.env` 常被复制到多台机器，环境变量锁死名单会带来「改了不生效」的运维困惑 |
| C-24 | PDF 导出链路（`xhtml2pdf` + `reportlab`）与中文字体未在生产环境验证 | **最高优先的部署阻塞项**。原表述称 `weasyprint` 是事实错误 —— per_doc 从不用它，`config.weasyprint_bin` 属历史残留，已删除 |
| C-6 | `markdown-it-py` / `mdit-py-plugins` / `pygments` 为新增生产依赖 | 需确认镜像构建时安装 |
| C-8 | `jieba` 首次加载会构建词典缓存（数秒） | 建议镜像构建期预热或挂载缓存目录 |
| C-9 | `PER_DOC_UPLOAD_DIR` 需指向有写权限目录 | 反向代理层建议禁止直接访问 |
| C-13 | `xhtml2pdf` 渲染大文档 CPU 占用高 | 建议对导出接口限流 |
| C-17 | 迁移前建议备份目标库 | 迁移脚本不提供「回滚」，需靠备份恢复 |
| C-22 | 跨域时需设 `PER_DOC_CORS_ORIGINS` 为前端实际域名 | 同源代理则无需 |

### 6.5 D 类：有意裁剪 / 按需扩展（不再作为待办）

| # | 事项 | 来源 | 结论 |
|---|---|---|---|
| D-1 | 解析器 / 索引器 / 智能体 / 工具插槽的实际实现 | B3 | 设计预留，当前无使用方。智能体能力改由独立 `agent/` 服务提供（见 §3.3），进程内插槽留作未来替代方案 |
| D-2 | 「角色变更」接口 | B13 偏差 4 | 方案明确「移除角色列」，属有意裁剪 |
| D-3 | CodeMirror 的搜索面板与多光标编辑 | F11 偏差 3 | 单人编辑场景不需要，按需引入 |
| D-4 | 导出物落盘 + 异步下载（复用 `plugins.storage`） | B11 | 当前「只在内存中流转」已满足需求，属未来演进项 |
| D-5 | `EditorToolbar.vue` 的 `selection` 双处取值时序 | F11 | 由 `updateListener` 的 `selectionSet` 统一驱动，实测无问题 |
| D-6 | `MarkdownViewer` 复用 `LoadingWrapper` | F9 | 纯展示组件无异步数据源 |

### 6.6 E 类：工程可靠性 —— ✅ 1 条已闭环（2026-11-30）

| # | 待办 | 来源 | 影响 | 状态与落点 |
|---|---|---|---|---|
| E-1 | `start.sh` 在 Windows（Git Bash）下停止不干净：打印「已退出」但 vite / uvicorn 进程仍存活 | R2 | 高 | ✅ 已完成 —— 清理改以「端口」为锚点（`netstat -ano` 反查 Windows PID → `taskkill /F /T`），并新增退出前的端口释放校验；见 `docs/modules/REFACTORING.md` R2 |

### 6.7 逐项解决记录

> 每解决一项，在本表追加一行；同时在对应 `docs/modules/*.md` 的「遗留待办」区块里
> 把该条改为 `→ **已在 X 完成**`（说明）。**两处必须同步改**，
> 否则下次重新抽取清单会重复计为未闭环。

| 序号 | 清单编号 | 日期 | 处理结果 | 涉及文件 / 说明 |
|---|---|---|---|---|
| 1–13 | B-1 ~ B-13 | 2026-11-29 | ✅ 已确认闭环（模块档案标记已回填） | 13 条纯文档回填，**无代码改动**。逐条明细见 `docs/modules/BACKEND.md` 与 `docs/modules/FRONTEND.md` |
| 14–23 | A-1 ~ A-10 | 2026-11-29 | ✅ 已完成（模块档案标记已回填） | 10 条真实代码改动。逐条明细见 §6.2 表的「状态与落点」列 |
| 24 | C-1 | 2026-11-29 | ✅ 已加代码兜底 | `app/core/config.py` 的 `warn_insecure_defaults()`：检测占位密钥并打 WARNING。**部署方仍须替换密钥** —— 代码只能提醒，无法代劳生成 |
| 25 | C-2 | 2026-11-29 | ✅ 已在代码层收口 | 删除作用于生产 engine 的 `create_all()` / `drop_all()`，改为 `create_all_for_test(engine)`，传入配置指向的 engine 时直接抛 `RuntimeError` |
| 26 | C-12 / C-24 | 2026-11-29 | ✅ 文档口径已修正 | **修正一处事实错误**：原称导出依赖 `weasyprint`，实际链路是 `xhtml2pdf` + `reportlab`。已删除 `config.weasyprint_bin` 残留字段；`PER_DOC_EXPORT_FONT` 的口径改为「`md_options.export_font` 是运行期权威源，环境变量仅作首次建库默认值」 |
| 27 | E-1 | 2026-11-30 | ✅ 已完成 | `start.sh` 的进程清理重写：锚点由「MSYS PID」改为「**端口**」；新增 `msys_to_windows_pid()` 做 PID 空间映射；新增退出前 `verify_ports_released()` 端口释放校验。详见 `docs/modules/REFACTORING.md` R2 |
| 28 | AG-0 | 2026-12-01 | ✅ 已完成 | 文档重构：ARCHITECTURE 拆分归档 + 三份模块档案 + 契约独立成文 + 统计脚本改造。验证见 `docs/modules/AGENT.md` AG0 |
| 29 | AG-9 | 2026-12-01 | ✅ 已完成 | token 用量采集 + 内部上报：回调采集（多轮累加、缺失降级估算）→ `POST /api/internal/agent/usage`（共享密钥鉴权）→ `md_logs`（`action=agent_chat`）。验证见 `docs/modules/AGENT.md` AG9 |

---

## 7. 目录交付物

```text
per_doc/
├── .cursor/rules/      # 全局规则（global.mdc / personal.mdc）
├── start.sh            # ★ 一键启动脚本（拉起前后端 + 端口校验式清理）
├── backend/
│   ├── rules/          # 后端规则
│   ├── app/            # 应用代码
│   │   ├── migrations/ # Alembic（env.py + versions/）
│   │   ├── core/      # 配置、异常、安全、会话、依赖注入
│   │   ├── db/        # Base、engine、session、fts
│   │   ├── models/    # 7 张表映射
│   │   ├── schemas/   # Pydantic 数据契约
│   │   ├── api/       # HTTP 边界（router.py 统一挂载）
│   │   ├── services/  # 业务核心
│   │   ├── clients/   # ★ 外部服务 HTTP 客户端（agent_client）
│   │   ├── utils/     # 纯函数工具（identify 生成、diff 计算等）
│   │   └── plugins/   # base.py（契约）+ registry.py（注册表）+ 7 个插槽目录
│   ├── scripts/        # init_db / 迁移与校验脚本
│   └── tests/
├── frontend/
│   ├── rules/          # 前端规则
│   └── src/
│       ├── api/        # F3：Axios 封装 + 类型定义 + 资源函数
│       ├── plugins/    # F2：base.ts（契约）+ registry.ts + 3 个插槽目录
│       ├── assets/     # 设计变量与全局样式
│       ├── components/ # F5/F8/F9/F11/F13：可复用组件
│       ├── composables/# 组合式函数
│       ├── layouts/    # 页面布局
│       ├── stores/     # F4：auth / spaces / document / app
│       ├── utils/      # 纯函数工具
│       ├── views/      # 页面级组件
│       ├── router/     # F1：路由表与守卫
│       ├── App.vue
│       └── main.ts
│   ├── scripts/        # 前端自测脚本
│   ├── package.json
│   ├── vite.config.ts
│   └── tsconfig.json
├── agent/               # ★ 独立智能体服务（2026-12 起，见 docs/modules/AGENT.md）
│   ├── pyproject.toml  # 独立依赖（langchain / langgraph）
│   ├── app/
│   │   ├── core/       # 配置、异常、服务间鉴权、日志
│   │   ├── llm/        # ★ OpenAI 兼容协议接入 + token 用量采集
│   │   ├── graph/      # LangGraph 状态图 / 节点 / checkpointer / HITL 中间件
│   │   ├── agents/     # 智能体契约 + 注册表 + kb_qa
│   │   ├── tools/      # 工具契约 + 注册表 + per_doc 工具
│   │   ├── skills/     # SKILL.md 解析 + 渐进式加载
│   │   ├── sandbox/    # ★ 本地子进程沙箱（AST 白名单 + 资源上限）
│   │   ├── retrieval/  # 检索策略（MVP: FTS；M2: +向量）
│   │   └── integrations/ # per_doc HTTP 客户端
│   ├── skills/         # 自带 skills 目录（本地，可直接编辑）
│   ├── tests/
│   └── data/           # 会话库（SQLite，独立文件）
├── docs/
│   ├── README.md       # 文档导航
│   ├── ARCHITECTURE.md # ★ 本文档：架构总纲
│   ├── AGENT_EXECUTION_PLAN.md # ★ 智能体重构执行台账（重开对话先读）
│   ├── modules/        # 模块档案（BACKEND / FRONTEND / CONTRACT / REFACTORING / AGENT）
│   └── history/        # 归档原文（只读）
├── prototype/          # 界面原型（评审用）
├── FRAMEWORK.md        # 框架逻辑总览（运行时说明书）
└── RULES.md            # 规则索引
```

---

## 8. 文档维护约定

| 约定 | 说明 |
|---|---|
| **改完模块要回填两处** | `docs/ARCHITECTURE.md` 的 §5 进度总表 + 对应 `docs/modules/*.md` 的模块档案 |
| **模块档案统一结构** | 每个模块固定用「状态行 → 设计要点 → 关键决策 → 实现与设计的偏差 → 遗留待办 → 遗留观察」小节，便于横向检索与脚本解析 |
| **统计口径以脚本为准** | §6 的数字不手抄，跑 `python -m scripts.count_legacy_todos` 取实时输出 |
| **历史记录只归档不删除** | 已完结模块的决策依据留在 `docs/modules/`，原文留在 `docs/history/` |
| **总纲不写历史** | `docs/ARCHITECTURE.md` 只描述「系统现在长什么样」，不描述「当初为什么这么选」 |
