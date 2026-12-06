<!--
  ============================================================================
  【归档文档 · 只读】
  本文为 per_doc 在 2026-12-01 之前的《总体框架设计》全文，内容一字未改。

  归档原因：
    原文档 3374 行 / 318 KB，其中 86% 是已完结模块的历史完成记录，
    导致「事实来源」名不副实 —— 读者要的是「系统现在长什么样」，
    而不是「某个模块当时为什么这么设计」。

  当前文档入口：
    docs/README.md            导航：哪份文档回答什么问题
    docs/ARCHITECTURE.md      架构总纲（现状 + 进度总表 + 待办）
    docs/modules/BACKEND.md   后端模块档案（B1-B16）
    docs/modules/FRONTEND.md  前端模块档案（F1-F17）
    docs/modules/CONTRACT.md  前后端接入契约（原 §6.5）
    docs/modules/REFACTORING.md 工程可靠性档案（R1-R6）
    docs/modules/AGENT.md     智能体模块档案（AG 系列）

  查历史决策请来本文；查当前状态请去 docs/ARCHITECTURE.md。
  ============================================================================
-->

# per_doc 总体框架设计

> 项目的**唯一架构事实来源**。每完成一个模块必须回填本文档的进度表。
> 编码规范见 `.cursor/rules/` 与 `*/rules/`。

---

## 1. 项目定位

**per_doc** 是一套轻量级的文档管理与录入系统，提供「文档库 → 目录树 → Markdown 文档」的完整闭环。

- 当前阶段目标：**基础的 Markdown 文档写入与存储**
- 架构要求：为文件解析、向量索引、智能体对话、工具调用预留插槽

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

### 3.3 核心不变式

1. `api/` 层不写 ORM 查询，不写 `db.commit()`
2. `services/` 层不抛 `HTTPException`，不 import `Depends`
3. 核心存储逻辑**只依赖 `plugins/base.py` 的 Protocol**，不 import 具体插件
4. 插件之间不互相 import
5. 前端组件不 import `axios`，只走 `api/`
6. 核心组件不 import 具体插件，只遍历 `registry`
7. **服务端返回的内容永不覆盖用户正在编辑的草稿**（本地草稿优先原则，见 §6 R1.5）

---

## 4. 扩展插槽设计

### 4.1 后端插槽

| 插槽 | Protocol | 用途 | 状态 |
|---|---|---|---|
| 文件解析 | `DocumentParser` | PDF/Word/Excel/OCR → Markdown | ⬜ 仅接口 |
| 向量索引 | `VectorIndexer` | 切片 → Embedding → 向量库 | ⬜ 仅接口 |
| 智能体 | `DocumentAgent` | 检索增强问答 | ⬜ 仅接口 |
| 工具 | `AgentTool` | 智能体可调用工具 | ⬜ 仅接口 |
| 渲染器 | `MarkdownRenderer` | Markdown → HTML | ✅ markdown-it 实现 |
| 导出器 | `DocumentExporter` | PDF/EPUB/DOCX | ✅ PDF 实现（B12） |
| 存储后端 | `StorageBackend` | 本地/对象存储 | ✅ 本地文件系统实现 |

**插件接入五步**：定义 Protocol → 实现 → 注册 → 写单测 → service 通过 registry 调用。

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
              解析插件 → 向量索引插件 → 智能体插件 → 面板插件（前端）
                                              ↓
                                        工具插件（外部能力）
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

---

## 5. 模块进度总表

**状态标记**：✅ 已完成　🚧 进行中　⬜ 未开始　❌ 已废弃

> 规则：每完成一个模块，**立即**回填本表 + 更新 §6 详细记录。
> 本表必须与代码实际进度一致。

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
| F3 | API 层 | `api/` | ✅ | 2026-11-26 | F1 | http.ts + types + 8 个资源模块（40 接口全覆盖） |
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
| F14 | 后台页 | `views/AdminView.vue` | ✅ | 2026-11-28 | F3,F4 | 四 Tab + 统计概览 + 索引重建 |
| F15 | 设置页 | `views/ProfileView.vue` | ✅ | 2026-11-28 | F3,F4 | 资料只读展示 + 修改密码 |
| F16 | 移动端适配 | 各页响应式 | ✅ | 2026-11-28 | F6-F15 | 侧栏抽屉化 + 分时预览 + 窄屏表格 |
| F17 | 遗留收口（F17） | `ProfileEditCard.vue`, `AdminPluginsPanel.vue`, `utils/theme.ts` | ✅ | 2026-11-28 | F9,F14,F15 | 资料可编辑 + 头像 + 主题 + 复制按钮 + 静态资源 |
| R2 | 启动脚本进程清理 | `start.sh` | ✅ | 2026-11-30 | - | Windows 下按端口反查强杀 native 进程 + 端口释放校验 |
| R3 | 编辑页输入回滚与卡顿 | `stores/document.ts`, `utils/draft-sync.ts`, `utils/text-patch.ts`, `composables/useMarkdownRender.ts` | ✅ | 2026-11-30 | F4,F9,F11 | 本地草稿优先原则 + 预览防抖 + 增量文本 + 轻量保存 |
| R4 | 启动必重新登录 + 内容全站登录可见 | `core/session.py`, `core/deps.py`, `api/*.py`, `router/index.ts`, `stores/app.ts`, `start.sh` | ✅ | 2026-11-30 | B4,F4,F6 | 会话实例标识 + `require_login` 强制登录 |

### 5.3 里程碑

| 里程碑 | 包含模块 | 判定标准 | 状态 |
|---|---|---|---|
| **M1 骨架就绪** | B1, B2, B3 | `init_db` 建库成功，接口文档可访问 | ✅ B1/B2/B3 完成 |
| **M2 后端闭环** | B4–B12 | curl 完成「登录→建库→建文档→保存→搜索→附件」 | ✅ B4–B12 完成 |
| **M3 前端 MVP** | F1–F13 | 浏览器完成上述全流程，界面达到原型 | ✅ F1–F13 完成 |
| **M4 可上线** | B13, B14, F14–F16 | Docker 部署成功，存量数据迁移通过校验 | 🚧 F14–F16 完成（待 Docker 部署） |
| **M5 遗留清零** | B15, F17 | `ARCHITECTURE.md` 中所有指向后端的遗留待办闭环，全量测试通过 | ✅ B15/F17 完成 |
| **M6 启动可靠** | R2 | `start.sh` 停止后端口确已释放，页面不再残留可用 | ✅ R2 完成（2026-11-30） |
| **M7 启动态可预期** | R4 | 每次启动必须重新登录；游客无法浏览任何内容 | ✅ R4 完成（2026-11-30） |

---

### 5.4 遗留待办总清单（逐项推进用）

> 本节是**全文档遗留待办的总索引**，用于逐项指派、逐项解决。
>
> **数据来源**：§6 各模块「遗留待办 / 遗留观察」区块的全部条目（32 个区块 / 167 条），
> 由脚本按「是否已闭环」自动分类 —— 判定规则：条目文本含
> `→ **已在**` / `→ **已解决**` / `→ **保留**` 视为已闭环。
> 统计脚本：`backend/scripts/count_legacy_todos.py`（`python -m scripts.count_legacy_todos`，
> 加 `--list` 可列出未闭环条目）—— 本节的所有数字都以该脚本的输出为准。
>
> **本轮（2026-11-29）代码级复核**：把 §6 原先 49 条未闭环条目全部回到代码逐条核对，
> 结论是 **13 条其实早已实现、只是 §6 漏打标记**（B 类），
> **10 条确属真实功能缺口**（A 类），**25 条是部署期确认动作**（C 类），
> **6 条属有意裁剪 / 按需扩展**（D 类，不再作为待办）。
> 复核结论已**同步回填 §6**（该 13 条补上闭环标记，A 类与 D 类条目加上闭环或保留标记）。
>
> **A 类推进结果（2026-11-29 已完成）**：A-1 ~ A-10 **10 条全部实现完毕**，§6 对应条目的
> 闭环标记已同步回填（复核后 §6 为 132 条已闭环 / 35 条未闭环，
> **A 类推进完成后为 141 条已闭环 / 26 条未闭环**，26 条全部为 C 类部署确认项）。
> 逐项解决记录见下方「逐项解决记录」表（第 14–23 行）。
> C 类（25 条）**留待部署阶段统一处理**，本轮未动。
>
> **分类口径**
> - **A 类 — 真实功能缺口**：代码确实未实现，需要开发。可逐个指派。
> - **B 类 — 文档未回填**：功能其实已实现，只是 §6 里的记录漏打了「已完成」标记。
>   处理方式是核对代码后回填标记，**不需要写代码**。
> - **C 类 — 部署确认项**：属运维环境的确认动作，不改代码，在部署阶段统一处理。
> - **D 类 — 有意裁剪 / 按需扩展**：已明确不做，除非需求变更，不再计入待办。
>
> **推进建议**：B 类已清（2026-11-29），A 类已清（2026-11-29），C 类留到部署阶段。

> **B 类推进结果（2026-11-29 已完成）**：13 条 B 类已**逐条回到代码复核并确认**，
> 结论全部成立（功能确已实现，只是 §6 漏打标记），§6 的闭环标记也已全部回填到位。
> 逐条复核记录见下方「逐项解决记录」表（第 1–13 行）。
> A 类已于同日完成（10 条全部实现并回填），C 类（25 条）留待部署阶段。

#### A 类：真实功能缺口（需开发）—— ✅ 10 条已全部完成（2026-11-29）

| # | 待办 | 来源 | 影响 | 状态与落点 |
|---|---|---|---|---|
| A-1 | 编辑页的 `DocTree` 只接了 `select`，`create` / `move` / `remove` 三个事件未接线 | §6 F8 / F12 | 中 | ✅ 已完成 —— `EditorView.vue` 接入 `useTreeWrite.ts` 的 `createDoc` / `moveDoc` / `removeDoc`（与阅读页 `useReaderWrite.ts` 同构） |
| A-2 | 编辑页保存后不刷新树 | §6 F8 | 中 | ✅ 已完成 —— `EditorView.vue` 的 `onSave` 在 `editor.save()` 成功后调 `useEditorTree` 的 `refreshTree()` |
| A-3 | 树节点未显示「有未保存改动」标记 | §6 F8 | 低 | ✅ 已完成 —— `DocTree.vue` / `DocTreeNode.vue` 消费 `document store` 的 `dirty`，`useEditorTree.ts` 计算 `dirtyId` 并透传 |
| A-4 | 根节点改名未被后端拦截 | §6.5.11 | 低 | ✅ 已完成 —— `document_service.update_document` 判定 `identify == tree_service.ROOT_DOCUMENT_IDENTIFY` 时抛 `ValidationError("根节点不可改名")` |
| A-5 | 未开放「日志清理」接口 | §6 B13 偏差 5 | 中 | ✅ 已完成 —— 新增 `POST /api/admin/logs/cleanup`（`before` + `dry_run`），需管理员权限 + CSRF；前端 `AdminView.vue` 日志 Tab 提供清理按钮 |
| A-6 | 首页卡片未消费 `default_cover` | §6 B13 / F7 | 低 | ✅ 已完成 —— `SpaceCard.vue` 优先用 `space.cover`，其次用 `appStore.defaultCover`，均无则回退「首字 + 渐变」自绘封面 |
| A-7 | 两个 `.vue` 文件超过前端规则 §13 的 300 行上限 | §6 F14 | 中 | ✅ 已完成 —— `MarkdownViewer.vue` 472→130 行（拆 `components/markdown-viewer.css` + `composables/useCodeCopy.ts`），`HomeView.vue` 312→240 行（拆 `views/home-view.css` + `composables/useHomeSearch.ts`），`EditorView.vue` 362→290 行（拆 `useEditorLayout.ts` / `useEditorTree.ts` / `EditorTreePanel.vue` / `EditorStatusBar.vue`） |
| A-8 | 存量 435 篇文档的 golden 基准文件尚未补齐 | §6 B8 / B10 / B14 / F17 | 高 | ✅ 已完成 —— `scripts/generate_golden.py` 从 `mindoc_windows_amd64/mindoc_db` 导出 60 篇代表性文档，生成 `.md` / `.html` / `.toc.json` / `.retrieval.json` 基准；回归用 `tests/test_legacy_golden.py` + `tests/test_legacy_retrieval.py` |
| A-9 | 「PDF 导出字体路径」未做成后台配置项 | §6 B12 / B13 偏差 6 | 低 | ✅ 已完成 —— `md_options` 新增 `export_font` 配置项（默认取 `settings.export_font`），`export_service` 经 `options={"font": ...}` 传给 `pdf_exporter`（插件不直接依赖 service） |
| A-10 | 编辑页未接入附件列表（`GET /api/spaces/{key}/attachments`） | §6 F12 偏差 5 | 低 | ✅ 已完成 —— 新增 `EditorAttachmentDrawer.vue`，消费 `GET /api/spaces/{key}/attachments?document_id=...` 并支持删除 |

#### B 类：文档未回填（已核对代码，§6 标记已回填 —— 13 条，2026-11-29 逐条复核通过）

| # | 待办 | 来源 | 实际状态（已核实） |
|---|---|---|---|
| B-1 | 顶栏搜索框回车跳转并消费 `SearchResultOut` | §6 B10 | ✅ 已完成 —— 但**表述需修正**：`SiteHeader.vue` 跳的是 `home` + `?q=`，本项目**没有** `/search` 路由，搜索结果由 `HomeView.vue` 就地切换到搜索模式 |
| B-2 | `AdminView.vue` 消费后台 11 个接口、四 Tab 对应四个路径 | §6 B13 | ✅ 已完成 —— F17 后扩为 **14 个接口**（后端 `api/admin.py` 13 个路由 + `GET /api/plugins`），Tab 另加「插件」（`AdminView.vue` 的 `TabName` 共 5 个） |
| B-3 | 登录页读 `allow_register` 决定注册入口；首页读 `site_description` 展示公告 | §6 B13 | ✅ 已完成 —— `LoginView.vue` 的 `allowRegister`（→ `LoginForm.vue` 的 `switch-visible`）、`HomeView.vue` 的 `el-alert` |
| B-4 | 后台操作按钮需处理 403，提示「没有后台管理权限」 | §6 B13 | ✅ 已完成 —— `useAdminActions.ts` 的 `handleError` 统一把 401/403 转 `onPermissionDenied`，`AdminView.vue` 展示 `el-alert` |
| B-5 | 阅读页顶栏「导出 PDF」按钮需先调 `GET /api/export/formats` 判断 `enabled` | §6 F7 | ✅ 已完成 —— `useReaderWrite.ts` 动态 import 后判断 `enabled`，`ReaderToolbar.vue` 据 `exportVisible` 显隐 |
| B-6 | 阅读页接入 `DocTree`，`move` 接 `moveDocument`、`remove` 接删除确认 | §6 F8 | ✅ 已完成 —— `ReaderView.vue` 的 `onMove` / `onRemove`（编辑页部分见 A-1） |
| B-7 | 树的「新建文档」按钮由父页面提供，传入当前选中节点作为父级 | §6 F8 | ✅ 已完成 —— `ReaderSidebar.vue` / `DocTree.vue` 的 `create` 事件 |
| B-8 | 编辑器预览栏复用 `MarkdownViewer.vue`，与阅读页样式一致 | §6 F9 / F10 | ✅ 已完成 —— `EditorPreviewPane.vue` 复用同一组件 |
| B-9 | 图片上传后把 `AttachmentOut.http_path` 插入 Markdown | §6 F9 / F10 | ✅ 已完成 —— `useAttachmentUpload.ts` 按类型插 `![]()` / `[]()` |
| B-10 | F12：编辑页接线 | §6 F11 | ✅ 已完成 —— 见 F12 完成记录 |
| B-11 | 代码块「复制按钮」仍未实现 | §6 F11 / F10 | ✅ 已完成 —— F17：`utils/markdown.ts` 的 fence 规则输出按钮，`MarkdownViewer.vue` 事件委托处理 |
| B-12 | `ProfileInfoCard` 在窄屏下的字段排列已按单列处理 | §6 F15 | ✅ 已完成 —— `ProfileInfoCard.vue` 的 `@media (max-width: 768px)` 已改单列 |
| B-13 | 站点公告（`site_description`）在首页以 `el-alert` 展示，为空不渲染 | §6 F7 | ✅ 已完成 —— `HomeView.vue` 的 `v-if="appStore.siteDescription"` |

#### C 类：部署确认项（不改代码，部署阶段统一处理）

> **C 类推进结果（2026-11-29 部分处理）**：25 条里筛出 **3 条「现在做性价比高」**并已完成 ——
> C-1（加启动告警兜底）、C-2（代码层收口建表快捷入口）、
> C-12 / C-24（修正文档失实：`weasyprint` 从未被 per_doc 使用，实际依赖是 `xhtml2pdf` + `reportlab`）。
> 其余 22 条**确属部署期动作**（依赖部署环境、镜像、反向代理、字体文件等外部条件），
> **留待部署阶段统一处理**，本轮不动。逐项记录见下方「逐项解决记录」表（第 24–26 行）。

| # | 事项 | 来源 | 确认要点 |
|---|---|---|---|
| C-1 | `PER_DOC_SECRET_KEY` 必须替换为随机长字符串 | §6 B1 / B4 | 生产环境不可用默认值；泄露会导致会话可伪造 → **已加代码兜底**（`config.warn_insecure_defaults()` 在启动时检测占位值并告警），部署方仍须替换 |
| C-2 | 生产环境应执行 `alembic upgrade head`，禁止 `create_all()` | §6 B2 | 建库唯一路径 → **已在代码层收口**（删除作用于生产 engine 的 `create_all()` / `drop_all()`，改为 `create_all_for_test(engine)`，传入配置指向的 engine 时直接拒绝） |
| C-3 | `PER_DOC_SESSION_COOKIE_SECURE=true` 仅在 HTTPS 下开启 | §6 B4 | HTTP 环境开启会导致 Cookie 无法下发 |
| C-4 | `PER_DOC_ALLOW_REGISTER=false` 可关闭公开注册 | §6 B4 | 生产环境建议关闭 |
| C-5 | `PER_DOC_ACCESS_COOKIE_NAME` 可自定义访问凭据 Cookie 名 | §6 B5 | 默认 `per_doc_access`；多实例部署时需区分 |
| C-6 | `markdown-it-py` / `mdit-py-plugins` / `pygments` 为新增生产依赖 | §6 B8 | 已写入 `requirements.txt`，需确认镜像构建时安装 |
| C-7 | 历史版本会随文档保存持续增长，建议为文档库设置 `history_count` 上限 | §6 B9 | 现已由 `space.history_count` 落地，需确认默认上限 |
| C-8 | `jieba` 首次加载会构建词典缓存（数秒），建议镜像构建期预热或挂载缓存目录 | §6 B10 | 影响首个搜索请求的响应时间 |
| C-9 | `PER_DOC_UPLOAD_DIR` 需指向有写权限目录；反向代理层建议禁止直接访问 | §6 B11 | 安全项 |
| C-10 | `PER_DOC_MAX_UPLOAD_SIZE` 与 `PER_DOC_UPLOAD_EXTENSIONS` 调整后需同步前端提示文案 | §6 B11 | 配置与文案两处（后台「配置」Tab 已有 MB 提示） |
| C-11 | `PER_DOC_ENABLE_EXPORT=false` 时导出接口返回 400，前端据此隐藏入口 | §6 B12 | 前端已按 `enabled` 隐藏，需确认后端开关同步 |
| C-12 | PDF 导出字体路径需指向真实存在的中文字体文件；Linux 容器建议显式指定 Noto CJK | §6 B12 / §5.4 A-9 | 缺失会导致 PDF 中文变方框。**口径修正**：该值已是 `md_options` 的运行期配置项（后台「PDF 导出字体路径」可改），`PER_DOC_EXPORT_FONT` 仅作**首次建库的默认值**；`export_service` 读 `md_options` 后经 `options["font"]` 传给插件 |
| C-13 | xhtml2pdf 渲染大文档 CPU 占用高，建议对导出接口限流 | §6 B12 | 性能项 |
| C-14 | `md_logs` 会随写操作持续增长，建议定期归档或按 `delete_logs_before` 清理 | §6 B13 | 清理入口依赖 A-5 的接口 |
| C-15 | `PER_DOC_ADMIN_ACCOUNTS` 未实现为环境变量，白名单只存 `md_options` | §6 B13 / B16 | 首次建库由 `init_db` 写入首个管理员；白名单以 `md_options` 为权威源，运行时可改。**保持不实现环境变量**：`.env` 常被复制到多台机器 / 打进部署包，环境变量锁死管理员名单会带来「改了不生效」或「误覆盖」的运维困惑 |
| C-16 | `md_options` 为运行时权威源，改配置不改 `.env` | §6 B13 | 运维口径，避免双写 |
| C-17 | 迁移前建议备份目标库；迁移脚本不提供「回滚」 | §6 B14 | 需靠备份恢复 |
| C-18 | MySQL 源库需额外安装 `pymysql` | §6 B14 | 脚本会给出明确提示 |
| C-19 | 存量 `uploads/` 目录不在源库同级上级目录时，需 `--legacy-root` 显式指定 | §6 B14 | 迁移参数 |
| C-20 | 迁移后建议执行 `python -m scripts.rebuild_search_index` 复核索引 | §6 B14 | 迁移脚本默认已重建 |
| C-21 | 生产环境 `VITE_API_BASE` 应为空或与反向代理路径一致 | §6 F1 / F3 | 不写死后端内网地址 |
| C-22 | 跨域时需设 `PER_DOC_CORS_ORIGINS` 为前端实际域名 | §6 F3 | 同源代理则无需 |
| C-23 | `enable_export=false` 时前端不显示导出按钮；开启后需确认中文字体路径 | §6 F10 / F12 / F15 | 与 C-11 / C-12 同源 |
| C-24 | PDF 导出链路（`xhtml2pdf` + `reportlab`）与中文字体未在生产环境验证 | §6 F16 / F17 | 与 C-12 同源，是最高优先的部署阻塞项。**口径修正**：原表述写的是 `weasyprint`，但 per_doc 的 PDF 导出**从不用 weasyprint**（`app/` 下零引用，`requirements.txt` 也未声明），实际依赖是 `xhtml2pdf` + `reportlab`；`config.weasyprint_bin` 是历史残留字段 |
| C-25 | `PER_DOC_STATIC_DIR` 指向的运行期目录需保证可写 | §6 F17 | 否则静态资源播种失败（仅告警，不阻塞主流程） |

#### D 类：有意裁剪 / 按需扩展（不再作为待办）

| # | 事项 | 来源 | 结论 |
|---|---|---|---|
| D-1 | 解析器 / 索引器 / 智能体 / 工具插槽的实际实现 | §6 B3 | 设计预留，当前无使用方 |
| D-2 | 「角色变更」接口 | §6 B13 偏差 4 | 方案 §7.7 明确「移除角色列」，属有意裁剪 |
| D-3 | CodeMirror 的搜索面板与多光标编辑 | §6 F11 偏差 3 | 单人编辑场景不需要，按需引入 |
| D-4 | 导出物落盘 + 异步下载（复用 `plugins.storage`） | §6 B11 | 当前「只在内存中流转」已满足需求，属未来演进项 |
| D-5 | `EditorToolbar.vue` 的 `selection` 双处取值时序 | §6 F11 | 由 `updateListener` 的 `selectionSet` 统一驱动，实测无问题 |
| D-6 | `MarkdownViewer` 复用 `LoadingWrapper` | §6 F9 | 纯展示组件无异步数据源 |

#### E 类：工程可靠性（本轮新增，已闭环）

> **E 类推进结果（2026-11-30 已完成）**：1 条，**已实现并实测通过**。
> 逐项记录见下方「逐项解决记录」表（第 27 行）与 §6 的 R2 章节。

| # | 待办 | 来源 | 影响 | 状态与落点 |
|---|---|---|---|---|
| E-1 | `start.sh` 在 Windows（Git Bash）下停止不干净：打印「已退出」但 vite / uvicorn 进程仍存活，页面仍可打开并编辑 | §6 R2 | 高 | ✅ 已完成 —— 清理改以「端口」为锚点（`netstat -ano` 反查 Windows PID → `taskkill /F /T`），并新增退出前的端口释放校验；见 §6 R2 |

#### 状态统计

| 类别 | 总数 | 已闭环 | 未闭环 |
|---|---|---|---|
| A 类（真实功能缺口） | 10 | 10 | 0 |
| B 类（文档未回填，已回填 §6） | 13 | 13 | 0 |
| C 类（部署确认项） | 25 | 3 | 22 |
| D 类（有意裁剪 / 按需扩展） | 6 | — | — |
| E 类（工程可靠性） | 1 | 1 | 0 |
| **合计（需跟踪项）** | **49** | **27** | **22** |

> 注：§6 各模块「遗留待办 / 遗留观察」区块共 32 个区块 / 167 条。
> 复核前 118 条已带闭环标记、49 条未闭环；B 类复核回填后 §6 为 **132 条已闭环 / 35 条未闭环**；
> **A 类全部完成后 §6 为 141 条已闭环 / 26 条未闭环**；
> **C 类部分处理后 §6 为 142 条已闭环 / 25 条未闭环**（25 条全部为 C 类部署确认项，
> 与下方 C 类表的 22 条差 3 条为同一部署事项在 §6 中重复登记）。
> **R2 完成后 §6 为 144 条已闭环 / 25 条未闭环**（R2 新增「遗留待办」区块 2 条，均带闭环标记）。
> 本清单的 49 个待跟踪项 = 35 条未闭环 §6 条目（去重后）+ 13 条已回填 §6 的 B 类条目 + E-1。
>
> A 类里有 **3 项不在上述 167 条之内**，因为它们的出处不是「遗留待办」区块而是别处：
> A-4 出自 §6.5.11「后端侧遗留」，A-9 出自 §6 B13 的「与设计的偏差 6」，
> A-10 出自 §6 F12 的「与设计的偏差 5」。
>
> 本清单的 A / B 分类为**代码级复核结论**，与 §6 的原始表述可能不一致。
> 逐项解决时需**同步回填 §6 对应条目的闭环标记**，保持两处口径一致。

#### 逐项解决记录

> 每解决一项，在下表追加一行；同时在 §6 对应模块的「遗留待办」区块里把该条改为
> `→ **已在 X 完成**（说明）`。**两处必须同步改**，否则下次重新抽取清单会重复计为未闭环。

| 序号 | 清单编号 | 日期 | 处理结果 | 涉及文件 / 说明 |
|---|---|---|---|---|
| 1 | B-1 | 2026-11-29 | ✅ 已确认闭环（§6 标记已回填） | `SiteHeader.vue` 的 `onSearch()` 回车跳 `home` + `?q=`；`HomeView.vue` 就地切换搜索模式并消费 `SearchResultOut`（`SearchResultList.vue` 展示 `snippet` / `space_name`）。**本项目无 `/search` 路由**，§6 原表述已按此修正 |
| 2 | B-2 | 2026-11-29 | ✅ 已确认闭环（§6 标记已回填） | `AdminView.vue` 的 `TabName = 'spaces' \| 'users' \| 'options' \| 'logs' \| 'plugins'`（5 Tab）；后端 `api/admin.py` 13 个路由 + `GET /api/plugins`（`main.py`），前端 `api/admin.ts` 14 个方法 |
| 3 | B-3 | 2026-11-29 | ✅ 已确认闭环（§6 标记已回填） | `LoginView.vue` 的 `allowRegister`（→ `LoginForm.vue` 的 `switch-visible`）；`HomeView.vue` 的 `el-alert`（`v-if="appStore.siteDescription"`） |
| 4 | B-4 | 2026-11-29 | ✅ 已确认闭环（§6 标记已回填） | `useAdminActions.ts` 的 `handleError()` 把 401/403 转 `onPermissionDenied`；`AdminView.vue` 的 `el-alert`（`title="没有后台管理权限"`） |
| 5 | B-5 | 2026-11-29 | ✅ 已确认闭环（§6 标记已回填） | `useReaderWrite.ts` 的 `loadExportCapability()` 动态 import `fetchExportFormats()` 判断 `enabled`；`ReaderToolbar.vue` 按 `exportVisible` 显隐 |
| 6 | B-6 | 2026-11-29 | ✅ 已确认闭环（§6 标记已回填） | `ReaderView.vue` 的 `onMove` / `onRemove` → `useReaderWrite.ts` 的 `moveDoc` / `removeDoc`（`ElMessageBox` 确认）。（编辑页部分见 A-1） |
| 7 | B-7 | 2026-11-29 | ✅ 已确认闭环（§6 标记已回填） | `ReaderSidebar.vue` 的 `onCreateTop()` → `emit('create', { parentId: 0 })`；`DocTree.vue` 的 `onCreate` → `DocTreeNode.vue` 的节点级「新建子文档」 |
| 8 | B-8 | 2026-11-29 | ✅ 已确认闭环（§6 标记已回填） | `EditorPreviewPane.vue` 直接复用 `MarkdownViewer.vue`（`<MarkdownViewer :source="source" :document-id="documentId" />`），与阅读页同一组件 |
| 9 | B-9 | 2026-11-29 | ✅ 已确认闭环（§6 标记已回填） | `useAttachmentUpload.ts` 按 `IMAGE_EXTENSIONS` 分流，图片插 `![]()`、其他插 `[]()`，路径取 `AttachmentOut.http_path` |
| 10 | B-10 | 2026-11-29 | ✅ 已确认闭环（§6 标记已回填） | `EditorView.vue` 接线完成：三栏布局（`DocTree` + `MarkdownEditor` + `EditorPreviewPane`）、`EditorPageBar`、状态栏、历史抽屉。见 §6 F12 完成记录 |
| 11 | B-11 | 2026-11-29 | ✅ 已确认闭环（§6 标记已回填） | `utils/markdown.ts` 的 `fence` 规则输出 `data-copy-code` 按钮；`MarkdownViewer.vue` 用 `handleBodyClick` / `handleBodyKeydown` 事件委托处理复制（含 `execCommand` 降级） |
| 12 | B-12 | 2026-11-29 | ✅ 已确认闭环（§6 标记已回填） | `ProfileInfoCard.vue` 的 `@media (max-width: 768px)` 下 `grid-template-columns: 1fr`（单列） |
| 13 | B-13 | 2026-11-29 | ✅ 已确认闭环（§6 标记已回填） | `HomeView.vue` 的 `el-alert` 带 `v-if="appStore.siteDescription"`，空值整块不渲染 |

**B 类小结**：13 条全部核对通过，**无需任何代码改动**（纯文档回填），
§6 的闭环标记已逐条同步，统计口径经脚本复核仍为 **132 条已闭环 / 35 条未闭环**。

| 序号 | 清单编号 | 日期 | 处理结果 | 涉及文件 / 说明 |
|---|---|---|---|---|
| 14 | A-1 | 2026-11-29 | ✅ 已完成（§6 标记已回填） | 新增 `composables/useTreeWrite.ts`（`createDoc` / `moveDoc` / `removeDoc`），`EditorView.vue` 把 `DocTree` 的 `create` / `move` / `remove` 事件接到这三个动作（与阅读页 `useReaderWrite.ts` 同构，删除走 `ElMessageBox` 确认） |
| 15 | A-2 | 2026-11-29 | ✅ 已完成（§6 标记已回填） | `composables/useEditorTree.ts` 提供 `refreshTree()`；`EditorView.vue` 的 `onSave` 在 `editor.save()` 成功后调用，保存会改 `order_sort` / `parent_id` 故需重拉树 |
| 16 | A-3 | 2026-11-29 | ✅ 已完成（§6 标记已回填） | `useEditorTree.ts` 从 `document store` 的 `dirty` 计算 `dirtyId` 并透传给 `DocTree.vue`；`DocTreeNode.vue` 据 `dirty` 渲染未保存改动圆点 |
| 17 | A-4 | 2026-11-29 | ✅ 已完成（§6 标记已回填） | `services/document_service.py` 的 `update_document`：当 `payload.document_name is not None and document.identify == tree_service.ROOT_DOCUMENT_IDENTIFY` 时抛 `ValidationError("根节点不可改名")`；测试见 `tests/test_document_service.py` |
| 18 | A-5 | 2026-11-29 | ✅ 已完成（§6 标记已回填） | 后端 `POST /api/admin/logs/cleanup`（`AdminLogCleanup` 入参含 `before` + `dry_run`，`AdminLogCleanupOut` 返回删除条数），依赖管理员权限 + CSRF；`services/log_service.py` 补 `count_logs_before` / `delete_logs_before`；前端 `AdminView.vue` 日志 Tab 加清理按钮；测试见 `tests/test_admin_api.py` |
| 19 | A-6 | 2026-11-29 | ✅ 已完成（§6 标记已回填） | `components/SpaceCard.vue` 的封面优先级改为 `space.cover` → `appStore.defaultCover` → 「首字 + 渐变」自绘兜底 |
| 20 | A-7 | 2026-11-29 | ✅ 已完成（§6 标记已回填） | `MarkdownViewer.vue` 472→130 行（拆 `components/markdown-viewer.css` + `composables/useCodeCopy.ts`）；`HomeView.vue` 312→240 行（拆 `views/home-view.css` + `composables/useHomeSearch.ts`）；`EditorView.vue` 362→290 行（拆 `composables/useEditorLayout.ts` / `composables/useEditorTree.ts` / `components/EditorTreePanel.vue` / `components/EditorStatusBar.vue`） |
| 21 | A-8 | 2026-11-29 | ✅ 已完成（§6 标记已回填） | 新增 `backend/scripts/generate_golden.py`：从 `mindoc_windows_amd64/mindoc_db` 导出 60 篇代表性文档，生成 `.md` / `.html` / `.toc.json` / `.retrieval.json` 四类基准（`tests/fixtures/golden/legacy/`，共 246 个文件）；回归用 `tests/test_legacy_golden.py`（渲染一致性）与 `tests/test_legacy_retrieval.py`（检索一致性），全部通过 |
| 22 | A-9 | 2026-11-29 | ✅ 已完成（§6 标记已回填） | `services/option_service.py` 新增 `export_font` 配置项（默认值取 `settings.export_font`）；`services/export_service.py` 读出后经 `_run_exporter(options={"font": font_path})` 传给 `plugins/exporter/pdf_exporter.py` 的 `prepare_font(configured)`，插件不直接依赖 service，依赖方向不倒置；测试见 `tests/test_export_service.py` |
| 23 | A-10 | 2026-11-29 | ✅ 已完成（§6 标记已回填） | 新增 `components/EditorAttachmentDrawer.vue`：消费 `GET /api/spaces/{key}/attachments?document_id=...` 拉取当前文档附件、支持删除；由 `EditorView.vue` 的工具栏按钮打开 |

**A 类小结**：10 条全部实现完毕，**均为真实代码改动**（无一条属于文档漏打标记），
§6 的闭环标记已逐条同步，统计口径经脚本复核为 **141 条已闭环 / 26 条未闭环**，
剩余 26 条全部是 C 类部署确认项。

| 序号 | 清单编号 | 日期 | 处理结果 | 涉及文件 / 说明 |
|---|---|---|---|---|
| 24 | C-1 | 2026-11-29 | ✅ 已加代码兜底（§6 标记已回填） | `app/core/config.py` 新增 `warn_insecure_defaults()`：检测 `PER_DOC_SECRET_KEY` 是否仍为占位值，返回告警文案；`app/main.py` 启动时调用并打 WARNING 日志。**部署方仍须替换密钥** —— 代码只能提醒「忘记替换」，无法代劳生成生产密钥。测试见 `tests/test_core.py::TestInsecureDefaultWarnings` |
| 25 | C-2 | 2026-11-29 | ✅ 已在代码层收口（§6 标记已回填） | 删除 `app/db/session.py` 里作用于**生产 engine** 的 `create_all()` / `drop_all()`（两者全仓无调用者，且 `drop_all()` 一次即可清空真实库的表）。改为 `create_all_for_test(engine)`：engine 由调用方显式传入，传入配置指向的那个 engine 时直接抛 `RuntimeError`，让误用立刻失败而非静默生效。测试夹具改用该入口；测试见 `tests/test_core.py::TestSchemaChangeGuard` |
| 26 | C-12 / C-24 | 2026-11-29 | ✅ 文档口径已修正（§6 标记已回填） | **修正一处事实错误**：原表述称导出依赖 `weasyprint`，但 per_doc 的 PDF 导出**从不用 weasyprint** —— `app/` 下零引用，`requirements.txt` 也未声明该依赖，实际链路是 `xhtml2pdf` + `reportlab`。已删除 `config.weasyprint_bin` 残留字段，§6 与 §5.4 的 5 处表述同步修正。同时把 `PER_DOC_EXPORT_FONT` 的口径改为「`md_options.export_font` 是运行期权威源，环境变量仅作首次建库的默认值」（与 A-9 的实现对齐） |

**C 类小结**：25 条中 **3 条（实为 4 个编号）**现在做了 —— 1 条加代码兜底（C-1）、
1 条代码层收口（C-2）、2 条修正文档失实（C-12 / C-24）。
其余 **22 条确属部署期动作**：它们依赖镜像构建、反向代理配置、字体文件安装、
数据库实例等**当前工作环境不存在的外部条件**，提前处理既无法验证也没有意义。
统计口径经脚本复核为 **142 条已闭环 / 25 条未闭环**。

| 序号 | 清单编号 | 日期 | 处理结果 | 涉及文件 / 说明 |
|---|---|---|---|---|
| 27 | E-1 | 2026-11-30 | ✅ 已完成（§6 标记已回填） | `start.sh` 的进程清理重写：清理锚点由「MSYS PID」改为「**端口**」——`netstat -ano` 精确匹配 LISTENING 行反查 **Windows PID** → `taskkill /F /T`；新增 `msys_to_windows_pid()`（`ps -W` 的 WINPID 列）做 PID 空间映射；`child_pids()` 放弃不存在的 `pgrep` 改用 `ps -W`；`taskkill_tree()` 不再静默吞错误；新增退出前 `verify_ports_released()` 端口释放校验（只校验本次实际启动的端口）。实测：SIGTERM 后 5173 / 8281 均释放；孤儿监听进程专项测试通过。详见 §6 R2 |

---

## 6. 模块完成记录

> 每完成一个模块追加一条。格式：模块号、日期、完成内容、**与设计的偏差**、遗留待办。

（暂无记录，开发开始后按模块逐条追加。）


### B1 基础设施（2026-11-24）

**完成内容**

| 文件 | 职责 |
|---|---|
| `app/core/config.py` | `Settings`（`PER_DOC_` 前缀，`.env` 加载）、CSV 列表解析、前缀规范化、`database_url` / `sqlite_path` / `upload_path` 派生属性 |
| `app/core/exceptions.py` | `AppError` 基类 + 9 个子类，统一 `code`/`message`/`detail`/`http_status` |
| `app/core/security.py` | Argon2id 哈希、密码校验、会话签名（itsdangerous）、CSRF Token、登录失败锁定器 `LoginAttemptLimiter` |
| `app/core/legacy_password.py` | 存量密码兼容校验（三段 SHA 拉伸算法） |
| `app/core/deps.py` | `get_db` / `read_session` / `read_csrf_token` / `verify_csrf` / `issue_csrf_token` |
| `app/core/logging.py` | 根 logger 与 uvicorn 日志格式统一 |
| `app/db/base.py` | `Base`（DeclarativeBase）+ 命名约定 `MetaData` |
| `app/db/session.py` | `build_engine`、`engine`、`SessionLocal`、`session_scope`、`create_all` |
| `app/main.py` | FastAPI 实例、CORS、4 个全局异常处理器、`/api/health` |
| `tests/` | 43 条用例，覆盖配置、异常、安全、依赖注入、engine、异常响应 |

**与设计的偏差**

1. **存量密码算法与初始设计描述不符**：实际存量哈希并非 MD5，而是自定义的 SHA-512/SHA-256/SHA-224 三段拉伸方案，格式为 `salt_secret$interation$hash$salt`。已按真实实现移植到 `app/core/legacy_password.py`，供 B4 首登升级 Argon2id 使用；MD5 兼容代码已删除。
2. **`app/db/fts.py` 未创建**：目录设计含 `db/fts.py`，但 FTS5 同步触发器依赖 `md_documents` 表结构（属 B2），按「不夹带其他模块功能」原则推迟到 B10。
3. **Python 版本**：本机可用解释器为 3.10.9（未装 3.12），代码按 3.12 语法规范编写并兼容 3.10 运行；`pyproject.toml` 仍声明 `requires-python = ">=3.12"`。
4. **`current_user` 依赖未实现**：`app/core/deps.py` 仅预留装配位置，`current_user` / `current_user_optional` 依赖 `app.models.Member`，属 B4 产物。

**遗留待办**

- B2：`models/` 7 张表 + Alembic 初始迁移，`create_all` 需替换为 `alembic upgrade head` → **已在 B2 完成**（`scripts/init_db.py` 走 `alembic upgrade head`）
- B4：登录失败锁定器接入 `auth_service`，存量密码首登升级 Argon2id → **已在 B4 完成**（`LoginAttemptLimiter` 已接入登录流程，`core/legacy_password.py` 处理存量哈希并在首登时升级为 Argon2id）
- B4：`current_user` / `current_user_optional` 依赖实现 → **已在 B4 完成**
- 部署：`PER_DOC_SECRET_KEY` 必须替换为随机长字符串 → **已加代码兜底**（2026-11-29 §5.4 C-1：`app/core/config.py` 的 `warn_insecure_defaults()` 在启动时检测占位值并打告警日志；部署方仍须替换，代码只能提醒不能代劳）

### B2 数据层（2026-11-24）

**完成内容**

| 文件 | 职责 |
|---|---|
| `app/models/member.py` | `md_members` 用户表 |
| `app/models/space.py` | `md_spaces` 文档库表 |
| `app/models/document.py` | `md_documents` 文档表 |
| `app/models/history.py` | `md_document_history` 历史版本表 |
| `app/models/attachment.py` | `md_attachments` 附件表 |
| `app/models/option.py` | `md_options` 系统配置表 |
| `app/models/log.py` | `md_logs` 操作日志表 |
| `app/db/base.py` | 新增 `table_name()`，按 `settings.db_prefix` 拼表名 |
| `app/migrations/env.py` | Alembic 环境：连接串取自 settings，`render_as_batch=True` 支持 SQLite |
| `app/migrations/versions/0001_create_initial_tables.py` | 初始迁移（revision `0001`），`downgrade()` 完整可回滚 |
| `scripts/init_db.py` | 建库（`alembic upgrade head`）+ 创建管理员 + 写默认配置项 |
| `tests/test_models.py` | 30 条：表清单、约束、默认值、级联、外键、server_default |
| `tests/test_migrations.py` | 6 条：真实执行 upgrade/downgrade/重复升级/裸 SQL 插入 |

**关键决策**

1. **表名走 `table_name()` 工厂**：模型层不写死 `md_` 字面量，改 `db_prefix` 即整体切换，测试中已加断言守护。
2. **所有列带 `server_default`**：裸 SQL 插入也能落默认值，不依赖 ORM 层 Python 侧 `default=`。
3. **外键级联策略**：`md_document_history.document_id` 与 `md_attachments.document_id` 用 `ondelete="CASCADE"`；`md_documents.space_id` 不级联（避免误删整库文档），删除逻辑由 B7 service 显式控制。
4. **`md_spaces` 不设 `doc_count` 缓存字段**：改为实时统计，避免缓存与实际不一致。
5. **`md_options` 用 `option_key/option_value`**：原 `option_name/option_value/option_title/remark` 精简为 KV 形态。

**与设计的偏差**

1. **表名与初始设计不一致**：初版沿用存量系统的 `md_books` / `md_attachment` 表名，per_doc 采用语义化新名 `md_spaces` / `md_attachments`，存量迁移时在 B14 做字段映射。
2. **迁移目录位置**：初版写 `backend/migrations/`，本文档 §7 写 `backend/app/migrations/`。按 ARCHITECTURE §7（唯一事实来源）落在 `app/migrations/`，`alembic.ini` 的 `script_location` 已同步。
3. **`alembic.ini` 内容精简**：连接串不再硬编码，改由 `app/migrations/env.py` 从 `settings` 注入；同时因 Windows 默认 GBK 编码无法解析中文注释，`alembic.ini` 注释改为英文。
4. **配置与 engine 改为惰性解析**（B1 遗留项一并修复）：`settings` 改为 `_SettingsProxy` 惰性代理，`engine` / `SessionLocal` 改为惰性构建。原因是模块导入期固定配置导致测试改环境变量不生效，测试曾误写开发库。现已用 `conftest.py` 的 autouse 夹具隔离，验证测试运行后不再产生 `data/` 目录。
5. **`db/fts.py` 仍未创建**：等 B10。
6. **`md_options` 未建索引**：`option_key` 已 unique，查询走唯一索引，无需额外索引。

**遗留待办**

- B3：`plugins/base.py` + `plugins/registry.py` 骨架 → **已在 B3 完成**
- B7：文档删除时需在 service 层显式递归清理子节点与历史版本（当前依赖数据库级联仅覆盖直接子表） → **已在 B7 完成**（`tree_service.collect_descendant_ids` 递归收集并统一删除）
- B10：FTS5 虚表与同步触发器（`db/fts.py`） → **已在 B10 完成**
- ~~B14：存量迁移脚本需做 `md_books` → `md_spaces`、`md_attachment` → `md_attachments` 的表名与字段映射~~ → **已在 B14 完成**
- 部署：生产环境应执行 `alembic upgrade head`，禁止使用 `create_all()` → **已在代码层收口**（2026-11-29 §5.4 C-2：删除 `app/db/session.py` 里作用于生产 engine 的 `create_all()` / `drop_all()`，改为 `create_all_for_test(engine)`；传入配置指向的 engine 时直接抛 `RuntimeError`，误用不再静默生效）

### B3 插件骨架（2026-11-24）

**完成内容**

| 文件 | 职责 |
|---|---|
| `app/plugins/base.py` | 7 个 Protocol + `PluginMeta`，唯一契约来源 |
| `app/plugins/registry.py` | 7 个插槽的注册/查询函数，`registry_snapshot()` 自检视图 |
| `app/plugins/__init__.py` | `register_all()` 唯一注册入口 |
| `app/plugins/{parser,indexer,agent,tool,renderer,exporter,storage}/__init__.py` | 7 个插槽目录，声明实现约定 |
| `app/main.py` | 启动时调用 `register_all()`；新增 `GET /api/plugins` |
| `tests/test_plugins.py` | 53 条：Protocol 契约、鸭子类型、注册表读写、无空壳、无反向 import |

**Protocol 契约**

| Protocol | 必须实现的方法 |
|---|---|
| `DocumentParser` | `meta` / `supported_extensions()` / `parse()` |
| `VectorIndexer` | `meta` / `index()` / `remove()` / `search()` |
| `DocumentAgent` | `meta` / `chat()` |
| `AgentTool` | `meta` / `name()` / `parameters()` / `execute()` |
| `MarkdownRenderer` | `meta` / `render()` |
| `DocumentExporter` | `meta` / `supported_formats()` / `export()` |
| `StorageBackend` | `meta` / `save()` / `read()` / `delete()` / `exists()` |

**关键决策**

1. **严格按规则 §13.6 只留接口**：未实现的插槽不写任何空壳类，`base.py` 内除 7 个 Protocol 与 `PluginMeta` 外无具体类（测试用例 `test_no_builtin_plugin_classes` 守护）。
2. **注册表提供按能力查询的便捷函数**：`get_parser_by_extension()` / `get_exporter_by_format()` / `get_default_renderer()` / `get_default_storage()`，让 service 侧不必知道插件名约定。
3. **实例化失败不冒泡**：`_instantiate()` 捕获构造异常并记日志返回 `None`，避免坏插件导致整个应用启动失败。
4. **`PluginMeta` 用 frozen dataclass**：插件元信息不可变，防止运行时被篡改影响调度。
5. **`register_all()` 目前是空实现**：这是**唯一注册入口**，各插件实现落位后在此逐个注册，保证「新增插件时主流程零改动」。

**与设计的偏差**

1. **§4.1 插槽状态表修正**：原表把渲染器 / 导出器 / 存储后端标为「✅ 基础实现」，但代码中并不存在这些实现。已按实际进度改为「⬜ 仅接口」并标注落位模块（B8 / B12 / B11）。
2. **`PluginMeta` 增加 `capabilities` 字段**：原设计只有 name / version / description，扩展一个能力标签元组，便于后续按能力筛选插件（如「支持 OCR 的解析器」）。
3. **新增 `GET /api/plugins` 接口**：设计文档未提及，但后台管理页（B13）需要展示插件状态；该接口只读，不影响核心流程。

**遗留待办**

- B8：实现 `MarkdownRenderer`（markdown-it-py），在 `register_all()` 注册 → **已在 B8 完成**
- ~~B11：实现 `StorageBackend`（本地文件系统），文件名随机化防路径穿越~~ → **已在 B11 完成**
- B12：实现 `DocumentExporter`（PDF） → **已在 B12 完成**
- B3 后续：解析器 / 索引器 / 智能体 / 工具按需实现，每个实现单独成模块并配单测 → **保留**：这三类插槽目前无实际使用方，属「按需扩展」的设计预留，非遗留缺口

### B4 认证模块（2026-11-24）

**完成内容**

| 文件 | 职责 |
|---|---|
| `app/core/session.py` | 会话负载构造、Cookie 签发与清除（HTTP 语义，不含业务规则） |
| `app/core/identity.py` | 账号 / 邮箱 / 密码强度格式校验（纯函数，无状态） |
| `app/core/deps.py` | 补齐 `current_user` / `current_user_optional` / `require_csrf` / `require_csrf_if_present` |
| `app/core/security.py` | 修复 `LoginAttemptLimiter` 的失败计数丢失 bug（B1 遗留） |
| `app/schemas/auth.py` | `LoginRequest` / `RegisterRequest` / `PasswordChangeRequest` / `MemberOut` / `LoginResponse` / `CsrfResponse` |
| `app/services/auth_service.py` | 认证业务核心：登录校验、锁定策略、存量密码升级、注册、改密 |
| `app/api/auth.py` | 6 个认证接口 |
| `app/api/router.py` | 业务路由统一挂载入口（新建） |
| `app/main.py` | 挂载 `api_router`；校验错误响应做 JSON 安全化 |
| `tests/test_auth_service.py` | 43 条：格式规则、登录、锁定、存量密码升级、注册、改密 |
| `tests/test_auth_api.py` | 21 条：6 个接口的契约测试 |

**接口清单**

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| POST | `/api/auth/login` | 登录，写入会话 Cookie，返回用户与 CSRF Token | 公开 |
| POST | `/api/auth/logout` | 登出，清除会话 Cookie | 会话有效时需 CSRF |
| GET | `/api/auth/me` | 当前登录用户信息 | 登录 |
| POST | `/api/auth/register` | 注册（受 `allow_register` 控制） | CSRF |
| PUT | `/api/auth/password` | 修改当前用户密码 | 登录 + CSRF |
| GET | `/api/auth/csrf` | 下发 CSRF Token | 公开 |

**关键决策**

1. **会话负载自带 CSRF Token**：`{"member_id", "csrf_token", "login_at"}` 一并签名进 Cookie，写操作只需回传请求头中的 Token，比服务端存储更简单且天然随会话失效。
2. **CSRF Token 存会话而非独立 Cookie**：避免「双提交 Cookie」需要前端额外维护第二个 Cookie 的复杂度；前端从 `/api/auth/csrf` 取一次并缓存即可。
3. **`require_csrf` 与 `require_csrf_if_present` 分离**：登出必须幂等（会话已失效也应放行），但会话有效时仍要校验 CSRF，防止被跨站请求强制登出。
4. **账号不存在与密码错误返回同一提示**：不暴露账号是否注册，降低账号枚举风险。
5. **存量密码升级在「校验通过的那一刻」完成**：哈希不可逆，明文只在认证成功的那一次调用中可得，由 `authenticate` 透传给 `_upgrade_password_hash`，不落库、不入日志。
6. **账号格式在 Pydantic 层就拒绝**：`LoginRequest` / `RegisterRequest` 的 `field_validator` 直接拦下非法账号，避免无谓的数据库查询。
7. **`core/identity.py` 独立成文件**：账号 / 邮箱 / 密码规则被 schema 与 service 同时使用，抽出来避免正则散落（规则：公共逻辑只维护一份）。
8. **时间戳统一由数据库 `func.now()` 产生**：`last_login_time` 用 `update().values(func.now())` 而非 Python 侧 `datetime.now()`，避免与 `create_time` 的时区口径不一致。

**与设计的偏差**

1. **接口路径去掉了「找回密码」**：初版接口清单列了 `POST /api/auth/password/reset` 与 `/reset/confirm`，但项目边界未包含邮件找回，且规则禁止引入 SMTP 相关功能。本模块未实现，B4 状态标 ✅ 时在此显式声明为「有意不做」，后续如需支持应作为独立模块立项。
2. **注册要求 CSRF Token**：方案未明确注册接口的 CSRF 要求。本实现要求前端先调 `/api/auth/csrf` 取 Token，理由是注册会创建账号，属于写操作，不应可被跨站触发。
3. **登出接口在会话有效时也要求 CSRF**：方案未细化。此举是为了防止「跨站强制登出」，代价是前端登出前必须确保已缓存 Token。
4. **`session_max_age` 与 `remember` 的关系**：方案只说 7 天有效期，未提「记住我」。本实现中 `remember=False` 写会话 Cookie（浏览器关闭即失效），`remember=True` 写持久化 Cookie（7 天）。
5. **`/api/auth/me` 返回 `MemberOut` 而非包裹对象**：方案登录接口写的是 `{ user: {...} }`，故登录响应沿用 `LoginResponse` 包裹；`/me` 单资源直接返回对象，与「成功直接返回数据对象」的通用约定一致。

**遗留待办**

- B5：`/api/spaces` 列表需区分「登录用户全部 + 公开库」，可直接复用 `current_user_optional` → **已在 B5 完成**
- B7：文档删除时需在 service 层显式递归清理子节点与历史版本 → **已在 B7 完成**
- B13：后台管理页需要用户列表、启用/禁用、重置密码接口，届时在 `api/admin.py` 复用 `auth_service` 的密码哈希能力 → **已在 B13 完成**
- 部署：`PER_DOC_SECRET_KEY` 必须替换为随机长字符串（→ **已加代码兜底**，见 §5.4 C-1）；`PER_DOC_SESSION_COOKIE_SECURE=true` 仅在 HTTPS 下开启
- 部署：`PER_DOC_ALLOW_REGISTER=false` 可关闭公开注册

### B5 文档库模块（2026-11-24）

**完成内容**

| 文件 | 职责 |
|---|---|
| `app/utils/identifier.py` | `identify` 生成与校验（文档库 / 文档两套正则） |
| `app/core/session.py` | 新增访问凭据 Cookie 的签发 / 清除 / 解析 |
| `app/core/security.py` | `sign_session` / `unsign_session` 支持自定义 salt |
| `app/core/config.py` | 新增 `access_cookie_name` 配置项 |
| `app/schemas/space.py` | `SpaceCreate` / `SpaceUpdate` / `SpaceOut` / `SpaceBrief` / `SpaceListOut` / `AccessCheckOut` / `AccessSubmit` |
| `app/services/space_service.py` | 文档库 CRUD、可见性判定、访问密码校验、级联清理 |
| `app/api/spaces.py` | 7 个文档库接口 |
| `app/api/router.py` | 挂载 `spaces.router` |
| `tests/test_space_service.py` | 63 条：标识规则、增删改查、可见性、访问密码 |
| `tests/test_spaces_api.py` | 28 条：7 个接口的契约与权限 |

**接口清单**

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| GET | `/api/spaces` | 文档库列表（支持 `group_name` / `keyword` 过滤） | 公开（按可见性过滤） |
| POST | `/api/spaces` | 创建文档库 | 登录 + CSRF |
| GET | `/api/spaces/{key}` | 文档库详情 | 公开（私有库需授权） |
| PUT | `/api/spaces/{key}` | 更新文档库 | 创建者 + CSRF |
| DELETE | `/api/spaces/{key}` | 删除文档库（含全部文档） | 创建者 + CSRF |
| GET | `/api/spaces/{key}/access` | 查询访问授权状态 | 公开 |
| POST | `/api/spaces/{key}/access` | 提交访问密码 | 公开 |

**关键决策**

1. **建库时自动创建根节点 + 空白文档**：建库时插入一篇名为「空白文档」的根节点，后续文档挂在根节点下，保证每个库一上来就有可编辑的入口。
2. **`identify` 未填时从名称自动推导**：`suggest_identify()` 把名称转成小写短横线形式；纯中文名无法转出 ASCII 前缀，退化为「前缀 + 随机后缀」保证唯一。
3. **访问密码用独立 Cookie + 独立 salt**：私有库的授权写在 `per_doc_access` Cookie 里，用 `per_doc.access` salt 签名，与会话令牌（`per_doc.session` salt）互不可冒用；一个 Cookie 记录已授权的多个库 id，避免每个库各发一个 Cookie。
4. **私有库切换状态时的密码策略**：公开 → 私有必须提供密码；私有 → 公开会**清除**已存的密码哈希，避免残留凭据。
5. **公开库忽略访问密码**：创建公开库时即使传了 `access_password` 也不落库，避免留下「公开库其实有密码」的困惑状态。
6. **登录态校验前置到查库之前**：`PUT` / `DELETE` 先校验登录再查文档库，否则未登录者可通过 404 / 403 的差异探测文档库是否存在。
7. **`doc_count` 实时统计**：按 B2 决策不设缓存字段，列表每次实时 `count`，保证与实际一致。
8. **删除时显式清理文档**：`md_documents.space_id` 按 B2 决策不级联，`delete_space` 显式 `DELETE` 文档；历史版本与附件在表上已配 `ondelete="CASCADE"`，随文档一并清理。

**与设计的偏差**

1. **`GET /api/spaces/{key}/tree` 未在本模块实现**：该接口属于 B6 文档树模块，按「不夹带其他模块功能」原则推迟。B5 只负责库本身的 CRUD。
2. **未实现「复制文档库」**：递归复制文档与附件的能力初版未列入接口清单，故本模块不做。
3. **未实现「导入 zip / docx 文档库」**：涉及 zip / docx 解析依赖，初版未列入接口清单，留待后续按需立项。
4. **删除权限收紧为「仅创建者」**：初版只写「登录用户可读写全部文档库」，未区分创建者。本实现收紧为仅创建者可改删，理由是 per_doc 没有团队协作，删除是不可逆操作，应保守。若需放开为「任意登录用户可删」，改 `space_service._require_owner` 一处即可。
5. **列表接口新增 `group_name` / `keyword` 查询参数**：方案只写了「文档库列表（登录用户全部 + 公开库）」，未定义过滤参数。原型页有「分类分组」区块，故补上这两个过滤维度。
6. **`SpaceOut` 新增 `is_owner` 字段**：前端需要区分「我的库」与「他人公开库」以决定是否显示编辑入口，该字段由后端计算而非前端比对。

**遗留待办**

- B6：实现 `GET /api/spaces/{key}/tree`，复用 B5 的 `require_space` 与可见性判定 → **已在 B6 完成**
- B7：文档删除时需在 service 层显式递归清理子节点与历史版本 → **已在 B7 完成**
- B11：附件存储目录按 `space.identify` 分目录（`uploads/{identify}` 约定），B11 实现 `StorageBackend` 时对齐 → **已在 B11 完成**（落盘路径为 `uploads/{identify}/{随机名}.{ext}`）
- B13：后台管理页的文档库列表与删除操作可复用本模块的 service → **已在 B13 完成**（`api/admin.py` 复用 `space_service`）
- 部署：`PER_DOC_ACCESS_COOKIE_NAME` 可自定义访问凭据 Cookie 名（默认 `per_doc_access`）

### B6 文档树模块（2026-11-24）

**完成内容**

| 文件 | 职责 |
|---|---|
| `app/services/tree_service.py` | 树构建、排序值分配、同级重排、节点移动与环校验 |
| `app/schemas/tree.py` | `TreeNodeOut` / `TreeSpaceOut` / `SpaceTreeOut` 数据契约 |
| `app/api/tree.py` | `GET /api/spaces/{key}/tree` 接口 |
| `app/api/router.py` | 挂载 `tree.router` |
| `tests/test_tree_service.py` | 25 条：树构建、排序分配、节点移动 |
| `tests/test_tree_api.py` | 7 条：接口契约与权限 |

**接口清单**

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| GET | `/api/spaces/{key}/tree` | 读取文档树（递归结构） | 公开（私有库需授权） |

**关键决策**

1. **服务端拼树，不返回扁平列表**：常见做法是返回扁平节点列表交给前端树组件自行拼装，per_doc 直接在 `build_tree` 中按 `parent_id` 递归嵌套，前端只负责渲染与拖拽，减少前端拼树逻辑与不一致风险。
2. **一次查询拉全量节点**：先 `list_documents` 拉取该库全部节点并建立 `document_id → 节点` 索引，再统一挂载父子关系，避免 N+1 查询。
3. **脏数据降级而非丢弃**：父节点不存在的节点降级为顶层节点，保证「孤儿节点」不会连带丢失其子树之外的同级数据；`is_dir` 由是否有子节点推导，不依赖 `is_open`。
4. **排序值取同级最大值 + 1**：初版取「同级已有节点数 + 1」，在同级 `order_sort` 被外部批量改写后可能产生重复值；本模块改为取 `max(order_sort) + 1`，保证唯一。
5. **移动时先重排旧父级再改父级**：必须先按旧父级重排（排除正在移动的节点）再修改 `parent_id`，否则同一 Session 内查询条件会因父级已变更而漏掉旧父级下的其它节点，导致排序值错乱（已在自测中捕获并修复）。
6. **环校验沿 `parent_id` 向上回溯**：禁止把节点挂到自身、自身子节点或更深后代之下，并带环检测防止脏数据导致的死循环。
7. **service 层返回内部 dataclass 而非 Pydantic schema**：service 不产出响应契约，`TreeNode` → `TreeNodeOut` 的转换在 api 层完成，保持「api 组装响应」的分层约定。

**与设计的偏差**

1. **节点移动的 HTTP 接口推迟到 B7**：初版把 `POST /api/spaces/{key}/documents/{id}/move` 列在文档路由下，属 B7 范围。本模块只交付 `GET .../tree`，但把移动与排序维护的完整逻辑（`move_document` / `reorder_siblings` / `validate_move`）实现在 `tree_service` 中并配齐单测，B7 直接调用即可，不重复实现。
2. **未实现 `is_open` 的语义改写**：`is_open` 取 0 收起 / 1 展开 / 2 空目录。本模块按原值透传给前端，不在读取路径上推断展开状态——展开状态是用户偏好，应由显式写操作（B7）变更，读路径隐式改写会导致「读一次就展开」的意外行为。
3. **未实现 `DocumentTree` 的 `state` / `a_attr` 字段**：这两个字段服务于前端树组件的选中态与展开态，per_doc 前端用 Vue 组件自行管理选中态，无需服务端下发。
4. **`total` 字段为新增**：初版接口示例没有总数，但前端分页与空状态判断需要文档总数，故在响应中补上（实时统计，与 B5 的 `doc_count` 口径一致）。

**遗留待办**

- ~~B7：`POST /api/spaces/{key}/documents/{id}/move` 接口需调用 `tree_service.move_document`，写操作要加 CSRF 校验~~ → **已在 B7 完成**
- ~~B7：新建文档时用 `tree_service.next_order_sort` 分配 `order_sort`，不要另写一套计数逻辑~~ → **已在 B7 完成**
- ~~B7：文档删除时需在 service 层显式递归清理子节点与历史版本，并调用 `reorder_siblings` 消除旧父级下的排序空洞~~ → **已在 B7 完成**
- ~~B7：`is_open` 的展开/收起需要独立的写接口（当前无入口）~~ → **已在 B7 完成（`POST .../open`）**
- B8：渲染模块落地后，`Document.content` 的 HTML 内容不影响树结构，本模块无需改动 → **已在 B8 完成**（内容不参与树结构计算）

### B7 文档模块（2026-11-24）

**完成内容**

| 文件 | 职责 |
|---|---|
| `app/schemas/document.py` | `DocumentCreate` / `DocumentUpdate` / `DocumentMove` 请求体，`DocumentOut` 响应体 |
| `app/services/document_service.py` | 文档 CRUD、乐观锁版本校验、递归删除、移动复用、展开状态 |
| `app/api/documents.py` | 7 个文档接口 |
| `app/api/router.py` | 挂载 `documents.router` |
| `app/services/tree_service.py` | 新增 `resolve_root_parent_id` / `collect_descendant_ids`（树结构操作归位到树服务） |
| `tests/test_document_service.py` | 25 条：新建、更新与乐观锁、删除与级联、移动、展开状态、列表 |
| `tests/test_documents_api.py` | 26 条：7 个接口的契约与权限 |
| `tests/test_tree_service.py` | 新增 4 条：`resolve_root_parent_id` / `collect_descendant_ids` |

**接口清单**

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| POST | `/api/spaces/{key}/documents` | 新建文档节点 | 登录 + CSRF |
| GET | `/api/spaces/{key}/documents` | 文档列表（可按 `parent_id` 过滤） | 公开（私有库需授权） |
| GET | `/api/spaces/{key}/documents/{id}` | 文档详情（含 Markdown 源码） | 公开（私有库需授权） |
| PUT | `/api/spaces/{key}/documents/{id}` | 更新文档内容/名称（乐观锁） | 登录 + CSRF |
| DELETE | `/api/spaces/{key}/documents/{id}` | 删除文档（含全部子节点） | 登录 + CSRF |
| POST | `/api/spaces/{key}/documents/{id}/move` | 移动 / 调整排序 | 登录 + CSRF |
| POST | `/api/spaces/{key}/documents/{id}/open` | 设置展开状态（0/1/2） | 登录 + CSRF |

**关键决策**

1. **乐观锁以 `version` 为唯一依据**：`PUT` 强制要求请求体携带 `version`，服务端比对 `document.version` 不一致即抛 `ConflictError`（HTTP 409），前端据此提示「内容已被其他会话修改，是否加载最新版本？」。成功写入后版本号自增 1。
2. **写入只更新「传了的字段」**：`document_name` / `markdown` / `is_open` 均为可选，未传则保持原值，避免部分更新把其它字段清空。
3. **Markdown 变更时清空 `content`**：`content` 是渲染后的 HTML（由 B8 写入）。Markdown 变了旧的 HTML 即失效，本模块置空而非保留过期内容，避免读到与源码不一致的渲染结果。
4. **删除走「递归收集 + 批量删除」**：数据库层 `md_documents.space_id` 不级联，故用广度优先逐层 `in_()` 批量收集子孙 id（无 N+1），再一次性 `DELETE`。删除后调用 `tree_service.reorder_siblings` 消除旧父级下的排序空洞。
5. **删除后 `expire_all()`**：批量 `DELETE` 绕过了 ORM 身份映射，必须让会话中已删对象失效，否则后续读取会拿到过期对象。
6. **移动逻辑完全复用 `tree_service.move_document`**：换父级、重排旧父级、环校验、越界校验均不重复实现，环校验沿 `parent_id` 向上回溯。
7. **树结构操作归位到 `tree_service`**：根节点定位（`resolve_root_parent_id`）与后代收集（`collect_descendant_ids`）属树结构关注点，放在树服务而非文档服务，保持 `document_service` 职责单一、文件不超 400 行。
8. **展开状态走独立写接口**：`POST .../open` 而非塞进 `PUT`，因为展开/收起是纯粹的 UI 偏好，不需要携带 `version` 参与乐观锁，避免无关的版本冲突。
9. **浏览次数不参与乐观锁**：`view_count` 只在阅读页展示，不参与版本比对，因此纯浏览行为不会触发 409 冲突（浏览计数由阅读页在 B10 之后按需补充，本模块不提供写入口）。
10. **删除保护落在「顶层节点」而非 `identify == "root"`**：根节点是建库时自动创建的顶层节点，判定用 `parent_id == 0` 更准确（不依赖标识字面量），同时也覆盖了存量数据中标识被改名的情形。

**与设计的偏差**

1. **顶层文档默认挂在「库根节点之下」而非 `parent_id = 0`**：B5 建库时会自动创建一个 `identify = "root"` 的顶层节点作为挂载点，方案示例中 `POST .../documents` 的 `parent_id` 为 `1`（即根节点 id）。若把 `parent_id = 0` 直接落库，新文档会与根节点成为兄弟，导致树结构出现两个顶层。本模块因此把 `parent_id = 0` 解释为「挂到库根节点之下」，与方案示例的实际语义一致。移动接口的 `parent_id = 0` 同理。
2. **未实现 `POST .../publish`（重新渲染并发布）**：该接口依赖 Markdown → HTML 渲染能力，属 B8 渲染模块范围，按「不夹带其他模块功能」原则推迟。
3. **未实现历史版本相关接口**（`/history`、`/history/{hid}`、`/restore`、`/compare`）：属 B9 历史版本模块。本模块只在删除文档时随 `ondelete="CASCADE"` 清理历史记录，不提供版本读写接口。
4. **`DELETE` 返回对象而非纯布尔**：初版接口清单只写「删除文档」。本实现返回 `{"success": true, "removed": N}`，`removed` 为本次删除的节点总数（含后代），便于前端提示「已删除 N 个节点」。
5. **`PUT` 的 `version` 为必填而非可选**：方案示例中 `version` 出现在请求体，但未明确必填性。本实现强制必填（`ge=1`），缺失直接 422。这是乐观锁生效的前提，若允许省略则退化为「后写覆盖先写」。
6. **新增 `POST .../open` 接口**：初版接口清单没有展开/收起的入口，B6 的遗留待办中已标注「需要独立的写接口」。本模块补上，取值限定 0/1/2。
7. **新增 `GET .../documents` 列表接口**：初版只列了单文档的 CRUD，没有列表接口。树接口虽能返回全部节点，但那是递归结构；编辑器的「同级列表」「最近文档」等场景需要扁平列表，故补上，并支持 `parent_id` 过滤。
8. **标识冲突提示为 409 而非 400**：文档标识在同一库内重复属资源冲突，按 `ConflictError` 的语义返回 409。

**遗留待办**

- ~~B8：渲染模块落地后，`update_document` 中清空 `content` 的逻辑需改为「调用 registry 取得渲染器并重新渲染」，`POST .../publish` 接口在此基础上实现~~ → **已在 B8 完成**
- ~~B9：历史版本写入（每次保存快照）尚未实现，本模块的 `update_document` 尚未写 `md_document_history`，接入 B9 时需在此处补写快照~~ → **已在 B9 完成**
- ~~B9：`space.history_count`（每文档保留的历史版本数）需在 B9 落库时做裁剪~~ → **已在 B9 完成**
- B10：搜索模块的 FTS 同步触发器依赖 `md_documents.markdown`，本模块只维护 `markdown` 字段本身，无需改动 → **已在 B10 完成**
- B11：附件挂到文档下时用 `md_attachments.document_id` 外键级联，删除文档时附件随之清理 → **已在 B11 完成**（B11 额外处理了物理文件清理与库级附件的显式删除）
- 前端：编辑页保存需提交 `version`，收到 409 时弹「内容已被其他会话修改」提示框（F12） → **已在 F12 完成**
- 前端：拖拽排序需调用 `POST .../move` 接口（F8） → **已在 F8 完成**

### B8 渲染模块（2026-11-25）

**完成内容**

| 文件 | 职责 |
|---|---|
| `app/plugins/renderer/markdown_it_renderer.py` | markdown-it 渲染器实现（锚点 / 任务列表 / 表格 / 代码高亮 / 数学公式 / TOC） |
| `app/services/render_service.py` | 渲染服务：取插件、渲染、写回 `content`、目录提取（不 import 具体实现） |
| `app/api/render.py` | `POST /api/render/preview` 预览渲染接口 |
| `app/api/documents.py` | 新增 `POST .../publish` 重新渲染并发布接口 |
| `app/schemas/document.py` | 新增 `TocItem` / `RenderResultOut` 数据契约 |
| `app/plugins/__init__.py` | `register_all()` 注册 `markdown-it` 渲染器（唯一注册入口，幂等） |
| `app/plugins/registry.py` | 新增 `has_renderer()`，供注册入口做幂等判断 |
| `app/services/document_service.py` | 新建 / 更新文档时同步渲染 `content` |
| `tests/test_markdown_renderer.py` | 36 条：渲染行为、安全、锚点、目录、任务列表、公式、代码块、异常收敛 |
| `tests/test_render_service.py` | 14 条：取插件、空输入、无插件降级、写回与版本策略 |
| `tests/test_render_api.py` | 13 条：预览与发布接口契约、权限、与文档 CRUD 的联动 |
| `tests/test_render_golden.py` | 渲染一致性测试（golden test），基准文件在 `tests/fixtures/golden/` |

**接口清单**

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| POST | `/api/render/preview` | Markdown 预览渲染，返回 HTML 与目录 | 公开（纯计算，不落库） |
| POST | `/api/spaces/{key}/documents/{id}/publish` | 重新渲染并发布文档 | 登录 + CSRF |

**关键决策**

1. **渲染器实现为插件，而非 service 内写死**：B8 落在 `plugins/renderer/` 插槽，`render_service` 只通过 `registry.get_default_renderer()` 取插件，不 import `MarkdownItRenderer`。后续要换渲染引擎（如换 `mistune`、接入 AI 增强渲染）只需注册新插件，核心流程零改动。
2. **关闭 `html` 选项做 XSS 防护**：markdown-it 默认允许原始 HTML 直通，会造成存储型 XSS。渲染器固定 `html=False`，Markdown 中的 `<script>` 被转义为实体；`javascript:` 链接也不会被渲染成可点击链接。安全断言已写进单测与冒烟脚本。
3. **数学公式只输出标记，不在后端跑 KaTeX**：`dollarmath_plugin` 输出 `<span class="math inline">` / `<div class="math block">`，交由前端 KaTeX 排版。后端不引入 KaTeX 运行时依赖，避免 Node 依赖与体积问题。
4. **代码高亮用 Pygments，输出 `language-xxx` class**：后端产出带 `<span class="k">` 的高亮 HTML，同时保留 `language-python` class 供前端换主题；未知语言降级为纯文本，不猜测语法。
5. **高亮开关通过 `env` 传递而非改全局配置**：markdown-it 的 `options` 是实例级共享状态，若按请求改 `options` 会在并发下互相污染。渲染开关经 `env` 传到 `fence` 渲染规则，单次渲染互不影响。
6. **重新发布不递增 `version`**：`version` 是 Markdown 内容的乐观锁依据。重新渲染不改变内容，若递增会让前端持有的版本号失效、引发无谓的 409 冲突。
7. **目录单独提取而非嵌在正文里**：正文 HTML 与目录分开产出（`render` / `render_toc`），阅读页右侧目录可独立渲染与滚动定位，不污染正文语义。
8. **目录锚点 href 用百分号编码**：中文标题的 `href` 用 `urllib.parse.quote` 编码，与 markdown-it 内部链接的处理保持一致，否则浏览器端无法命中正文的中文 `id`。
9. **`register_all()` 做幂等注册**：应用启动与测试夹具都可能调用，用 `registry.has_renderer()` 判断，避免「插件被覆盖」的噪音告警。
10. **预览接口不要求登录**：预览是纯计算不落库，编辑页在未登录态也能预览（只读场景）；但渲染开销由插件内部控制，不作为通用渲染服务暴露。

**与设计的偏差**

1. **未引入 `mdit-py-plugins` 的 `toc` 插件**：方案未指定具体插件，且 `markdown-it-py` 的 `plugins.toc` 在部分版本中不随包分发。目录改由 `anchors_plugin` 生成的 token `id` 自行推导，规则与正文锚点严格一致，且不引入额外依赖。
2. **未做「原项目 20 篇文档 golden test」**：方案 §风险表要求用存量导出的 20 篇文档做一致性比对，但存量数据尚未迁出（B14 迁移脚本未启动），当前以 2 篇自建样例（接口文档 / 常用命令）建立基准。B14 迁移后需补齐 20 篇真实文档的基准文件 → **待办已转入 B14 遗留待办**（迁移已完成，基准文件待补）
3. **渲染结果与原项目（blackfriday）不保证逐字节一致**：原项目用 blackfriday，per_doc 用 markdown-it，HTML 结构、标题 id 生成规则、任务列表样式均有差异。这是刻意选择 —— markdown-it 的 CommonMark 兼容性与插件生态更好；阅读页的样式由前端统一，不依赖具体 HTML 结构。
4. **新增 `POST /api/render/preview` 接口**：方案接口清单只有 `POST .../publish`。编辑页「实时预览」需要服务端渲染以保证与阅读页样式一致（方案 §7.6 要求「预览栏实时渲染，与阅读页样式完全一致」），故补一个不落库的预览接口。
5. **`publish` 接口挂在文档路由而非独立渲染路由**：方案接口清单把它列在 `/api/spaces/{key}/documents/{id}/publish` 下，本实现遵循该路径；预览接口因不属文档域，单列 `/api/render/preview`。
6. **`content` 字段的写入时机提前到创建时**：B7 时 `create_document` 把 `content` 置空、依赖后续发布；B8 落地后创建即渲染，读者打开文档无需等待发布。

**遗留待办**

- ~~B9：`update_document` 仍未写 `md_document_history` 快照，接入 B9 时需在此处补写；快照中的 `content` 可直接复用本次渲染结果~~ → **已在 B9 完成**
- B10：搜索模块的 FTS 触发器依赖 `md_documents.markdown`，渲染不影响该字段，无需改动 → **已在 B10 完成**
- B12：导出模块（PDF）可复用本模块的渲染器插件产出 HTML 作为中间产物，避免重复实现一套 Markdown → HTML → **已在 B12 完成**（`export_service` 复用 registry 中的渲染器插件）
- ~~B14：存量迁移后补齐 20 篇真实文档的 golden 基准文件~~ → **待办已转入 B14 遗留待办**（迁移已完成，基准文件待补）→ **已在 §5.4 A-8 完成**（`scripts/generate_golden.py` 从存量库导出 60 篇真实文档生成 golden 基准，`tests/test_legacy_golden.py` / `tests/test_legacy_retrieval.py` 做回归）
- 前端（F9）：`MarkdownViewer.vue` 直接渲染 `content` 字段的 HTML；`.math.inline` / `.math.block` 需接 KaTeX 自动渲染；`.per-doc-code` 需套用高亮主题样式 → **已在 F9 落地，但方案不同**（前端从 `markdown` 源码自行渲染，不复用后端 `content`，理由见 F9 完成记录）
- 前端（F10）：阅读页右侧目录用 `render_toc` 的结果渲染，滚动定位依赖正文标题的 `id` → **已在 F10 落地，但方案不同**（目录由前端渲染过程顺带收集，与正文 `id` 天然一致；后端 `render_toc` 仅供 PDF 导出使用）
- 部署：`markdown-it-py` / `mdit-py-plugins` / `pygments` 为新增生产依赖，已写入 `requirements.txt`

### B9 历史版本模块（2026-11-25）

**完成内容**

| 文件 | 职责 |
|---|---|
| `app/utils/diff.py` | 行级差异计算（`difflib.SequenceMatcher`），纯函数无依赖 |
| `app/schemas/history.py` | `HistoryBriefOut` / `HistoryOut` / `HistoryListOut` / `DiffLineOut` / `DiffOut` |
| `app/services/history_service.py` | 快照写入、列表、详情、删除、恢复、对比、裁剪 |
| `app/api/history.py` | 5 个历史版本接口 |
| `app/api/router.py` | 挂载 `history.router` |
| `app/services/document_service.py` | 新建文档写首版快照；更新文档在变更前写旧内容快照 |
| `tests/test_diff.py` | 15 条：行级差异算法 |
| `tests/test_history_service.py` | 25 条：快照、列表、删除、恢复、对比、裁剪 |
| `tests/test_history_api.py` | 20 条：5 个接口的契约与权限 |

**接口清单**

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| GET | `/api/spaces/{key}/documents/{id}/history` | 历史版本列表（分页） | 公开（私有库需授权） |
| GET | `/api/spaces/{key}/documents/{id}/history/{hid}` | 历史版本详情 | 公开（私有库需授权） |
| POST | `/api/spaces/{key}/documents/{id}/history/{hid}/restore` | 恢复历史版本 | 登录 + CSRF |
| DELETE | `/api/spaces/{key}/documents/{id}/history/{hid}` | 删除历史版本 | 登录 + CSRF |
| GET | `/api/spaces/{key}/documents/{id}/compare/{hid}` | 版本对比（diff） | 公开（私有库需授权） |

**关键决策**

1. **快照存「变更前」的旧内容**：与存量实现（`mindoc-master`）口径一致 —— 快照是「上一版」，因此恢复某条快照等于回到那次保存之前的状态。
2. **快照与文档变更同事务提交**：`update_document` 先 `write_snapshot` 再改文档，两者一次 `commit()`，避免出现「文档已改、历史未写」的中间态。
3. **只在内容或名称真正变化时写快照**：仅改 `is_open`（展开状态是 UI 偏好）不写快照，否则拖一次树就多一条历史，历史列表会被噪音淹没。
4. **创建文档也写首版快照**（`action = create`）：让「文档刚创建时的空内容」成为可恢复的落点，否则新文档只有一次编辑后就没有任何可回退的版本。
5. **恢复前先给当前内容留快照**（`action = restore`）：恢复动作本身可被再次恢复，不会丢内容。
6. **恢复会递增 `version`**：`version` 是 Markdown 内容的乐观锁依据，恢复是内容变更，若不递增，前端持有的版本号会与内容不一致，后续保存反而会成功覆盖掉恢复结果。
7. **对比基准是 Markdown 源码而非渲染 HTML**：HTML 会随渲染规则变化（换渲染器、加插件），源码才是用户真正编辑的内容，跨版本对比才有意义。
8. **diff 纯函数放 `utils/diff.py`**：不依赖数据库与 HTTP，可独立单测；`difflib` 是标准库，无需新增依赖。
9. **diff 的 `replace` 操作拆成「先删后增」**：与主流 diff 工具的展示顺序一致，前端按行渲染时删除行在上、新增行在下。
10. **裁剪按文档库配置 `md_spaces.history_count`**：`0` 表示不限（默认值），否则只保留最新 N 条，多余的按 `history_id` 从旧到新删。裁剪在每次写快照后立即执行。
11. **`member_id` 与 `modify_at` 语义分离**：`member_id` 是文档作者，`modify_at` 是本次快照的操作者，对应存量实现的同一组字段语义。
12. **列表接口不带正文**：列表只返回摘要字段（操作类型、操作人、时间、版本号），正文走详情接口，避免历史列表传输大文本。

**与设计的偏差**

1. **接口路径与方案清单完全一致**：方案的 5 个路径（`.../history`、`.../history/{hid}`、`.../history/{hid}/restore`、`DELETE .../history/{hid}`、`.../compare/{hid}`）逐字落地，未做改写；`compare` 未挂在 `history/` 子路径下，与原方案保持一致。
2. **未实现「文档版本历史」开关**：存量实现用 `ENABLE_DOCUMENT_HISTORY` 选项全局控制是否记录历史，本实现默认始终记录。理由是 per_doc 的 `md_spaces.history_count = 0` 已能表达「不限条数」，再叠一个全局开关只会增加配置复杂度；若需要「完全关闭记录」，可在 `history_service.write_snapshot` 开头加一个配置判断。
3. **未实现历史分页的前端排序开关**：固定按 `history_id` 倒序（最新在前），不支持按修改人 / 时间排序。
4. **对比接口固定「历史版本 vs 当前内容」**：不支持任意两个历史版本互相比。存量实现也不支持，方案未要求。
5. **恢复时一并恢复 `document_name` 与 `is_open`**：存量实现只恢复 `markdown` / `content` / `is_open`，不恢复名称；本实现把名称也纳入恢复范围，因为快照里存了名称，且「恢复到某个版本」在用户认知上应包含标题。
6. **`restore` 接口返回 `DocumentOut` 而非 `HistoryOut`**：恢复动作的产出是「恢复后的文档」，前端需要新的 `version` 继续编辑，返回文档对象比返回快照更直接。
7. **历史版本详情返回快照的 `content`（渲染 HTML）**：快照创建时文档已有渲染结果，直接落库复用，无需恢复时重新渲染。若渲染规则升级，历史快照的 HTML 仍是旧样式，属已知取舍（存量实现同样如此）。
8. **恢复时重新渲染而非复用快照的 HTML**：文档的 `content` 在恢复后走一遍当前渲染规则，保证阅读页的 HTML 与现行样式一致。代价是恢复会触发一次渲染开销（毫秒级），换来的是不会出现「旧样式正文」。

**遗留待办**

- B10：搜索模块的 FTS 触发器依赖 `md_documents.markdown`，历史模块不写 `md_documents`，无需改动 → **已在 B10 完成**
- B11：附件模块与历史版本无耦合，附件随文档级联清理 → **已在 B11 完成**
- B12：导出模块可复用渲染器插件，与历史模块无耦合 → **已在 B12 完成**
- B13：后台管理页可展示「历史版本总量」，复用 `history_service.list_histories` 的计数逻辑 → **已在 B13 完成**（`AdminStatsOut.history_count`）
- ~~B14：存量 `md_document_history` 迁移时，`version` 字段存的是 Unix 时间戳，与 per_doc 的递增版本号口径不同，迁移脚本需做换算或置 0~~ → **已在 B14 完成**（按时间顺序重编号为 1, 2, 3…）
- 前端（F13）：`HistoryDrawer.vue` 消费本模块 5 个接口；`DiffViewer.vue` 消费 `DiffOut.lines`（`kind` 为 `equal` / `delete` / `insert`） → **已在 F13 完成**（F17 后接口扩为 6 个，新增任意两版本互比）
- 前端（F12）：编辑页保存返回的新 `version` 需同步更新到状态，收到 409 时提示「内容已被其他会话修改，是否加载最新版本？」 → **已在 F12 完成**
- 部署：历史版本会随文档保存持续增长，生产环境建议为文档库设置 `history_count` 上限

### B10 搜索模块（2026-11-25）

**完成内容**

| 文件 | 职责 |
|---|---|
| `app/utils/tokenizer.py` | 中文分词工具：索引侧用 jieba 搜索引擎模式、查询侧用精确模式、MATCH 表达式与 LIKE 模式构造、jieba 缺失时规则切分降级 |
| `app/db/fts.py` | FTS5 基础设施：建表 / 写入 / 删除 / MATCH 查询 / bm25 排序 / FTS5 可用性探测 |
| `app/services/search_service.py` | 索引同步（创建 / 更新 / 删除 / 恢复）、索引重建、检索编排、可见性过滤、分页、摘要片段 |
| `app/schemas/search.py` | `SearchItemOut` / `SearchResultOut` 数据契约 |
| `app/api/search.py` | 搜索接口 |
| `app/api/router.py` | 挂载 `search.router` |
| `app/services/document_service.py` | 新建 / 更新 / 删除文档时同步索引 |
| `app/services/space_service.py` | 删除文档库时清理该库索引 |
| `app/services/history_service.py` | 恢复历史版本时重写索引 |
| `app/migrations/versions/0002_create_fts_index_table.py` | FTS5 索引表迁移（可回滚） |
| `scripts/rebuild_search_index.py` | 索引重建脚本 |
| `tests/test_tokenizer.py` | 38 条：切词、停用词、MATCH / LIKE 表达式、降级 |
| `tests/test_search_service.py` | 29 条：索引同步、重建、检索、过滤、分页 |
| `tests/test_search_api.py` | 29 条：接口契约、可见性、索引联动、分页 |
| `tests/test_migrations.py` | 新增 2 条：FTS 表创建与回滚 |

**接口清单**

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| GET | `/api/search?q=&space=&page=&page_size=` | 全局搜索（`space` 可限定库范围） | 公开（按可见性过滤） |

**关键决策**

1. **中文必须预分词，这是 FTS5 能用的前提**：FTS5 的 `unicode61` 分词器把连续汉字视为**一个** token（实测 `用户登录流程` 无法被 `用户` 命中）。因此写入前用 jieba 切词、以空格连接后存储，查询时用同一套切词逻辑生成 MATCH 表达式。两端口径必须一致，否则索引形同虚设。
2. **索引侧用搜索引擎模式、查询侧用精确模式**：索引用 `cut_for_search` 会额外产出子词（「管理系统」→ 管理 / 系统），使「搜系统也能命中管理系统」生效；查询用 `cut` 只取完整词，保证「文档含查询词」必然「索引含查询 token」，不漏召回。索引 token 集是查询 token 集的**超集**，这是检索正确性的形式化保证（已写成单测断言）。
3. **保留单个汉字 token**：jieba 常把「旧内容」切成 `['旧', '内容']`。若丢弃单字「旧」，查询「旧内容」会退化成「内容」，从而误命中只含「内容」的文档。保留单字后，AND 语义要求文档同时含「旧」与「内容」，误召回随之消失（已在自测中捕获并修正）。
4. **多词查询用 AND，不用 OR 兜底**：OR 会让「旧内容」命中只含「内容」的文档，召回过宽产生的误报比漏召回更影响可用性。AND 无命中时退回 **LIKE 模糊匹配**（口径与存量实现一致：关键词中的空格替换为 `%`）。
5. **索引是派生数据，失败不阻断主流程**：索引写入 / 删除失败只记日志，不影响文档的增删改。索引丢失或与正文不一致时，`ensure_index` 会自动做全量重建。迁移存量数据后也可用 `scripts/rebuild_search_index.py` 重建。
6. **索引同步挂在文档生命周期的四处**：新建（`create_document`）、更新（`update_document`）、删除（`delete_document`）、恢复历史版本（`restore_history`）。删除文档库时按 `space_id` 批量清理。
7. **可见性过滤在 service 层用 `space_id` 白名单**：先把「当前请求者可见的文档库 id 集合」算出来，再作为 FTS 查询的过滤条件（`space_id` 标为 `UNINDEXED` 列，不参与打分）。游客搜不到私有库内容，授权后立即可搜。
8. **标题与正文分列存储，bm25 给予标题更高权重**（标题 10.0 / 正文 5.0）：标题更能代表文档主题，命中标题的文档应排在前面。
9. **FTS5 可用性按方言缓存探测**：某些 SQLite 编译未包含 FTS5，建表会直接报错。探测方式为「建一张临时虚表再删除」，比查 `pragma_compile_options` 可靠。不可用时整体降级为 LIKE 方案，不影响功能可用性。
10. **摘要片段由 service 层从 Markdown 源码截取**：不额外做高亮标记，前端按纯文本渲染即可，避免在前端再实现一套高亮规则。
11. **FTS 表不建外键**：SQLite 虚拟表不支持外键指向，索引清理只能由 service 层显式完成 —— 这也是把索引定义为「派生数据」的原因。

**与设计的偏差**

1. **未实现 `scope=all` 与 `scope=space` 两个独立接口**：方案 §接口清单列了 `GET /api/search?q=&scope=all` 与 `GET /api/search?q=&space={key}` 两条路径。本实现合并为**一个**接口，用 `space` 参数是否传值来区分范围（传 `space` 为库内搜索，不传为全局搜索），响应体的 `scope` 字段回显实际范围。原因：两条路径的检索逻辑完全相同，拆开只是重复代码；前端也只需一个调用点。
2. **未实现「限定可见性」的 `scope` 枚举值 `all`**：响应体中 `scope` 取值为 `all` / `space`，语义与方案一致，但方案里的 `scope=all` 参数在实现中体现为「不传 `space`」，未保留同名查询参数。
3. **FTS5 索引表由 Alembic 迁移创建，而非 ORM 模型**：FTS5 是虚拟表，无法用 SQLAlchemy 的 `Table` 映射，因此 `app/models/` 下**没有**对应的模型类。迁移脚本 `0002` 用原生 SQL 建表，表名跟随 `settings.db_prefix`。
4. **未实现「搜索历史」「搜索建议」「拼写纠错」**：方案未要求，存量实现也没有。这些属于搜索增强能力，需独立立项。
5. **未实现文档库级别的搜索范围隔离配置**：当前全局搜索覆盖「当前请求者可见的全部文档库」，与存量实现的「按成员过滤」口径不同 —— per_doc 没有团队隔离概念，可见性判定已由 `space_service` 统一承担，不重复实现。
6. **分页参数命名为 `page` / `page_size`**（存量实现用的是 `pageIndex` / `pageSize`）：per_doc 的其余接口（B9 历史列表）已统一使用 `page` / `page_size`，此处保持一致。
7. **`jieba` 为新增生产依赖**：已写入 `requirements.txt`。`jieba` 缺失时自动降级为规则切分（中文双字、英文整词），功能不中断但召回质量下降。
8. **未做「100 条真实查询的检索效果评测」**：方案 §风险表要求「准备 100 条真实查询做对比评测」。存量数据尚未迁出（B14 未启动），当前以单测 + 冒烟脚本覆盖检索行为，评测需等 B14 完成后补齐 → **已在 B14 完成**（`scripts/evaluate_search.py`，召回率 99.65%）

**遗留待办**

- ~~B14：存量数据迁移后需执行 `scripts/rebuild_search_index.py` 建立索引（迁移脚本也可直接调用 `search_service.rebuild_index`）~~ → **已在 B14 完成**（迁移脚本默认自动重建，失败时报告给出警告）
- B13：后台管理页可展示「索引条目数 / 索引重建」入口，复用 `search_service.rebuild_index` → **已在 B13 完成**（`POST /api/admin/search-index/rebuild`）
- ~~B14：存量 `md_documents` 迁移时需把 `release` 字段的内容并入 `markdown`，否则这部分内容不会被索引（存量实现用 `release` 单独存 HTML 内容，per_doc 统一为 `markdown` + `content` 两列）~~ → **已在 B14 完成**（`release` 降级为纯文本并入 `markdown`，再由渲染器重建 `content`）
- 前端（F7 / F10）：顶栏搜索框回车跳转 `/search?q=`，搜索结果页消费 `SearchResultOut` → **已解决**（2026-11-29 复核：`SiteHeader.vue` 回车跳 `home` + `?q=`，本项目无 `/search` 路由，搜索结果由 `HomeView.vue` 就地切换为搜索模式并消费 `SearchResultOut`）
- 前端（F9）：搜索结果项需展示 `snippet`（摘要）与所属文档库名 `space_name` → **已在 F7 实现**
- 前端（F9）：阅读页渲染附件链接时需用 `http_path`（指向下载接口），不能直接指向物理路径 → **已在 F10 处理**：Markdown 中的附件链接由用户自行填写的相对路径渲染，不做重写；若要支持「附件列表内联渲染」需在 F11/F12 的上传流程中把 `http_path` 直接写入 Markdown 源码（源头正确，无需前端重写）
- 前端：分页展示需消费 `total` / `page` / `page_size`，并处理 `engine` 为 `like` 时的降级提示 → **已在 F7 实现**（`SearchResultList.vue`）
- 部署：`jieba` 首次加载会构建词典缓存（数秒），生产环境建议在镜像构建期预热或挂载缓存目录

### B11 附件模块（2026-11-26）

**完成内容**

| 文件 | 职责 |
|---|---|
| `app/plugins/storage/local_storage.py` | 本地文件系统存储后端（随机化落盘名 + 根目录约束 + 路径穿越防护） |
| `app/services/attachment_service.py` | 附件业务核心：上传校验、落盘落库、查询、列表、删除、物理文件清理 |
| `app/schemas/attachment.py` | `AttachmentOut` / `AttachmentListOut` 数据契约 |
| `app/api/attachments.py` | 5 个附件接口 |
| `app/plugins/__init__.py` | `register_all()` 注册 `local-fs` 存储后端（幂等） |
| `app/plugins/registry.py` | 新增 `has_storage()`，供注册入口做幂等判断 |
| `app/services/document_service.py` | 文档删除时连带清理附件物理文件 |
| `app/services/space_service.py` | 文档库删除时显式删除附件记录并清理物理文件 |
| `tests/test_local_storage.py` | 23 条：落盘、随机化、路径穿越、读写删存、异常收敛 |
| `tests/test_attachment_service.py` | 21 条：上传校验、落库、列表、删除、批量清理 |
| `tests/test_attachments_api.py` | 25 条：上传 / 下载 / 列表 / 删除的契约与权限 |
| `tests/test_plugins.py` | 更新 `register_all` 断言：落位插槽变为渲染器 + 存储后端 |

**接口清单**

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| POST | `/api/attachments` | 上传附件（multipart，字段 `file` / `space` / `document_id`） | 登录 + CSRF |
| GET | `/api/attachments/{id}` | 附件元信息 | 公开（私有库需授权） |
| GET | `/api/attachments/{id}/download` | 下载附件内容 | 公开（私有库需授权） |
| DELETE | `/api/attachments/{id}` | 删除附件及物理文件 | 登录 + CSRF |
| GET | `/api/spaces/{key}/attachments` | 列出文档库 / 文档下的附件 | 公开（私有库需授权） |

**关键决策**

1. **存储后端落为插件，而非 service 内写死文件 IO**：`attachment_service` 只通过 `registry.get_default_storage()` 取插件，不 import `LocalStorageBackend`。后续换对象存储（S3 / MinIO）只需注册新插件，附件接口与主流程零改动。
2. **物理文件名随机化，原始文件名只存数据库**：落盘名用 `secrets.token_hex(16)` 生成，原始名（含中文）只保存在 `md_attachments.file_name`。这同时解决了三个问题：路径穿越、同名覆盖、可执行文件名注入。
3. **存储根目录强约束**：所有相对路径解析为绝对路径后必须 `is_relative_to(root)`，且拒绝绝对路径与含 `..` 的路径。即使数据库被篡改，也无法读写到存储根目录之外。
4. **下载必须走接口而非静态目录**：静态挂载 `/uploads` 会绕过文档库的可见性判定，私有库附件会变成公开可下载。因此 `http_path` 指向带鉴权的下载接口。
5. **上传先校验后落盘**：扩展名白名单、大小上限、归属文档校验全部在写文件之前完成，避免产生垃圾文件。文件内容按 1MB 分块读取并累计校验大小，超限立即中断，不会把超大文件读进内存。
6. **扩展名白名单支持 `*` 通配**：`upload_extensions` 配置中出现 `*` 表示不限制后缀，与存量实现 `conf.IsAllowUploadFileExt` 的语义保持一致。
7. **物理文件清理与数据库记录分离**：数据库层 `md_attachments.document_id` 是 `ondelete=CASCADE`，记录会随文档消失，但磁盘文件不会。因此删除前先取出**路径字符串**，删除后单独清理。
8. **清理只取路径字符串而非 ORM 对象**：文档删除会触发 `db.expire_all()`，此后访问已级联删除的 ORM 对象属性会抛 `sqlalchemy.orm.exc.ObjectDeletedError`（自测中实际触发并修复）。改为 `select(Attachment.file_path)` 只取标量列，规避会话状态问题。
9. **文档库删除需显式删除附件记录**：`md_attachments.space_id` 外键未配级联，库级附件（`document_id` 为空）不会被文档级联覆盖，直接删库会触发 `FOREIGN KEY constraint failed`（自测中实际触发并修复）。故 `delete_space` 显式 `DELETE` 附件记录。
10. **物理文件清理失败不影响删除流程**：记录已不存在时保留文件只会浪费磁盘，删除它更符合用户意图，故清理失败只记日志不抛异常。
11. **附件删除权限与文档删除对齐**：per_doc 没有团队隔离，B7 口径是「登录用户可读写全部文档库」，故附件删除只要求登录 + CSRF，不额外要求是文档库创建者（与 B5 的「仅创建者可改删文档库」刻意不同，因附件属于文档内容而非库本身）。

**与设计的偏差**

1. **接口路径改为全局 `/api/attachments`，不挂在文档库下**：方案 §6.2 的接口清单列的是 `POST /api/attachments`（全局路径），本实现遵循该路径；但为了满足「列出某库 / 某文档的附件」这一前端刚需，额外补了 `GET /api/spaces/{key}/attachments`。理由是附件是二级资源，若全部挂到 `/api/spaces/{key}/attachments` 下会与方案清单冲突。
2. **上传接口用 `Form` 传 `space` 与 `document_id`，而非 JSON 体**：`multipart/form-data` 请求体中业务字段只能以表单形式携带（JSON 部分不被标准 multipart 解析器支持）。这是 `multipart` 协议的固有限制，非设计取舍。
3. **未实现「附件重命名」接口**：方案接口清单未列出，存量实现也没有。改名只改数据库字段、不动物理文件，可由后续模块按需补充。
4. **未实现「按附件类型（图片 / 视频 / 文件）分类存储」**：存量实现用 `filetil.FileTypeStrategy` 把图片与文件分目录存放（`/uploads/{identify}/images/` 与 `/uploads/{identify}/files/`）。per_doc 统一存放在 `uploads/{identify}/` 下，用随机文件名天然避免了「按名猜类型」的路径歧义；若前端需要按类型分组展示，可在响应中按 `file_ext` 自行归类，无需改存储布局。
5. **未实现「附件资源类型字段」**：存量实现有 `ResourceType`（image / video / file）但不入库。本实现未加该列，避免为一个可由扩展名推导的字段增加表结构。
6. **下载响应体统一用 `Response` 而非 `FileResponse`**：`FileResponse` 只接受文件路径，不接受内存中的字节流；而附件内容需要先经权限判定再从插件读取，故用 `Response` 直接回传字节。代价是无法自动流式传输，对 100MB 以内的附件可接受。
7. **中文文件名用 RFC 5987 的 `filename*=UTF-8''` 编码**：只写 `filename=` 时部分浏览器会按 ISO-8859-1 解析导致中文乱码。
8. **未做「上传进度」与「断点续传」**：属前端范畴（F12 编辑页），后端接口本身是标准 multipart，前端用 `XMLHttpRequest` 的 `upload.onprogress` 即可，无需后端改造。

**遗留待办**

- B12：导出模块已按「导出物只在内存中流转」实现（未复用本模块的存储后端落盘）。若后续改为「导出物落盘 + 异步下载」，需在此复用 `plugins.storage` 的存储后端 → **保留**（2026-11-29 复核：属未来演进项，见 §5.4 的 D-4）
- B13：后台管理页可展示「附件总数 / 存储占用」，复用 `attachment_service.count_attachments` 与 `settings.upload_path` → **已在 B13 完成**
- B14：存量 `md_attachment` 迁移时需把 `file_path` 里的旧目录前缀剥掉（存量用 `uploads/{identify}/images|m_xxx` 结构，per_doc 用 `uploads/{identify}/{随机名}.{ext}`），迁移脚本需做路径重写并把物理文件拷到新目录 → **已在 B14 完成**
- 前端（F11 / F12）：编辑器工具栏的「上传图片 / 附件」按钮走 `POST /api/attachments`，成功后把 `http_path` 插入 Markdown → **已在 F11 完成**（`useAttachmentUpload.ts`）
- 前端（F11）：附件列表组件消费 `GET /api/spaces/{key}/attachments`，删除走 `DELETE /api/attachments/{id}` → **已在 F11 完成**
- 前端（F9）：阅读页渲染附件链接时需用 `http_path`（指向下载接口），不能直接指向物理路径 → **已在 F10 处理**（Markdown 中的附件链接由用户自行填写的相对路径渲染，不做重写）
- 部署：`PER_DOC_UPLOAD_DIR` 需指向有写权限的目录；生产环境建议反向代理层禁止直接访问该目录
- 部署：`PER_DOC_MAX_UPLOAD_SIZE` 与 `PER_DOC_UPLOAD_EXTENSIONS` 影响上传策略，调整后需通知前端提示文案

### B12 导出模块（2026-11-26）

**完成内容**

| 文件 | 职责 |
|---|---|
| `app/plugins/exporter/pdf_exporter.py` | PDF 导出器插件（xhtml2pdf）：排版样式、中文字体嵌入与降级、PDF 生成 |
| `app/services/export_service.py` | 导出业务核心：文档 / 文档库 HTML 组织、目录构建、附件插图内联、调用插件 |
| `app/schemas/export.py` | `ExportFormatOut` 数据契约 |
| `app/api/export.py` | 3 个导出接口 |
| `app/api/router.py` | 挂载 `export.router` |
| `app/core/config.py` | 新增 `export_font` 配置项 |
| `app/plugins/__init__.py` | `register_all()` 注册 `pdf` 导出器（幂等） |
| `app/plugins/registry.py` | 新增 `has_exporter()`，供注册入口做幂等判断 |
| `tests/test_pdf_exporter.py` | 20 条：格式声明、产物有效性、中文字体、异常收敛 |
| `tests/test_export_service.py` | 19 条：文档 / 文档库导出、目录构建、附件内联、异常收敛 |
| `tests/test_export_api.py` | 16 条：3 个接口的契约、权限与开关行为 |

**接口清单**

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| GET | `/api/export/formats` | 查询可用导出格式 | 公开 |
| GET | `/api/spaces/{key}/export` | 导出整个文档库为 PDF | 公开（私有库需授权） |
| GET | `/api/spaces/{key}/documents/{id}/export` | 导出单个文档为 PDF | 公开（私有库需授权） |

**关键决策**

1. **导出器实现为插件，而非 service 内写死 PDF 生成**：`export_service` 只通过 `registry.get_exporter_by_format("pdf")` 取插件，不 import `PdfExporter`。后续要加 EPUB / DOCX 只需注册新插件，接口与主流程零改动。
2. **Markdown 渲染完全复用 B8，不重复实现**：`export_service` 调用 `render_service.render_markdown` 得到 HTML，再交给导出器排版。导出格式变了也不影响渲染规则，渲染规则变了也不影响导出格式，两边职责清晰。
3. **中文字体三级降级**：ReportLab 内置字体不含 CJK 字形，缺字体时中文会渲染成方块。降级顺序为「配置指定的字体文件 → 系统常见中文字体（simhei / msyh / simsun / wqy / Noto CJK / PingFang）→ ReportLab 内置 CID 字体 `STSong-Light`」。实测前两级都能正确提取出中文文本。
4. **显式关闭渲染器的远程资源访问**：xhtml2pdf 默认允许拉取远程资源，而导出内容来自用户数据，若允许外联就成了 SSRF 入口。故构造 `ResourceAccessPolicy(allow_remote=False)`，同时把字体目录加入 `extra_roots` 放行本地读取。
5. **导出物只在内存中流转，不落盘**：接口层直接把 PDF 字节作为响应体返回，落盘会产生无人清理的临时文件。插件层需要文件路径，故用 `tempfile.mkstemp` 落临时文件并在 `finally` 中删除。
6. **附件插图必须内联为 base64**：导出是离线过程，PDF 生成器无法访问应用自身的 `/api/attachments/{id}/download` 接口，若不内联，导出结果中的插图全是「裂图」。内联失败（附件不存在 / 物理文件丢失 / 超过 5MB）时保留原引用，不让单张图片的问题中断整篇导出。
7. **导出是只读操作，不要求 CSRF**：导出只读取数据并返回文件，不改变任何服务端状态，因此不校验 CSRF Token（与 B8 的预览接口口径一致）。
8. **导出功能默认关闭**：`enable_export` 默认为 `false`。PDF 生成会占用可观的 CPU 与内存，属于可选的增值能力，部署方按需开启。前端可先调 `GET /api/export/formats` 判断是否显示「导出」按钮。未启用时接口返回 400（`ValidationError`）而非 500 —— 这是配置状态而非服务端故障。
9. **目录导出按文档树顺序排列**：整库导出时先渲染封面页（库名 / 描述 / 文档数 / 导出时间），再渲染文档树目录，最后按树的深度优先顺序拼接各文档正文。根节点（`identify = "root"`）只是挂载点，不出现在目录与正文中。
10. **中文文件名用 RFC 5987 的 `filename*=UTF-8''` 编码**：与 B11 附件下载保持一致，只写 `filename=` 时部分浏览器会按 ISO-8859-1 解析导致中文乱码。

**与设计的偏差**

1. **PDF 生成引擎由「WeasyPrint」改为「xhtml2pdf」**：重构方案 §8.1 列了 `PER_DOC_WEASYPRINT_BIN` 配置项，隐含以 WeasyPrint 为导出引擎。实测 WeasyPrint 在 Windows 上需要 Pango / GObject 等系统级动态库，pip 包装不上，部署成本高。改用 `xhtml2pdf`（纯 Python + ReportLab），无外部二进制依赖，`pip install` 即可用。`PER_DOC_WEASYPRINT_BIN` 配置项保留未删（未使用），后续若改用 WeasyPrint 可平滑切换。
2. **导出接口路径与方案一致，但文档级导出为新增**：方案 §接口清单只列了 `GET /api/spaces/{key}/export`（整库导出）。本实现额外补了 `GET /api/spaces/{key}/documents/{id}/export`（单文档导出），理由是阅读页的「导出 PDF」按钮通常是导出当前文档，而不是整库。方案中未提及文档级导出，但原型页 `03-reader.html` 的「导出 PDF」按钮位于阅读页顶栏。
3. **未实现 EPUB / MOBI / DOCX 导出**：方案 §2.1 已明确「导出 PDF/EPUB/MOBI → **降级**：仅保留 PDF」，本模块只做 PDF。`DocumentExporter` 插槽本身支持多格式（`supported_formats()` 返回列表），后续新增格式只需注册新插件。
4. **未实现「导出封面图」**：存量实现在 EPUB 里内嵌封面页（`generateTitlePage`）。per_doc 的文档库有 `cover` 字段，但当前只存 URL / 路径，不做图片内嵌；导出封面页为纯文字版（库名 + 描述 + 统计信息）。
5. **未实现「后台异步导出 + 任务轮询」**：存量实现（`models.BackgroundConvert`）是后台转换 + 轮询下载文件的模式，因为 Calibre 转换耗时长。per_doc 的 PDF 生成是秒级，同步返回即可，无需引入任务队列。整库导出文档数很多时会变慢，属于已知取舍。
6. **未实现「导出内容的密码保护 / 水印」**：存量实现有 `utils/watermark.go` 与 PDF 页眉页脚模板（`--pdf-header-template`）。per_doc 未实现。
7. **整库导出不生成 PDF 书签（outline）**：xhtml2pdf 支持 PDF outline，但本实现只生成「可见的目录页」，未生成 PDF 导航书签。目录锚点与 PDF 书签是两回事，导航体验弱于原实现。
8. **`xhtml2pdf` 只支持 CSS 子集**：本模块的样式表刻意只写 xhtml2pdf 真正支持的属性（如 `border-collapse` 不支持，代码块用 `pre` 的背景色而非 `border`）。阅读页的前端样式与导出样式是两套，不共用。
9. **`xhtml2pdf` 与 `reportlab` 为新增生产依赖**：已写入 `requirements.txt`。`pypdf` 是 `xhtml2pdf` 的传递依赖，测试中用它提取 PDF 文本以断言中文字形正确。

**遗留待办**

- ~~B13：后台管理页的「配置」Tab 可增加「PDF 导出字体路径」配置项，届时复用 `settings.export_font`~~ → **已在 §5.4 A-9 完成**（`md_options` 新增 `export_font` 配置项，默认值取 `settings.export_font`；`export_service` 读出后经 `options={"font": ...}` 传给 `pdf_exporter`，插件不直接依赖 service）
- ~~B14：存量数据迁移后，文档的 `release` 字段（存量单独存 HTML）需并入 `markdown`，否则导出的 PDF 会丢失这部分内容~~ → **已在 B14 完成**
- ~~B10：存量迁移完成后补做「100 条真实查询的检索效果评测」~~ → **已在 B14 完成**（`scripts/evaluate_search.py`，召回率 99.65%）
- 前端（F10）：阅读页顶栏的「导出 PDF」按钮走 `GET /api/spaces/{key}/documents/{id}/export`（单文档） → **已在 F10 实现**
- 前端（F7）：首页卡片可提供「导出整库」入口，走 `GET /api/spaces/{key}/export` → **已在 F7 收尾完成**（`SpaceCard.vue` / `HomeSpaceGrid.vue` 加了整库导出按钮，显示与否由 `GET /api/export/formats` 的 `enabled` 决定）
- 前端：按钮的显示与否依赖 `GET /api/export/formats` 的 `enabled` 字段，避免用户在导出未启用时点了才报错 → **已在 F7 收尾完成**
- 部署：`PER_DOC_ENABLE_EXPORT=false` 时导出接口返回 400（`ValidationError`），前端应据此隐藏入口
- 部署：中文字体文件路径需指向真实存在的字体；留空时按系统常见路径自动探测，Linux 容器建议显式指定 Noto CJK 字体路径。**口径修正（§5.4 A-9 / C-12）**：该值现为 `md_options` 的运行期配置项（后台「PDF 导出字体路径」可改），`PER_DOC_EXPORT_FONT` 仅作首次建库的默认值
- 部署：xhtml2pdf 渲染大文档时 CPU 占用较高，生产环境建议对导出接口做限流

### B13 后台模块（2026-11-26）

**完成内容**

| 文件 | 职责 |
|---|---|
| `app/services/option_service.py` | 系统配置业务核心：配置项声明、读写、类型校验、运行时生效查询 |
| `app/services/log_service.py` | 操作日志业务核心：日志写入、分页查询、筛选 |
| `app/services/admin_service.py` | 后台业务编排：统计概览、用户管理、后台删库、索引重建 |
| `app/core/audit.py` | 操作日志中间件：把成功的写操作记入 `md_logs`（横切关注） |
| `app/core/deps.py` | 新增 `require_admin` 依赖（管理员白名单准入） |
| `app/schemas/admin.py` | 后台与配置模块的数据契约（13 个 schema） |
| `app/api/admin.py` | 11 个后台接口 |
| `app/api/options.py` | 1 个公开配置接口 |
| `app/api/router.py` | 挂载 `options.router` 与 `admin.router` |
| `app/main.py` | 挂载 `AuditLoggingMiddleware` |
| `app/services/auth_service.py` | 注册开关改读 `md_options`（运行时生效） |
| `app/services/attachment_service.py` | 上传上限与后缀白名单改读 `md_options`（运行时生效） |
| `app/services/space_service.py` | `delete_space` 新增 `require_owner` 参数，支持后台删库口径 |
| `app/db/fts.py` | `count_all` 在索引表不存在时返回 0 而非抛错 |
| `scripts/init_db.py` | 改用 `option_service` 写默认配置，并把首个管理员写入白名单 |
| `tests/test_admin_service.py` | 40 条：配置读写与类型校验、白名单、统计、用户管理、删库、日志 |
| `tests/test_admin_api.py` | 31 条：11 个后台接口 + 公开配置接口的契约与权限 |
| `tests/test_audit.py` | 21 条：操作日志的路径 → 操作名映射 |

**接口清单**

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| GET | `/api/options` | 读取公开配置（站点名 / 公告 / 是否允许注册） | 公开 |
| GET | `/api/admin/stats` | 统计概览（用户 / 库 / 文档 / 附件 / 存储 / 日志 / 索引） | 管理员 |
| GET | `/api/admin/options` | 读取全部配置 | 管理员 |
| PUT | `/api/admin/options` | 修改配置 | 管理员 + CSRF |
| GET | `/api/admin/users` | 用户列表（分页 + 关键字过滤） | 管理员 |
| POST | `/api/admin/users` | 新建用户 | 管理员 + CSRF |
| PUT | `/api/admin/users/{id}/status` | 启用 / 禁用用户 | 管理员 + CSRF |
| POST | `/api/admin/users/{id}/password/reset` | 重置用户密码 | 管理员 + CSRF |
| GET | `/api/admin/spaces` | 文档库列表（可见全部库） | 管理员 |
| DELETE | `/api/admin/spaces/{id}` | 删除任意文档库 | 管理员 + CSRF |
| GET | `/api/admin/logs` | 操作日志（分页 + 用户 / 操作名 / 时间筛选） | 管理员 |
| POST | `/api/admin/search-index/rebuild` | 重建全文索引 | 管理员 + CSRF |

**关键决策**

1. **后台准入用「管理员账号白名单」而非「登录即可进后台」**：per_doc 已裁剪角色矩阵，只有「登录 / 游客」两种身份。若放任所有登录用户进入后台，等于把「禁用他人账号、重置他人密码、删除任意文档库」这些不可逆操作开放给每个注册用户。白名单存于 `md_options.admin_accounts`（逗号分隔），由 `init_db` 把首个管理员写入。
2. **鉴权放在依赖层而非 service 层**：新增 `app.core.deps.require_admin`，service 层只管业务动作、不知道调用者是谁（见 `admin_service` 模块说明），符合「service 不感知 HTTP」的既有约定。
3. **`md_options` 是运行时配置的权威源，`settings` 只提供默认值**：若配置页改「允许注册 / 附件上限 / 上传后缀」不改变实际行为，那配置页就只是个摆设。因此 `auth_service.register_member` 与 `attachment_service` 的上传校验改为读 `option_service`，后台保存后立即生效（无需重启）。
4. **配置项白名单 + 类型校验**：只有 `OPTION_SPECS` 中声明过的键可写，且按声明类型校验（bool 只接受 true/false，int 必须为非负整数）。前端传入任意键或非法值直接 400，避免脏数据进配置表导致后续读取行为不可预期。
5. **操作日志用中间件记录，不侵入业务代码**：中间件统一拦截写操作，覆盖完整、口径统一，新增后台接口无需再埋点；代价是拿不到业务细节（如「删掉了哪篇文档」），只能记录到路径粒度，对审计足够。
6. **操作名按「特征片段 → 后台前缀 → 通用前缀」三级匹配**：文档与文档库共用 `/api/spaces` 前缀，只看前缀无法区分；`/api/admin/users/1/password/reset` 又会被 `/api/admin/users` 抢先命中。故特征片段（如 `/password/reset`、`/documents`）优先级最高，后台前缀次之，通用前缀兜底。映射规则由 `tests/test_audit.py` 用参数化测试锁定。
7. **登录 / 登出由 api 层显式记录**：这两个动作发生时会话 Cookie 还没写入（登录）或刚被清除（登出），中间件从请求 Cookie 里读不到操作者，只能记出 `user_id=0` 的无用日志。故这两个路径从中间件的记录范围中排除，改由 `api/auth.py` 显式写入。
8. **中间件复用请求自身的 Session**：`get_db` 把 Session 挂到 `request.state.db` 上，中间件在响应生成后、依赖清理前执行，此时 Session 仍可用（已用探针测试验证）。审计日志因此与业务操作落在同一个数据库、同一事务语义下，测试里也落在同一个测试库中，不会出现「接口成功但日志查不到」。
9. **日志写入失败不影响主流程**：审计是旁路，写失败只记日志不抛异常，否则「写日志」会变成影响业务成败的一环。
10. **不能禁用自己的账号**：否则操作者会立刻失去后台入口，只能改数据库恢复，属于把自己锁死。同理，重置密码仍走统一的强度校验。
11. **后台删除文档库复用 B5 的删除逻辑**：只把「创建者校验」换成后台口径（`require_owner=False`），级联清理文档、索引、附件的逻辑不重复实现。
12. **统计概览全部实时统计**：后台数据量小，缓存带来的不一致风险大于性能收益。附件占用用 `sum(file_size)` 实时求和。
13. **`fts.count_all` 在索引表不存在时返回 0**：索引是派生数据，可能尚未建立（新建库、迁移后未重建），统计概览不应因此报错。

**与设计的偏差**

1. **后台准入与重构方案 §5.4 的「登录用户可进入后台」不一致**：方案未考虑 per_doc 无角色矩阵的副作用，本实现收紧为管理员白名单。若确需放开为「任意登录用户」，改 `app.core.deps.require_admin` 一处即可。
2. **接口路径在方案清单上做了扩展**：方案 §6.2 列了 `/api/admin/logs`、`/api/admin/users`、`/api/admin/users/{id}/status`、`/api/admin/users/{id}/password/reset`、`/api/admin/options`、`/api/admin/stats`。本实现额外补了：
   - `POST /api/admin/users`（新建用户）：原型「配置」Tab 的「允许注册」下有说明「关闭后仅管理员可在『用户』标签页创建账号」，且原型用户 Tab 的操作列只有「禁用 / 启用 / 重置密码」，故补一个新建入口
   - `GET /api/admin/spaces` + `DELETE /api/admin/spaces/{id}`（文档库 Tab）：原型 Tab① 是「文档库」，有「＋ 新建」按钮与「编辑 / 删除」操作列
   - `POST /api/admin/search-index/rebuild`（B10 遗留项）：索引是派生数据，需要恢复手段
3. **未实现「删除用户」接口**：存量实现有删除用户并把其内容转移给超级管理员的功能。per_doc 无「删除用户」的业务诉求，且 B13 无用户删除场景，故只提供「启用 / 禁用」，用禁用替代删除。
4. **未实现「角色变更」接口**：方案 §7.7 已明确「移除角色列（原项目有四级角色）」，故不提供。
5. **未实现「日志清理」接口**：提供了 `log_service.delete_logs_before` 服务函数，但未开放接口，避免误删审计数据。日志表会随写操作持续增长，生产环境需关注。→ **已在 §5.4 A-5 完成**（新增 `POST /api/admin/logs/cleanup`，支持 `before` 与 `dry_run`，需管理员权限 + CSRF）
6. **配置项未覆盖方案 §7.7 全部条目**：方案列了「站点名称、Logo、首页公告、默认封面、是否允许注册、附件大小上限、上传后缀白名单、Markdown 主题」，本实现全部覆盖；未实现「PDF 导出字体路径」配置项（B12 已列为遗留待办）→ **已在 §5.4 A-9 完成**（`md_options` 新增 `export_font`，默认取 `settings.export_font`，经 `export_service` 的 `options["font"]` 传给 `pdf_exporter`）。
7. **`md_options` 与 `md_logs` 沿用 B2 的表结构，未新增迁移**：B13 只读写既有表，无结构变更，故不产生 Alembic 迁移脚本。
8. **`max_upload_size` 的单位是「字节」而非原型上的「MB」**：与 `settings.max_upload_size`（104857600 = 100MB）保持同一口径，避免出现两套单位。前端需自行除以 1024×1024 展示为 MB。若后续要直接对齐原型，需同时改 `settings` 与已有配置值。
9. **`md_logs` 表结构与存量 `md_logs` 不同**：存量有 `category` / `content` / `user_agent` / `original_data` / `present_data`，per_doc 精简为 `action` / `detail` / `ip`。存量迁移（B14）需做字段映射。

**遗留待办**

- ~~B14：存量 `md_options` 迁移时需过滤已废弃的键。存量 `Options.go` 的 `Init()` 共写入 8 个键：`ENABLED_REGISTER` / `ENABLE_DOCUMENT_HISTORY` / `ENABLED_CAPTCHA` / `ENABLE_ANONYMOUS` / `SITE_NAME` / `site_description` / `site_beian` / `language`。其中仅 `ENABLED_REGISTER` → `allow_register`、`SITE_NAME` → `site_name`、`site_description` → `site_description` 有对应；`ENABLE_DOCUMENT_HISTORY` / `ENABLED_CAPTCHA` / `ENABLE_ANONYMOUS` / `site_beian` / `language` 在 per_doc 无对应配置项，迁移时应丢弃（否则会以「未知键」形式出现在后台配置列表里，只读不可编辑）~~ → **已在 B14 完成**
- ~~B14：存量 `md_logs` 迁移时需做字段映射。存量 `Logs.go` 的字段为 `log_id` / `member_id` / `category` / `content` / `original_data` / `present_data` / `create_time` / `user_agent` / `ip_address`，per_doc 为 `log_id` / `user_id` / `username` / `action` / `detail` / `ip` / `create_time`。映射规则：`member_id` → `user_id`、`ip_address` → `ip`、`content` → `detail`（同时可派生 `action`）、`username` 需由 `member_id` 关联 `md_members.account` 补齐；`category` / `original_data` / `present_data` / `user_agent` 在 per_doc 无对应列，直接丢弃~~ → **已在 B14 完成**
- 前端（F14）：`AdminView.vue` 消费本模块 11 个接口，四 Tab 分别对应 `/admin/spaces`、`/admin/users`、`/admin/options`、`/admin/logs` → **已解决**（2026-11-29 复核：F17 后扩为 **14 个接口**（后端 `api/admin.py` 13 个路由 + `GET /api/plugins`），Tab 另加「插件」，见 `AdminView.vue` 的 `TabName`）
- 前端（F14）：登录页需先调 `GET /api/options` 判断 `allow_register` 决定是否显示注册入口；首页需读 `site_description` 展示公告 → **已解决**（2026-11-29 复核：`LoginView.vue` 的 `allowRegister` → `LoginForm.vue` 的 `switch-visible`；`HomeView.vue` 的 `el-alert`）
- 前端（F7）：首页卡片可读 `GET /api/options` 的 `default_cover` 作为默认封面 → **已在 §5.4 A-6 完成**（`SpaceCard.vue` 优先 `space.cover`，其次 `appStore.defaultCover`，均无则回退自绘渐变封面）
- 前端（F6 / F15）：配置项中的 `site_name` / `logo` / `markdown_theme` 需前端消费以切换站点标题与主题 → **已解决**：`site_name` 已用于顶栏与登录页品牌区，并驱动 `document.title`（`router.afterEach`）；`logo` / `default_cover` 后端已挂载 `/static` 并落地默认 SVG；`markdown_theme` 已由前端 `utils/theme.ts` 映射为 `pd-theme-*` class
- 前端：后台操作按钮需处理 403（不在白名单），应提示「没有后台管理权限」而非通用错误 → **已解决**（2026-11-29 复核：`useAdminActions.ts` 的 `handleError` 统一把 401/403 转 `onPermissionDenied`，`AdminView.vue` 展示 `el-alert`）
- 部署：`md_logs` 会随写操作持续增长，生产环境建议定期归档或按 `log_service.delete_logs_before` 清理 → **已在 §5.4 A-5 完成**（清理入口 `POST /api/admin/logs/cleanup`）
- 部署：`PER_DOC_ADMIN_ACCOUNTS` 未实现为环境变量，白名单只存 `md_options`，首次建库由 `init_db` 写入首个管理员
- 部署：`md_options` 为运行时权威源，改配置**不**改 `.env`；两者不一致时以 `md_options` 为准

### B14 迁移脚本（2026-11-26）

**完成内容**

| 文件 | 职责 |
|---|---|
| `scripts/migrate_legacy_data.py` | 迁移命令行入口（参数解析、试运行、报告落盘） |
| `scripts/migration/source.py` | 源库读取器：SQLite 文件路径 / 完整连接串统一规范化，MySQL 驱动缺失时给出明确提示 |
| `scripts/migration/mapping.py` | 字段映射规则（纯函数）：7 张表的列名 / 类型 / 语义转换 |
| `scripts/migration/html_text.py` | HTML → 纯文本降级：存量只有渲染结果（`release`）时保住正文 |
| `scripts/migration/attachments.py` | 附件物理文件迁移：路径规范化、越界防护、经存储后端落盘 |
| `scripts/migration/runner.py` | 迁移编排：按依赖顺序执行、幂等控制、版本号重编号、根节点补建 |
| `scripts/migration/report.py` | 迁移报告：每表「导入 / 跳过 / 失败」计数与明细，区分预期跳过与真实失败 |
| `scripts/verify_migration.py` | 迁移结果校验脚本（对照重构方案 §10.3 校验清单） |
| `scripts/evaluate_search.py` | 检索效果评测脚本（B10 遗留项：100 条真实查询的对比评测） |
| `tests/test_migration.py` | 35 条：字段映射、HTML 降级、路径规范化、幂等性、树结构、附件物理文件迁移 |

**字段映射总表**

| 源表（存量） | 目标表（per_doc） | 关键映射 |
|---|---|---|
| `md_members` | `md_members` | 密码**原样保留**存量哈希（首登由 `auth_service` 升级为 Argon2id）；`role` 0/1 → `admin_accounts` 白名单 |
| `md_itemsets` | —（不迁移） | `item_id` → `md_spaces.group_name`（取 `item_name`） |
| `md_books` | `md_spaces` | `book_name`→`space_name`；`item_id`→`group_name`；`privately_owned`→`is_private`；`book_password`（明文）→ `password`（Argon2id） |
| `md_documents` | `md_documents` | `book_id`→`space_id`；`release` 降级并入 `markdown`；`content` 由 per_doc 渲染器重建 |
| `md_document_history` | `md_document_history` | `version`（Unix 时间戳）→ 重编号为 1, 2, 3… |
| `md_attachment` | `md_attachments` | `book_id`→`space_id`；物理文件复制到 `uploads/{identify}/`，落盘名随机化 |
| `md_options` | `md_options` | 仅映射 `ENABLED_REGISTER` / `SITE_NAME` / `site_description`，其余 5 个键丢弃 |
| `md_logs` | `md_logs` | `member_id`→`user_id`；`ip_address`→`ip`；`content`→`detail`；`category`→派生 `action`；`username` 由 `member_id` 关联补齐 |

**不迁移的存量表**

`md_relationship` / `md_teams` / `md_team_member` / `md_team_relationship` / `md_comments` / `md_blogs` / `md_label` / `md_templates` / `md_member_token` / `md_itemsets`（降级为字段）—— 对应 per_doc 已裁剪的角色矩阵、团队协作、评论、文章、标签、模板、邮件找回等特性。

**关键决策**

1. **迁移顺序按外键依赖固定**：用户 → 文档库 → 文档 → 历史版本 → 附件 → 配置 → 日志。文档依赖文档库、历史依赖文档、附件依赖两者，顺序不可调换。
2. **幂等靠唯一键判定，而非「先删后插」**：用户按 `account`、文档库按 `identify`、文档按 `(space_id, identify)`、附件按 `(space_id, file_name)` 判存在，已存在则跳过并计入报告的「跳过」列。反复执行迁移脚本不产生重复数据，也不会覆盖用户在 per_doc 新建的内容。加 `--overwrite` 才覆盖。
3. **版本号重编号为递增序号**：存量 `version` 是 Unix 时间戳（乐观锁语义完全不同），per_doc 用不递增版本号。历史版本按 `history_id` 升序重编号为 1, 2, 3…，文档自身版本号取「历史条数 + 1」，保证下次编辑继续递增而不与历史冲突。
4. **补建库根节点（`identify = root`）**：per_doc 的文档树是「根节点 → 顶层文档」两层结构，存量只有一层（`parent_id = 0` 即顶层）。迁移时为每个库补一个根节点，原顶层文档改挂其下，与 per_doc 新建的库结构完全一致 —— 否则新建文档会无处安放。
5. **`release` 降级为纯文本并入 `markdown`**：存量部分文档只有渲染后的 HTML（源码丢失），直接丢弃会让正文空白，把 HTML 当 Markdown 源码存又会被渲染器转义显示。故用标准库 `html.parser` 降级为纯文本（顺带剥掉存量渲染器追加的 `wiki-bottom` 作者信息块），再由 per_doc 渲染器重新渲染，样式与新建文档统一。
6. **`content` 一律用 per_doc 渲染器重建，不沿用存量 blackfriday 的 HTML**：存量 HTML 结构、标题 id 生成规则均与 markdown-it 不同，沿用会导致同一文档在不同文档间样式不一致。
7. **附件物理文件经存储后端复制，不直接写磁盘**：迁移脚本与运行时上传走同一条落盘路径（随机化文件名 + 根目录约束），后续换成对象存储时迁移逻辑零改动。
8. **源库读取用 SQLAlchemy 而非 `sqlite3`**：方案要求「读取源 SQLite / MySQL 连接串」，用 SQLAlchemy 可让两种源库共用一套读取代码，新增 MySQL 只需换连接串。
9. **时间字段统一经 `to_datetime()` 转换**：存量库用 SQLite 存时间，读出来是字符串，直接写进 `DateTime` 列会触发类型错误。
10. **报告区分「跳过」与「失败」**：跳过是预期内的不处理（已存在、非本地认证、无对应配置项），失败是处理了但出错（唯一约束冲突、附件物理文件缺失）。混在一起会掩盖真实问题。明细最多保留 50 条，其余按计数汇总，避免报告被淹没。
11. **迁移失败不中断整批**：单行失败只记录到报告，其余记录继续迁移。索引重建失败只记警告 —— 索引是派生数据，可事后用 `scripts.rebuild_search_index.py` 补建。

**与设计的偏差**

1. **新增 `scripts/verify_migration.py` 校验脚本**：方案 §10.3 只列了校验清单，未指定由谁执行。本模块补一个独立脚本，逐项核对「文档总数 / Markdown 抽样比对 / 文档树层级与排序 / 历史条数 / 存量密码可用性 / 搜索可用性 / 管理员白名单 / 附件数量」，可作为部署流水线的一步。
2. **新增 `scripts/migration/` 子包而非单文件**：方案 §11.1 只写「`scripts/migrate_legacy_data.py`」。单文件会让「读取 / 映射 / 编排 / 报告」四类关注点混在一起，故拆为子包，入口文件只做参数解析与编排调用。
3. **存量密码不主动升级为 Argon2id**：方案 §10.1 写「密码保留旧 hash，首登升级为 Argon2」。本实现沿用该口径 —— 迁移时无法拿到明文，升级只能在登录校验通过的那一刻由 `auth_service._upgrade_password_hash` 完成。
4. **存量管理员进白名单而非建角色**：per_doc 已裁剪角色矩阵（只有「登录 / 游客」两种身份），后台准入靠 `md_options.admin_accounts` 白名单。存量 `role` 为 0（超管）/ 1（管理员）的账号自动并入白名单，角色 2/3 不进。
5. **存量已删除的文档库（`status = 1`）跳过而非导入**：per_doc 无「已删除」状态位（删除即删除），导入会产生一堆半残的库。
6. **封面图片不搬运物理文件**：存量封面指向 `/uploads/{年月}/xxx.png` 静态资源，per_doc 不静态托管 `uploads` 目录（附件下载走带鉴权的接口）。迁移保留原路径值，由前端决定是否展示；如需展示应另行实现封面上传。
7. **日志迁移的幂等口径是「条数对齐」而非「内容比对」**：日志是审计流水，目标库 id 与存量 id 无对应关系，只能按条数对齐（已有 N 条则只导入第 N+1 条起的后续记录）。

**实测数据（源库：`mindoc_windows_amd64/mindoc_db`）**

| 源表 | 源库条数 | 导入 | 跳过 | 失败 |
|---|---|---|---|---|
| `md_members` | 1 | 0 | 1 | 0 |
| `md_spaces` | 3 | 3 | 0 | 0 |
| `md_documents` | 432 | 432 | 0 | 0 |
| `md_document_history` | 494 | 489 | 3 | 0 |
| `md_attachments` | 0 | 0 | 0 | 0 |
| `md_options` | 7 | 0 | 7 | 0 |
| `md_logs` | 0 | 0 | 0 | 0 |

跳过的 3 条历史版本指向已被删除的文档（孤儿数据），无法迁移。

**校验结果（`scripts/verify_migration.py`，11 项全部通过）**

- 文档总数一致：源库 432 + 根节点 3 = 435，目标库 435
- 文档库数量一致：3 = 3
- 用户数量一致：1 = 1
- Markdown 抽样比对：随机抽 10 篇，逐字节一致
- 文档树层级与排序一致：逐节点比对父子顺序，无差异
- 历史版本条数：494 → 489（差额为指向已删文档的孤儿历史）
- 存量用户密码保留：哈希已保留，原密码可登录
- 搜索索引条数：435 条 = 正文 435 篇
- 关键词检索可用：「法规」命中 54 篇
- 管理员白名单：1 个存量管理员已加入
- 附件数量一致：0 = 0

**检索效果评测（B10 遗留项收口）**

`scripts/evaluate_search.py` 用迁移后的真实库生成 100 条查询（取自真实文档标题的中文 token），逐条对比 FTS5 与 LIKE 两种口径：

| 指标 | 结果 |
|---|---|
| 评测查询数 | 100 |
| 有命中的查询 | 100（100.0%） |
| FTS5 可用 | 是 |
| FTS 相对 LIKE 的召回率 | 99.65% |
| FTS 独有命中（分词增益） | 12 条 |
| LIKE 独有命中（FTS 漏召回） | 24 条 |

漏召回集中在成词不成词的片段（`门规` / `场主` / `基金法`）与年份（`2019` 等）—— 这些词在 jieba 分词后会被切成更小的子词，FTS 的多词 AND 组合因此匹配不到整串。这属于已知取舍：`search_service` 的检索策略是「FTS 多词 AND 优先，无命中退回 LIKE」，漏召回的查询会自动走 LIKE 兜底，用户侧不感知。分词增益则体现在数字与年份（`2019` 多命中 4 条）—— LIKE 只能整串匹配，FTS 能拆成独立 token。

**遗留待办**

- B8 / B10：存量 435 篇文档的 golden 基准文件尚未补齐（B8、B10 均已列为遗留待办），补齐后可用于渲染与检索的一致性回归 → **已在 §5.4 A-8 完成**（60 篇存量文档的 golden 基准已生成并纳入 pytest 回归）
- 前端（F7 / F10）：迁移后的文档树为「根 → 顶层文档」两层结构，前端树组件需确认根节点的展示方式（存量是一层，per_doc 多一层根节点）→ **已在 §6.5.4 明确口径**（按 `identify === 'root'` 识别并隐藏）
- 前端（F7）：文档库封面图片路径仍指向存量静态目录，若需在首页展示卡片封面，需实现封面上传或静态托管 → **已在 §6.5.10 明确口径**（前端自带默认资源）
- 部署：迁移前建议先备份目标库；迁移脚本不提供「回滚」，需靠备份恢复
- 部署：MySQL 源库需额外安装 `pymysql`（`pip install pymysql`），否则脚本会给出明确提示
- 部署：存量 `uploads/` 目录若不在源库同级的上级目录，需用 `--legacy-root` 显式指定
- 部署：迁移后建议执行一次 `python -m scripts.rebuild_search_index` 复核索引（迁移脚本默认已重建，索引重建失败时报告会给出警告）

### B16 两级身份模型（2026-11-30）

**背景**

per_doc 原先是「登录即可读写全部内容」—— 所有登录用户平权，任一用户都能编辑、删除、
拖拽他人的文档库。这在单人自用场景没问题，但一旦开放注册就会互相破坏。

本模块把身份模型收敛为**两级**：

| 身份 | 判定方式 | 权限 |
|---|---|---|
| 游客 | 未登录 | 只读公开库（`PER_DOC_REQUIRE_LOGIN=true` 时完全不可读） |
| 普通用户 | 已登录，不在管理员白名单 | 只读全部内容，仅可改自己的账号资料 / 密码 / 头像 |
| 管理员 | 账号在 `md_options.admin_accounts` 白名单中 | 读写全部内容 + 后台管理 |

**不引入 RBAC**：按项目边界，全局规则明确禁止引入角色权限矩阵。
白名单是「账号是否在列表里」的计算判定，判定逻辑集中在一处（`option_service.is_admin_account`），
新增接口自动继承 —— 这正是白名单相对 role 字段的核心优势。

**完成内容**

| 文件 | 变更 |
|---|---|
| `app/core/deps.py` | 新增 `require_writer` 依赖：写操作的准入判定，判定口径与 `require_admin` 相同（同一份白名单），但语义独立 —— 前者管「内容写入」，后者管「后台入口」 |
| `app/api/documents.py` | 5 个写接口改用 `require_writer`；删除 `_require_operator` 卫语句（依赖层已保证「已登录 + 是管理员」） |
| `app/api/spaces.py` | 3 个写接口改用 `require_writer`；删除 `_require_operator` |
| `app/api/history.py` | 2 个写接口改用 `require_writer`；删除 `_require_operator` |
| `app/api/attachments.py` | 2 个写接口改用 `require_writer`；删除 `_require_operator` |
| `app/services/auth_service.py` | `register_member` 增加首个账号兜底：注册**前**判定库中用户数为 0 时，把新账号写入 `admin_accounts` |
| `app/api/documents.py`（`set_open_state`） | 保持 `current_user` —— 展开状态是浏览偏好而非内容，普通用户需要它展开文档树 |
| `tests/conftest.py` | 新增 `grant_admin(session, account)` 助手：白名单在配置项里而非用户表上，只建 `Member` 记录不足以通过鉴权 |
| `tests/test_write_permission_api.py` | 新增 23 条：普通用户可读 / 不可写 / 可改自己资料 / 游客写被拒 / 首个账号自动升管理员 |
| `frontend/src/stores/auth.ts` | 新增 `canWrite` 计算属性（基于 `MemberOut.is_admin`） |
| `frontend/src/router/index.ts` | 编辑页路由加 `requiresAdmin: true` —— 拦住直接输 URL 的普通用户 |
| `frontend/src/components/ReaderToolbar.vue` | 「编辑」按钮按 `canEdit` 显隐 |
| `frontend/src/components/DocTree.vue` / `DocTreeNode.vue` | 新增 `canWrite` prop，节点级「新建子文档 / 删除」按钮按权限显隐 |
| `frontend/src/components/ReaderSidebar.vue` | `canCreate` 同时控制顶部新建按钮与树节点的写操作 |
| `frontend/src/views/ReaderView.vue` / `HomeView.vue` | 写相关 prop 由 `isLoggedIn` 改为 `canWrite` |
| `frontend/src/api/http.ts` | 新增 `ApiError.isPermissionDenied`；403（权限不足）统一提示一次，与 CSRF 失败区分 |
| `frontend/scripts/admin-bootstrap.ts` | 新增：自测脚本把自测账号写入管理员白名单（见下「与设计的偏差」） |

**接口鉴权口径变更**

| 操作 | 原口径 | 现口径 |
|---|---|---|
| 建 / 改 / 删文档库 | 登录 | 管理员 |
| 建 / 改 / 删文档 | 登录 | 管理员 |
| 拖拽移动 / 排序 | 登录 | 管理员 |
| 重新发布（重渲染） | 登录 | 管理员 |
| 上传 / 删除附件 | 登录 | 管理员 |
| 恢复 / 删除历史版本 | 登录 | 管理员 |
| 展开 / 收起节点 | 登录 | 登录（**不变** —— 浏览偏好） |
| 修改自己的密码 / 资料 / 头像 | 登录 | 登录（**不变**） |

未登录者访问写接口返回 **401**（未认证），已登录但非管理员返回 **403**（权限不足）。
两者语义更清晰，是本次变更的附带收益。

**关键决策**

1. **白名单不放进用户表**：管理员身份是「账号是否在列表里」的**计算字段**，
   判定实时查库不缓存，后台改白名单立即生效。代价是每次写操作多一次配置项查询 ——
   可接受，因为写操作本就比读操作少。
2. **鉴权放依赖层而非 service 层**：service 只管业务动作，不知道调用者是谁
   （与 `admin_service` 的既有分层一致）。依赖层收口让新接口自动受保护。
3. **首个账号兜底在插入前判定**：插入后再数，并发注册时双方都可能数到 2，
   导致谁都不是管理员。竞态由 `account` 唯一约束兜底。
4. **计数而非自增 id 判定「首个」**：迁移导入的存量数据会让 id 不连续，
   用 id 判定会把「迁移后建的第一个账号」误判为首个账号。
5. **展开状态保留给普通用户**：它是浏览偏好，禁掉会明显降低只读用户的可用性
   （每次都要重新展开树）。
6. **前端隐藏写入口而非置灰**：置灰会给出「点了没反应」的预期落差，隐藏更干脆。

**与设计的偏差**

1. **「第一个注册的人是管理员」改为「库中首个账号」的兜底**：原表述按注册顺序判定，
   并发注册时没有确定语义。改为「库里一个账号都没有时，第一个注册的人自动进白名单」，
   且**仅作兜底** —— 正规路径仍是 `init_db --admin` 或后台「设为管理员」。
   库里已有账号时，注册**永远**只产生普通用户。
2. **普通用户不能建文档库**：需求只说「不能增加文档」，但普通用户建的库
   对所有登录用户可见，等于绕过了管理员对内容的管理，故一并纳入管理员专属。
3. **展开状态存文档行上、全站共享**：普通用户的展开操作会影响管理员看到的默认视图。
   改成「按用户分别存储」需新增偏好表，超出当前范围，作为遗留项记录。
4. **自测脚本需自举管理员资格**：白名单是配置项、前端无法自行授予，
   因此 `check:*` 脚本新增 `admin-bootstrap.ts` 调用后端 `scripts/add_test_admin.py`。
   否则脚本在干净数据库上会因 403 而失败。

**遗留待办**

- 展开状态按用户分别存储（需新增偏好表）
- 若将来需要「A 看不到 B 的文档库」，白名单方案解决不了，
  必须引入资源级授权（`space_grants` 关系表 + 统一的 `can(user, resource, action)` 判定）——
  这是独立立项，工作量约为本模块的 5 倍

---

### B14 收尾：后端全量体检（2026-11-26）

B14 完成后对整个后端做了一次面向前端的全面体检，产出 §6.5「前端接入契约」。

**检查方式**

| 手段 | 覆盖 |
|---|---|
| 静态规则扫描 | 分层禁令（api 层 ORM / commit、services 层 HTTPException / Depends、裸 except、`print`、`session.query`、硬编码 `md_` 前缀、`TODO`） |
| OpenAPI 全量导出 | 40 个接口的路径、参数、请求体、响应 schema、状态码 |
| 契约探针 | 以前端视角真实调用全部 40 个接口，核对状态码、响应字段、空值口径 |
| 边界探针 | 私有库可见性、CORS 预检、CSRF 生命周期、根节点写保护、分页边界、错误体格式 |
| 回归 | 完整 pytest（843 项）+ `ruff check` / `ruff format` 全绿 |

**结论：后端 OK，可进入前端开发。**

- 40 个接口全部符合契约，无一失败
- 分层规则零违规（api 层无 ORM 查询与 commit、services 层无 HTTPException 与 Depends、无裸 except、无 `print`）
- 全部接口 `response_model` 已声明，错误响应体格式统一为 `{ code, message, detail }`
- 权限边界正确：游客访问私有库 403、非创建者改删库 403、乐观锁冲突 409、私有库内容不进搜索结果
- CORS 预检与凭据 Cookie 行为正确，Vite 代理方案可用

**体检中发现并已在前端契约中明确的 4 个接入陷阱**（详见 §6.5.4–§6.5.6）：

1. **登录会更换 CSRF Token** —— 登录前后的 token 不同，前端必须用登录响应里的新 token 覆盖缓存，否则所有写操作 403
2. **根节点是真实文档** —— 计入 `doc_count` / `total` / 搜索命中，前端需按 `identify === 'root'` 过滤
3. **`default_cover` 指向后端不提供的静态资源** —— 前端需自带默认封面
4. **游客访问后台返回 401 而非 403** —— 前端按 401 统一跳登录页即可

**体检中发现但不阻塞前端的后端遗留**（详见 §6.5.11）：

- 根节点可被改名（低危：`identify` 仍为 `root`，不影响结构）
- 后端未挂载 `StaticFiles`，`/static/images/*` 不可访问 → **已在 F17 完成**（后端挂载 `/static` 并播种内置默认资源）
- 导出依赖 `xhtml2pdf` + `reportlab` 与中文字体，属部署阶段确认项

**未改动后端代码**：以上问题全部属于「口径未定义」而非「实现有 bug」，且都能在前端侧妥善处理，故不改动已通过全部测试的后端实现，避免在无需求驱动的情况下引入回归风险。

---

### F1 工程骨架（2026-11-26）

**完成内容**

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

**关键决策**

1. **dev 走 Vite 代理而非直连后端**：`/api` 代理到 `http://localhost:8181`，前端与后端同源，Cookie（`per_doc_session` / `per_doc_access`）与 CSRF 头无需额外的跨域配置。生产环境由反向代理承载同一套路径。
2. **Pinia 必须在 Router 之前 `app.use`**：路由守卫需要读取 store，若先装 Router，首次导航会在 Pinia 未就绪时触发。
3. **Element Plus 图标全量注册**：`plugins/base.ts` 的 `ToolbarExtension.icon` 定义为「图标组件名」字符串，工具栏需要按名动态取图标，全量注册是最直接的方式。代价是打包体积增加约 100KB（gzip 后约 30KB），后续若在意可改为按需注册。
4. **页面路由全部动态导入**：6 个页面均为占位实现，但保留动态导入结构，后续填充真实实现时无需改动路由文件。
5. **CSS 变量与原型同源**：`variables.css` 的取值直接抄自 `prototype/assets/style.css`，实现阶段与原型保持视觉一致。
6. **`tsconfig.json` 不 include `vite.config.ts`**：配置文件的类型检查交给 `tsconfig.node.json`，避免 `composite` 项目引用导致的 TS6305 错误。
7. **ESLint 扁平配置**：`eslint.config.js` 使用 `tseslint.config()` 组合 `@eslint/js` + `typescript-eslint` + `eslint-plugin-vue`，规则中对「未使用变量」降级为警告（前端常用于占位），禁止 `any` 由 TypeScript strict 兜底。

**自测结果**

| 项 | 结果 |
|---|---|
| `npm run type-check`（vue-tsc） | ✅ 0 错误 |
| `npm run lint`（eslint） | ✅ 0 问题 |
| `npm run build` | ✅ 构建成功，7 个页面均独立 chunk |
| dev server 启动 | ✅ `http://localhost:5173/` 正常响应 |
| 浏览器实测 `/` | ✅ `#app` 挂载、标题「文档库 · per_doc」、占位文案渲染 |
| 浏览器实测 404 兜底 | ✅ 标题「页面不存在 · per_doc」、404 页面渲染 |
| 6 条路由 HTTP 探测 | ✅ 全部 200 |

**与设计的偏差**

1. **Element Plus 图标全量注册而非按需**：见上「关键决策 3」。
2. **Element Plus 引入中文语言包**（`zh-cn`）：设计语言与原型均为中文，Element Plus 默认是英文，此处显式切换。
3. **`tsconfig.json` 关闭了 `exactOptionalPropertyTypes`**：该选项在 Vue 的 `withDefaults` + `defineProps` 场景下会产生大量误报，收益不抵噪音。
4. **未引入 `pinia-plugin-persistedstate`**：主题与树展开状态的持久化属 F4（状态层），届时再引入，避免骨架阶段引入未使用的依赖。
5. **未引入 `markdown-it` / `highlight.js` / `KaTeX` / `DOMPurify`**：Markdown 渲染属 F9，本阶段不提前引入。
6. **未配置 MSW**：前端规则 §11 建议用 MSW 提供假数据，但 F1/F2 阶段无组件需要数据，MSW 随 F3 API 层一并引入。

**遗留待办**

- F3：API 层需按 §6.5 契约实现 `api/http.ts`（含 CSRF 头注入与 401 跳转），并引入 MSW 做联调假数据 → **已在 F3 完成**
- F4：路由守卫 `router.beforeEach` 待实现 —— `meta.requiresAuth` 已在路由表中声明，但登录态判断依赖 F4 的 `auth` store。F1 阶段只落地路由表与标题设置 → **已在 F4 完成**
- F4：引入 `pinia-plugin-persistedstate`，落地 auth / spaces / document / app 四个 store → **已在 F4 完成**
- F9：引入 `markdown-it` + `highlight.js` + `KaTeX` + `DOMPurify`，落地 `utils/markdown.ts` 与 `MarkdownViewer.vue` → **已在 F9 完成**
- 部署：生产环境 `VITE_API_BASE` 应为空或与反向代理路径一致，不写死后端内网地址

### F2 插件骨架（2026-11-26）

**完成内容**

| 文件 | 职责 |
|---|---|
| `frontend/src/plugins/base.ts` | 4 类契约类型 + `PluginMeta`（唯一来源） |
| `frontend/src/plugins/registry.ts` | 3 个插槽的注册 / 注销 / 查询 / 自检视图 |
| `frontend/src/plugins/index.ts` | `registerAll()` 唯一注册入口 |
| `frontend/src/plugins/{renderer,panel,toolbar}/index.ts` | 3 个插槽目录，声明实现约定 |
| `frontend/scripts/check-registry.ts` | 注册表自测脚本（8 条断言） |

**契约类型**

| 契约 | 关键成员 | 用途 |
|---|---|---|
| `RendererPlugin` | `meta` / `transform(html, context)` | 在内置渲染之后追加自定义处理 |
| `PanelPlugin` | `meta` / `key` / `title` / `component` | 阅读页 / 编辑页右侧挂载面板 |
| `ToolbarExtension` | `meta` / `icon` / `tooltip` / `execute(context)` | 编辑器工具栏追加按钮 |
| `PluginMeta` | `name` / `version` / `description` | 插件元信息（与后端 `PluginMeta` 字段对齐） |

**关键决策**

1. **契约类型只定义在 `plugins/base.ts`**：与后端 `app/plugins/base.py` 的定位一致（唯一契约来源），避免同一契约在多处声明产生漂移。
2. **注册表用 `Map` 而非数组**：以 `meta.name` 为键，同名重复注册时后注册的**覆盖**先注册的。这比数组 `push` 更安全 —— 数组会让同一插件被叠加执行多次（渲染器插件会被重复 `transform`）。开发期热替换实现时也只需重新注册。
3. **提供 `unregister*(name)`**：前端插件可能有生命周期（如面板随用户登出失效），注册表必须提供摘除能力，否则只能整体重建注册表。
4. **查询函数返回副本**：`allRenderers()` 等返回 `[...map.values()]`，调用方拿到的数组改动不影响注册表内部状态。
5. **渲染器插件契约是「变换后处理」而非「接管渲染」**：内置渲染（markdown-it）由 `utils/markdown.ts` 负责，插件只在其后追加处理。理由是前端不承担完整 Markdown 渲染职责（后端 B8 已有权威渲染实现），前端插件只需处理「后处理」这一层。
6. **`EditorContext` 提供 `insert` 回调**：工具栏扩展不应直接操作编辑器实例（会与具体编辑器实现耦合），而是通过回调把文本交回编辑器插入。这让工具栏扩展与 CodeMirror / textarea 的选择无关。
7. **`PluginMeta` 保留 `version` 与 `description`**：当前无用，但插件清单要在后台（F14）展示，且后续插件热更新需要版本号判定，保留成本极低。
8. **`registerAll()` 目前为空实现**：与后端 `app/plugins/__init__.py` 的 `register_all()` 对称。三个插槽均只有契约与注册表，按 YAGNI 原则不写空壳插件实现。

**自测结果**

`npm run check:registry` —— 8 条断言全部通过：

| 断言 | 结果 |
|---|---|
| 注册后渲染器 / 面板 / 工具栏可见 | ✅ |
| 同名重复注册不叠加（覆盖而非 push） | ✅ |
| 注销后三类插槽清空 | ✅ |
| 自检视图结构正确 | ✅ |

**与设计的偏差**

1. **注册表用 `Map` 而非前端规则示例中的数组**：见上「关键决策 2」。规则 §12.3 给的是数组写法，本实现按上述理由改为 `Map`，注册 / 查询 / 注销的对外接口签名保持不变。
2. **`registrySnapshot()` 返回插件名数组而非完整对象**：自检视图只需展示「有哪些插件」，返回完整对象会带上组件实例，不便序列化。
3. **未提供 `registerAll()` 的实现级调用入口挂载**：`main.ts` 中暂未调用 `registerAll()`（因为它是空实现）。F9/F11 落位具体插件时，需在 `main.ts` 中调用一次。
4. **未实现插件热更新与版本冲突检测**：契约保留了 `version` 字段，但注册表不做版本比对。理由是当前无插件生态，YAGNI。

**遗留待办**

- F9：Markdown 渲染组件消费 `allRenderers()`，实现渲染后处理链路 → **已在 F9 完成**
- F11：编辑器工具栏消费 `allToolbars()`，按 `icon` 动态渲染按钮 → **已在 F11 完成**
- F10 / F12：阅读页与编辑页右侧消费 `allPanels()`，面板组件用 `defineAsyncComponent` 懒加载 → **已在 F10 / F12 完成**
- F14：后台管理页可展示 `registrySnapshot()` 的插件清单（对齐后端 `GET /api/plugins`） → **已在 F14 收尾完成**（后台「插件」Tab 展示 renderer / storage / exporter 三类插槽的注册快照）

---

### F3 API 层（2026-11-26）

**完成内容**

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

**接口覆盖对照（§6.5.1）**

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

**关键决策**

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

**自测结果**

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

**与设计的偏差**

1. **开发端口从 8181 改为 8281**：本机 `localhost:8181` 被存量 MinDoc（参照实现）占用，且 `localhost` 解析到 IPv6 `::` 会优先命中 MinDoc，导致 Vite 代理打到错误的服务上（实测返回 MinDoc 的登录页 HTML）。per_doc 后端改用 8281 并在 `.env.development` 中写明 `127.0.0.1` 而非 `localhost`。**这是开发环境配置，不影响生产部署**（生产由反向代理决定端口）。
2. **新增 CSRF 自动重试机制**：§6.5.4 陷阱一只要求「登录后用新 token 覆盖缓存」，本实现额外做了「Token 失效时自动重取并重试」。代价是多一次往返请求，收益是彻底消除一类难以定位的 403。
3. **新增会话状态标记**：§6.5.3 只说「401 跳登录页」，但未区分「游客访问受限接口」与「已登录会话失效」。本实现按后者才跳转，避免游客浏览公开页面时被强制踢到登录页。
4. **`ApiError` 增加 `notified` 字段**：标记错误是否已由拦截器提示，供调用方判断是否需要再弹一次窗。
5. **未引入 MSW**：前端规则 §11 建议用 MSW 提供假数据。本模块的验证方式是**真实后端联调**（68 条断言覆盖全部 40 个接口），比 mock 更能验证契约一致性，故未引入 MSW。若后续需要离线开发或前端并行开发时后端未就绪，再引入。
6. **`exportPdf` 未走 `http` 实例**：导出需要 Blob，且不走 CSRF 校验（后端导出是只读操作），故直接用原生 fetch。
7. **`api/types.ts` 中可空字段用 `| null` 而非 `?`**：后端 Pydantic 显式返回 `null` 而非省略字段，前端按 `| null` 处理更准确。

**遗留待办**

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

**完成内容**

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

**关键决策**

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

**自测结果**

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

**与设计的偏差**

1. **新增 `bootstrap.ts` 模块**：设计未指定启动引导的落位。放在 `main.ts` 内会让 `main.ts` 承担「装配 + 引导」两件事；且 `router/index.ts` 需要 `readyPromise`，若引导逻辑在 `main.ts` 里就会形成 router → main → router 的循环依赖。故独立成文件。
2. **新增 `stores/index.ts` 出口**：设计未要求，但与 `api/index.ts` 的「唯一出口」约定对称，组件从 `@/stores` 导入。
3. **`auth` store 不持久化用户信息**：与前端规则 §5.3「只持久化必要字段」一致。规则未逐项列举具体字段。
4. **未实现「多文档库切换时的树缓存」**：当前切库即重新拉树。文档树是唯一事实来源，缓存会引入一致性问题；代价是切库多一次请求，属可接受取舍。
5. **未实现「文档列表分页 / 虚拟滚动」**：树的加载是一次性全量返回（后端 B6 决策），前端按一次性数据处理。文档量极大时的性能优化属 F8 的范围。
6. **`spaces` store 同时返回 `tree` 与 `rawTree`**：`rawTree` 含根节点，仅供调试与契约核对；组件一律消费 `tree`。这是为了让自测脚本能断言「根节点确实被剥离了」。

**遗留待办**

- F7：首页消费 `spaces` store 的列表与分组；「最近更新」需后端提供按修改时间排序的接口（当前 `SpaceListOut` 无排序参数） → **已在 F7 完成**（前端按 `modify_time` 本地排序取前 3 个库）
- F8：文档树组件消费 `spaces.tree`，拖拽排序走 `POST .../move` → **已在 F8 完成**
- F10 / F12：阅读页与编辑页消费 `spaces.tree` + `document` store → **已在 F10 / F12 完成**
- F11：编辑器工具栏消费 `allToolbars()`；F9 的 `MarkdownViewer.vue` 消费 `allRenderers()` → **已在 F11 完成**
- F14：后台页可直接用 `spaces` store 的加载态，但统计口径需按 §6.5.4 修正根节点 → **已在 F14 完成**

---

### F5 通用组件（2026-11-26）

**完成内容**

| 文件 | 职责 |
|---|---|
| `frontend/src/components/EmptyState.vue` | 空状态占位（图标 + 标题 + 说明 + 可选动作按钮） |
| `frontend/src/components/LoadingWrapper.vue` | 加载 / 错误 / 空数据 / 正常内容 四态切换 |
| `frontend/src/components/PageHeader.vue` | 页面标题栏（标题 + 说明 + 右侧操作插槽） |
| `frontend/src/components/DiffViewer.vue` | 版本差异对比（F13 的基础组件） |
| `frontend/src/components/SiteHeader.vue` | 站点顶栏（标识 + 全局搜索 + 主题切换 + 用户菜单） |
| `frontend/src/views/ComponentsDebugView.vue` | 组件自测页（仅开发环境） |

**关键决策**

1. **`LoadingWrapper` 统一四态切换**：加载中 / 出错 / 空数据 / 正常内容。每个页面各写一遍 `v-if` 分支会导致空状态文案与加载样式不一致，且新页面容易漏掉空态分支。
2. **`DiffViewer` 消费后端 `DiffOut.lines`，不自行计算差异**：后端 B9 已用 `difflib` 算好行级差异（删除在上、新增在下）。前端再算一遍会出现两套口径，且中英文换行处理不一致。
3. **`DiffViewer` 支持紧凑模式**：行号列在抽屉内嵌时是噪音。紧凑模式只隐藏行号，差异着色保留 —— 历史抽屉（F13）与全文对比弹窗可共用同一个组件。
4. **`SiteHeader` 的搜索框跳首页带 `?q=`**：搜索结果页与文档库首页是同一页（原型 `02-home.html` 未单列搜索页）。首页负责按 `q` 参数渲染搜索结果，避免多一个页面与一套路由。
5. **`SiteHeader` 的用户菜单不区分管理员**：后台入口对非管理员显示后会被后端 403 拦下。为隐藏入口而后端无「当前用户是否管理员」的公开接口（F14 才有），故先统一显示，由后台页给出「无权限」提示。
6. **组件自测页仅在开发环境注册**：路由表用 `import.meta.env.DEV` 判断后 `splice` 插入，生产构建时整段被 tree-shaking，产物中无此页面。
7. **自测页放在 `views/` 而非 `components/`**：它是路由级页面，不是可复用组件。

**自测结果**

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

**与设计的偏差**

1. **组件清单比设计多了三个**：设计只提「EmptyState / DiffViewer 等」，实际落地 5 个 —— 补了 `LoadingWrapper`（四态统一）、`PageHeader`（页头统一）、`SiteHeader`（顶栏统一）。这三个在 F7–F15 的每个页面都会被复用，提前抽出比各页重复写更省。
2. **未引入 `components/` 下的业务组件**：`DocTree.vue`（F8）、`MarkdownViewer.vue`（F9）、`MarkdownEditor.vue`（F11）、`HistoryDrawer.vue`（F13）属后续模块，按「不夹带其他模块功能」原则不在本模块实现。
3. **`DiffViewer` 未做语法高亮**：差异内容是 Markdown 源码而非 HTML，高亮需引入 markdown-it + highlight.js（F9 一并引入），本模块只做行级着色。
4. **`SiteHeader` 未做移动端抽屉化**：侧栏抽屉化属 F16 移动端适配。
5. **`EmptyState` 的图标用字符串而非组件引用**：Element Plus 图标已在 `main.ts` 全量注册，用字符串 + `<component :is>` 动态取用，避免每个调用点都要 import 图标。

**遗留待办**

- F8：`DocTree.vue` 的空状态复用 `EmptyState` → **已在 F8 完成**
- F9：`MarkdownViewer.vue` 可复用 `LoadingWrapper` 的加载态 → **保留**：渲染组件是纯展示组件，加载态由父级（阅读页 / 编辑页）承担，组件本身无异步数据源
- F13：`HistoryDrawer.vue` 内嵌 `DiffViewer`（紧凑模式） → **已在 F13 完成**
- F14：后台页的表格空状态复用 `EmptyState` → **已在 F14 完成**
- F16：`SiteHeader` 的搜索框在移动端需折叠为图标 → **已在 F16 完成**（窄屏折叠为图标按钮，点开展开整行输入框）

---

### F6 登录页（2026-11-26）

**完成内容**

| 文件 | 职责 |
|---|---|
| `frontend/src/views/LoginView.vue` | 登录 + 注册双模式表单，redirect 跳转 |

**关键决策**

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

**自测结果**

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

**与设计的偏差**

1. **未实现「忘记密码」入口**：后端 B4 已明确「不实现邮件找回」（项目边界不含 SMTP），原型上的「忘记密码？」链接无对应后端能力，故未实现。
2. **未实现验证码**：存量系统有 `ENABLED_CAPTCHA` 配置，但 per_doc 已裁剪该能力（B14 迁移时丢弃该配置项），后端无验证码校验接口。
3. **注册表单多两个选填字段**（昵称 / 邮箱）：后端 `RegisterRequest` 支持这两个字段，原型未展示。补上是因字段已在契约中，且选填不影响主流程。
4. **未做「登录失败次数限制」的前端提示**：后端有 `LoginAttemptLimiter`（锁定策略），前端在收到 401 时只展示后端文案。若后端返回锁定提示，前端会一并展示 —— 不额外实现倒计时 UI。
5. **`el-form` 未开启 `scroll-to-error`**：Element Plus 默认会滚动到第一个错误项，当前表单较短，不需要额外处理。

**遗留待办**

- ~~F7：首页需处理 `?q=` 参数，渲染搜索结果并消费 `SearchResultOut`（含 `filterRootSearchItems` 过滤根节点）~~ → **已在 F7 完成**
- F14：登录页若需区分「管理员 / 普通用户」，需后端提供当前用户的管理员标记（当前只有 `GET /admin/users` 返回 `is_admin`） → **已解决**（`MemberOut` 新增 `is_admin` 计算字段，由 `option_service.is_admin_account()` 按管理员白名单回填；`GET /auth/me` 与 `POST /auth/login` 响应均携带；前端顶栏据此显隐「后台管理」入口，路由守卫 `meta.requiresAdmin` 兜底拦直接输 URL 的访问）
- 部署：生产环境若站点名非 `per_doc`，`document.title` 由 `meta.title` 拼接，后缀仍是 `· per_doc`（若需跟随站点名需改 `router.afterEach`） → **已在 F17 完成**（`router.afterEach` 改为按 `useAppStore().siteName` 动态拼接）

---

### F7 首页（2026-11-27）

**完成内容**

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

**关键决策**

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

**自测结果**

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

**与设计的偏差**

1. **「统计」区只做了 3 项**（原型有 4 项）：原型有「附件」与「本月新增」两项，但后端**没有面向普通用户的统计接口**（`GET /api/admin/stats` 是管理员接口且需白名单）。故只展示能从公开数据算出的「文档总数 / 文档库 / 分组」。
2. **首页拆成 4 个组件 + 1 个 composable**：初版 `HomeView.vue` 单文件 589 行，违反前端规则 §13（单文件超 300 行须拆分）。拆分后：`HomeView` 只做编排（模式切换、数据加载、事件路由），主区（`HomeSpaceGrid`）与右栏（`HomeAside`）各自独立，「最近更新」的加载逻辑（并发取数、去重、排序）抽到 `useRecentDocuments`。拆分过程中 Vue 对 `Record` 的 `v-for` 解构类型推导报错（`space` 被推成 `string | number | boolean`），改为传 `SpaceGroup[]` 数组规避。
3. **未实现「导出整库」入口**：后端 B12 已提供 `GET /api/spaces/{key}/export`，但 `enable_export` 默认关闭，且前端需先调 `GET /api/export/formats` 判断 `enabled` 才能决定是否显示按钮。为避免首页出现点了才报错的按钮，本模块未加入，待 F10（阅读页）统一处理导出入口。
4. **卡片未提供「编辑 / 删除文档库」操作**：原型的卡片上没有这两个入口，文档库管理放在后台页（F14）。首页卡片点击只做「打开文档库」。
5. **未实现文档库卡片的下拉菜单**：原型的卡片也没有，保持一致。
6. **「最近更新」不覆盖无文档的库**：库列表按 `doc_count > 0` 过滤，空库不进候选（避免对空库发无谓请求）。

**遗留待办**

- F8：文档树组件消费 `spaces.tree`，拖拽排序走 `POST .../move` → **已在 F8 完成**
- F10：阅读页顶栏的「导出 PDF」按钮需先调 `GET /api/export/formats` 判断 `enabled`，为 `false` 时不显示 → **已解决**（2026-11-29 复核：`useReaderWrite.ts` 动态 import 后判断 `enabled`，`ReaderToolbar.vue` 按 `exportVisible` 显隐）
- F14：后台页可展示附件数与存储占用（复用 `AdminStatsOut`） → **已在 F14 收尾完成**（统计卡片已含附件数与存储占用）
- 部署：站点公告（`site_description`）在首页以 `el-alert` 展示，为空时整块不渲染 → **已解决**（2026-11-29 复核：`HomeView.vue` 的 `v-if="appStore.siteDescription"` 已实现，属展示口径确认）

---

### F8 文档树组件（2026-11-27）

**完成内容**

| 文件 | 职责 |
|---|---|
| `frontend/src/components/DocTree.vue` | 树容器：数据 + 交互 + 落点计算 + 事件编排 |
| `frontend/src/components/DocTreeNode.vue` | 递归节点组件：展开 / 选中 / 拖拽 / 行内操作 |
| `frontend/src/assets/styles/tree.css` | 树的全局样式（递归组件共用，避免 scoped 规则膨胀） |
| `frontend/src/utils/tree.ts` | 树算法纯函数：查找、同级序号计算、环校验、索引 |
| `frontend/scripts/check-tree.ts` | 自测脚本（37 条纯函数断言 + 13 条接口联调断言） |

**关键决策**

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

**自测结果**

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

**与设计的偏差**

1. **未使用虚拟滚动**：前端规则 §9 建议「大列表用虚拟滚动」。文档树是一次性全量返回（后端 B6 决策），节点数在数百量级时 DOM 渲染无压力，故本模块不引入虚拟滚动。若单库文档数超过千级，需在 F10 / F12 重新评估。
2. **拖拽用原生 HTML5 Drag & Drop，未引入拖拽库**：原生 API 满足「节点内排序 + 跨层级移动」的需求，且零依赖。代价是移动端（触屏）不支持拖拽 —— 移动端可用行内「新建子文档」替代，属已知取舍。
3. **未实现「拖拽到树外空白区移到顶层」**：原型未体现该交互，未实现。需要时可扩展 `DocTree` 容器自身的 drop 事件。
4. **删除操作在组件内只抛事件，不弹确认框**：确认框属于父页面的职责（不同页面的确认文案不同）。父页面收到 `remove` 事件后应弹确认框再调接口。
5. **树容器未内置「新建文档」按钮**：原型的树上方有一个「＋ 新建文档」按钮，但该按钮的层级归属（顶层 / 某个节点下）取决于页面上下文，故由父页面提供。
6. **`utils/tree.ts` 与 `utils/contract.ts` 存在少量重叠**：两者都有「查找节点」的能力（`findTreeNode` / `findNodeById`）。保留两份是因为 `contract.ts` 的版本服务于契约核对（早期 F3/F4 遗留），`tree.ts` 的版本返回更完整的位置信息。后续可合并，属技术债。

**遗留待办**

- F10 / F12：阅读页与编辑页接入 `DocTree`，把 `move` 事件接到 `document store` 的 `moveDocument`，把 `remove` 事件接到删除确认弹窗 → **已解决**（2026-11-29 复核：阅读页已接（`ReaderView.vue` 的 `onMove` / `onRemove`）；**编辑页已在 §5.4 A-1 完成** —— `EditorView.vue` 接入 `useTreeWrite.ts` 的 `createDoc` / `moveDoc` / `removeDoc`）
- F10 / F12：树的「新建文档」按钮由父页面提供，传入当前选中节点作为父级 → **已解决**（2026-11-29 复核：`ReaderSidebar.vue` / `DocTree.vue` 的 `create` 事件已实现；编辑页接线见 A-1）
- F12：编辑页树需在保存后刷新（移动不改变内容，但排序会变） → **已在 §5.4 A-2 完成**（`EditorView.vue` 的 `onSave` 保存成功后调 `useEditorTree` 的 `refreshTree()`）
- F9：树节点若要显示「有未保存改动」标记，需消费 `document store` 的 `dirty` 状态 → **已在 §5.4 A-3 完成**（`DocTree.vue` / `DocTreeNode.vue` 消费 `dirty`，`useEditorTree.ts` 计算 `dirtyId`）

---

---

## 6.5 前端接入契约（后端 → 前端）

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

### F9 渲染组件（2026-11-27）

**完成内容**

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

**关键决策**

1. **前端自带渲染管线，不复用后端已渲染的 `content` 字段**：后端 `DocumentOut.content` 存的是后端渲染器（markdown-it-py + Pygments）产出的 HTML。若阅读页直接渲染它，则公式只有 `.math.inline` 标记而无排版、代码高亮用的是 Pygments 主题而非前端主题，且锚点 slug 规则由后端决定，与前端目录的 `id` 生成逻辑可能漂移。故前端**从 `markdown` 源码重新渲染**，保证「阅读页 / 编辑页预览」用同一套管线（前端规则 §8 的硬要求），也与后端渲染结果互为校验。
2. **XSS 防护做两道防线**：第一道是 markdown-it 的 `html: false`（原始 HTML 被转义为文本）；第二道是 DOMPurify 净化（兜住渲染器插件插入的 HTML）。两道防线**分开测试** —— 若只在渲染流程里测，第一道会把第二道的失效掩盖掉，故 `sanitizeHtml` 单独导出并直接对其做断言。
3. **DOMPurify 白名单必须保留 `input`**：任务列表的复选框是 `<input>` 元素。初版把它列入 `FORBID_TAGS`，导致 `- [x]` 的勾选状态被整个剥离 —— 这是实测发现的真实缺陷，已修正为只禁 `form` / `button` / `script` 等。
4. **KaTeX 的 MathML 结构需加入白名单**：`ADD_TAGS` 补齐 `math` / `mrow` / `mi` 等标签，否则公式在无 MathML 支持的浏览器上会退化成纯文本。
5. **公式规则要防误判货币符号**：行内公式要求内容首尾无空白（`$ 100 $` 不算公式），`$100 和 $200` 也不匹配（首尾空白判定 + 首个 `$` 后紧跟非空白）；块级公式必须找到收尾的 `$$`，否则整块按普通文本处理。
6. **锚点 slug 规则与后端对齐**：`slugify` 保留中文（`\p{Letter}`）、转小写、空格转短横线，与后端 `anchors_plugin` 默认规则一致，使「后端导出的 PDF 目录」与「前端阅读页目录」形态一致。重复标题自动去重（`标题` → `标题-2`）。
7. **目录由渲染过程顺带收集，不做二次解析**：`heading_open` 渲染规则里同时生成 `id` 与收集目录项，保证目录 `id` 与正文标题 `id` 天然一致（自测脚本对「目录项在正文中存在对应 id」逐条断言）。
8. **公式逻辑单独成文件**：`utils/markdown.ts` 加入公式规则后超过 300 行，拆出 `utils/markdown-math.ts`（前端规则 §13）。
9. **DOMPurify 在 Node 下需 DOM 垫片**：自测脚本用 jsdom 构造最小 DOM，且渲染管线必须**动态导入**（静态 `import` 会在垫片安装前被求值，导致净化器拿到 `undefined window`）。

**实测结果**

- `npm run check:markdown`：**67 条断言全部通过**（slugify 6 + 基础结构 5 + 行内元素 4 + 代码高亮 2 + 数学公式 4 + XSS 防护 12 + 目录提取 5 + 目录与正文 id 一致 2 + 空输入 2 + 插件插槽 3 + 插件上下文 1 + 净化器直接验证 7）。
- 浏览器实测：标题 / 表格 / 代码高亮（6 个 span）/ 任务列表（勾选态保留）/ 引用 / KaTeX（2 个公式，含 1 个块级）/ 外链 `target="_blank" rel="noopener noreferrer"` 全部正确。

**与设计的偏差**

1. **原方案列的 `MarkdownEditor.vue` 用了 CodeMirror 6**：F9 不涉及编辑器，编辑器属 F11，故此处未引入 CodeMirror 依赖。
2. **`utils/markdown.ts` 未放在 `plugins/` 下**：渲染管线的「插槽契约」在 `plugins/base.ts`，但管线本身是核心能力而非插件，故放在 `utils/`（规则 §8 明确要求「渲染配置集中在一个 `utils/markdown.ts`」）。
3. **后端 `render/preview` 接口暂未被前端使用**：编辑页预览（F11/F12）本可直接调后端接口，但那样预览样式就与阅读页不一致（后端渲染无 KaTeX 排版）。F11 将改用本地管线渲染。

**遗留待办**

- F11 / F12：编辑器预览栏复用 `MarkdownViewer.vue`，保证与阅读页「样式完全一致」 → **已解决**（2026-11-29 复核：`EditorPreviewPane.vue` 复用同一渲染组件）
- F12：代码块「复制按钮」尚未实现（原型有），需在 `MarkdownViewer` 基础上加事件委托，或由渲染管线输出复制按钮 → **已在 F17 完成**（渲染管线 `utils/markdown.ts` 的 fence 规则输出按钮，`MarkdownViewer.vue` 用事件委托处理复制）
- F11：图片上传后需把 `AttachmentOut.http_path` 插入 Markdown（指向带鉴权的下载接口，§6.5.5） → **已解决**（2026-11-29 复核：`useAttachmentUpload.ts` 按类型插 `![]()` / `[]()`）
- 部署：`highlight.css` / `katex.css` 引入的是第三方官方样式，含硬编码色值（属外部资源，不违反「禁止硬编码颜色」规则）；暗色模式下 highlight.js 的 GitHub 主题需做反色适配（当前未做） → **已在 F17 完成**（`highlight.css` 对 `span.hljs-*` token 做 `invert(1) hue-rotate(180deg)` 反色，底色由 CSS 变量控制不受影响）

### F10 阅读页（2026-11-27）

**完成内容**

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

**关键决策**

1. **阅读页业务逻辑抽到 `composables/useReader.ts`**：初版 `ReaderView.vue` 单文件 466 行，违反前端规则 §13。拆分后视图只做编排（路由参数 → 状态 → 渲染），所有流程（授权、加载、新建、删除、移动、导出）在 composable 里，与 `useRecentDocuments`（F7）的组织方式一致。
2. **先查访问授权，再请求树**：私有库未授权时后端 `GET /spaces/{key}/tree` 会返回 403。先调 `GET /spaces/{key}/access` 判断 `granted`，未授权则**不请求树**、直接显示密码遮罩 —— 省一次必然失败的请求，也避免控制台报错噪音。
3. **拖拽仅登录用户可用**：游客拖拽会被后端拒绝（写操作需登录 + CSRF），前端直接关闭 `draggable`，不做「拖了再报错」的无效交互。
4. **导出按钮按后端开关显隐**：调 `GET /export/formats`，`enabled && formats.includes('pdf')` 时才显示（§6.5.6 明确要求）。`enable_export` 默认关闭，故默认状态下看不到导出按钮 —— 这是正确行为，不是缺陷。
5. **当前文档 id 同步到地址栏 `?doc=<id>`**：便于分享链接与刷新后停留在同一篇文档；删除文档时同步清掉该参数。
6. **目录定位用 `scrollIntoView`**：目录项 `id` 与正文标题 `id` 一致（渲染时顺带收集），点击即可滚动定位。CSS 中给标题设了 `scroll-margin-top: 72px`，避免标题被吸顶栏遮住。
7. **私有库未授权时拿不到库名是后端的刻意设计**：`GET /spaces/{key}` 对未授权者返回 403，公开列表 `GET /spaces` 也不含私有库 —— 后端不泄露私有库的存在与名称。因此遮罩标题回退为「私有文档库」。实测确认：授权后 `currentSpace` 由树的 `space` 字段补齐，库名正常显示。

**实测结果**

- 浏览器实测（三栏布局 / 文档树 / 正文 / 目录 / 工具栏 / 遮罩）：
  - 公开库：三栏渲染正常，文档树剥离根节点后显示 2 个可见节点，选中项高亮；
  - 富文本文档：目录 8 项且层级正确（lv1/lv2/lv3），正文标题 `id` 与目录项一一对应，表格 4 列表头、代码高亮 6 个 span、任务列表勾选态保留、KaTeX 2 个公式（1 个块级）、外链属性正确；
  - 目录点击：`scrollIntoView` 定位成功（滚动容器是 `.pd-reader-body`，`scrollTop` 从 388 → 15）；
  - 地址栏同步：选中不同文档后 URL 变为 `?doc=43`，刷新后仍停留在同一篇文档；
  - 私有库：错误密码 → 提示「密码不正确」，遮罩保留；正确密码 → 遮罩消失、树与文档加载、库名「密码测试库」正常显示。
- `npm run check:markdown` 67 条、`check:tree` 13 条、`check:stores` 52 条、`check:registry` 全部通过；`type-check` / `lint` / `build` 通过；新增文件全部 < 300 行。

**与设计的偏差**

1. **原型的正文宽度 900px 居中 + 右栏 220px**：实现为 `.pd-reader-article { max-width: var(--pd-content-max) }`（900px），右栏 220px，1024px 以下隐藏右栏。
2. **原型的「代码块复制按钮」未实现**：属 F11/F12 的编辑器侧能力，渲染组件暂不含。 → **已在 F17 收尾完成**（`utils/markdown.ts` 的 fence 规则产出复制按钮，`MarkdownViewer.vue` 用事件委托统一处理复制）
3. **原型的「底部显示最后编辑人」未实现**：后端 `DocumentOut` **没有「最后编辑人」字段**（只有 `member_id`），无法显示人名。底部改为显示「最后编辑时间 · 版本 N · 查看历史版本」。补齐「最后编辑人」需后端在 `DocumentOut` 增加 `modify_name` 字段。 → **已解决**（后端补 `modify_name`，前端 `ReaderArticle.vue` 页脚已展示）
4. **「查看历史版本」暂为占位**：历史抽屉属 F13，当前点击提示「历史版本将在 F13 提供」。 → **已在 F13 完成**（点击打开历史抽屉）
5. **移动端侧栏抽屉化未做**：属 F16 移动端适配的范畴，当前 1024px 以下仅隐藏右栏，左侧树在 768px 以下仍占位。

**遗留待办**

- F13：接入历史抽屉，替换「查看历史版本」的占位提示 → **已在 F13 完成**
- F14：后台页可展示附件数与存储占用 → **已在 F14 收尾完成**（统计卡片已含附件数与存储占用）
- ~~后端：`DocumentOut` 建议补 `modify_name`（最后编辑人），以匹配原型的页脚信息~~ → **已解决**（后端 `DocumentOut` 新增 `modify_name` 字段，来源为 `Document.modifier` 关系的 `Member.nickname` / `account`；前端 `ReaderArticle.vue` 页脚已展示）
- F16：移动端把左侧文档树改为抽屉式（左滑出），当前仅做了隐藏 → **已在 F16 完成**（`ReaderView` 用 `MobileSidebarDrawer` 承载树）
- 部署：`enable_export=false` 时前端不显示导出按钮；开启后需确认中文字体路径（§6.5.11）

### F9 / F10 复核（2026-11-27）

**复核背景**

F9 / F10 首轮实现完成后，调试页 `views/ComponentsDebugView.vue` 在一次收尾编辑中被写坏
（script 块被截断、演示数据丢失）。本轮先修复该文件，再对 F9 / F10 做完整的回归验证。

**修复内容**

- `views/ComponentsDebugView.vue`：重建 `<script setup>` 块，把演示数据（差异行 / 树结构 /
  Markdown 样例）改为从 `views/components-debug-data.ts` 导入，消除原先硬编码在组件里的重复定义。
- `views/components-debug-data.ts`：抽出 `DiffMode` 类型与 `MIXED_LINES` / `EMPTY_LINES` /
  `INSERT_ONLY_LINES` / `TREE_NODES` / `MARKDOWN_SAMPLE`，供调试页直接消费。

**回归验证结果**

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

**遗留观察**

1. **目录点击在短文档下无位移属正常**：`.pd-reader-body` 是滚动容器，当正文高度不超过容器
   高度时 `scrollIntoView` 不会产生 `scrollTop` 变化。文档足够长时定位有效（F9 完成记录中
   已实测 `scrollTop` 从 388 → 15）。
2. **测试用的富文本 Markdown 已回滚**：验证过程中写入 `search-smoke-1b5fd34a` 的
   「空白文档」（id=28）内容已清空还原，私有库对应文档（id=32）同样清空，未留残留数据。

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
│   │   ├── db/        # Base、engine、session
│   │   ├── models/    # 7 张表映射
│   │   ├── schemas/   # Pydantic 数据契约
│   │   ├── api/       # HTTP 边界（router.py 统一挂载）
│   │   ├── services/  # 业务核心
│   │   ├── utils/     # 纯函数工具（identify 生成、diff 计算等）
│   │   └── plugins/   # base.py（契约）+ registry.py（注册表）+ 7 个插槽目录
│   ├── scripts/        # init_db / 迁移与校验脚本
│   └── tests/
├── frontend/
│   ├── rules/          # 前端规则
│   └── src/
│       ├── api/        # F3：Axios 封装 + 类型定义 + 资源函数
│       ├── plugins/    # F2：base.ts（契约）+ registry.ts（注册表）+ 3 个插槽目录
│       ├── assets/     # 设计变量与全局样式
│       ├── components/ # F5/F8/F9/F11/F13：可复用组件
│       ├── composables/# 组合式函数
│       ├── layouts/    # 页面布局
│       ├── stores/     # F4：auth / spaces / document / app
│       ├── utils/      # 纯函数工具
│       ├── views/      # 6 个页面 + 404
│       ├── router/     # F1：路由表与守卫
│       ├── App.vue
│       └── main.ts
│   ├── scripts/        # 前端自测脚本
│   ├── package.json
│   ├── vite.config.ts
│   └── tsconfig.json
├── docs/
│   └── ARCHITECTURE.md # ★ 本文档
├── prototype/          # 界面原型（评审用）
└── RULES.md            # 规则索引
```

---

### F11 编辑器组件（2026-11-27）

**完成内容**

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

**关键决策**

1. **引入 CodeMirror 6 作为编辑器内核**：依赖 `codemirror` / `@codemirror/lang-markdown` / `@codemirror/language-data` / `@codemirror/view` / `@codemirror/state` / `@codemirror/commands` / `@codemirror/autocomplete`。原设计即写明 CodeMirror，本轮落地。
2. **动作逻辑抽成纯函数，不与 CodeMirror 耦合**：粗体、标题、表格等语义本质是「选区 → 替换文本」的字符串变换，抽到 `utils/editor-actions.ts` 后可在无 DOM 环境直接断言（`check:editor` 25 条），也让内置按钮与插槽扩展共用同一套「替换选区」语义。
3. **CodeMirror 生命周期独立成 composable**：`MarkdownEditor.vue` 需同时承担工具栏交互、文件上传、插槽消费三件事，若内联 CodeMirror 初始化细节会超 300 行（前端规则 §13）。`useCodeMirror.ts` 只管实例与选区，不含业务语义。
4. **用 `Compartment` 隔离可重配置扩展**：只读态、占位提示各自独立成槽位，props 变化时只重配置对应槽位，不重建 `EditorView` —— 重建会丢失光标位置与撤销栈。
5. **插槽扩展与内置动作产出统一为「替换选区」**：插槽的 `execute(context)` 返回字符串，内置动作返回 `TextEdit`（文本 + 光标落点），两者在编辑器组件内统一转成 `replaceSelection`。扩展作者无需关心编辑器实现。
6. **上传成功后把 `http_path` 直接写进 Markdown 源码**（§6.5.5）：图片写 `![名](http_path)`，其他文件写 `[名](http_path)`。`http_path` 是后端返回的带鉴权下载路径，源头正确，前端不做重写。
7. **上传走 `http` 实例而非裸 XHR**：复用请求拦截器（自动带 CSRF Token）与 `withCredentials`（会话 Cookie），否则私有库上传会 403；`onUploadProgress` 在浏览器底层同样是 XHR 的 upload 事件，进度反馈不需额外依赖。
8. **文件选择框常驻 DOM**：用组件内的隐藏 `<input type="file">` 而非临时创建的元素，保证自动化测试与无障碍场景都能稳定拿到它。

**实测结果**

- `npm run check:editor`：**25 条断言全部通过**（行内包裹 4 + 行首前缀 4 + 插入类动作 8 + 内置动作表 5）。
- 浏览器实测（`/__components` 组件自测页）：
  - 工具栏 13 个内置按钮全部渲染，图标正常；
  - 选中文本后点「粗体」→ 文本被 `**` 包裹；再点一次 → 解包（不叠加符号）；
  - 无选区时点「粗体」→ 插入 `****`，光标落在中间；
  - 13 个按钮逐个点击均无异常（批量点击后内容正确累积）；
  - 插槽扩展：运行期 `registerToolbar()` 注册后按钮**实时出现**（`registryVersion` 生效），点击后正确插入 Mermaid 代码块。
- `npm run type-check` / `lint` / `build` 全部通过；新增/改动文件均 < 300 行。

**与设计的偏差**

1. **原设计只写了「CodeMirror + 工具栏」，未定义动作层**：本轮新增 `utils/editor-actions.ts` 作为动作的唯一来源。理由是「工具栏按钮的语义」是产品逻辑而非编辑器细节，混进组件会让组件承担两件事。
2. **工具栏在 `components/` 下而非 `components/editor/` 子目录**：项目当前的组件目录是平铺结构（F5/F8/F9 各一个文件），新增子目录会与既有约定不一致。`EditorToolbar.vue` 与 `MarkdownEditor.vue` 同级即可。
3. **未引入 CodeMirror 的搜索面板与多光标编辑**：`@codemirror/search` 未加入依赖。当前场景（单人编辑文档）不需要，若后续需要文档内搜索再按需引入。

**遗留待办**

- F12：编辑页接线（已完成，见 F12 记录） → **已解决**（见 F12 记录）
- F13：历史抽屉接入后，编辑页顶部「历史版本」按钮可从占位提示改为打开抽屉 → **已在 F13 完成**
- 代码块「复制按钮」仍未实现（原型有），需在 `MarkdownViewer` 基础上加事件委托，或由渲染管线输出复制按钮 → **已解决**（F17：`utils/markdown.ts` 的 fence 规则输出按钮，`MarkdownViewer.vue` 事件委托处理）
- `EditorToolbar.vue` 的 `selection` prop 当前仅用于内置动作计算，插槽扩展通过 `EditorContext.selection` 自行取用，两处取值的时序需保证一致（当前由 `updateListener` 的 `selectionSet` 驱动，无问题） → **保留**（2026-11-29 复核：见 §5.4 的 D-5）

### F12 编辑页（2026-11-27）

**完成内容**

| 文件 | 职责 |
|---|---|
| `frontend/src/composables/useEditor.ts` | 编辑页业务逻辑：加载 / 改名 / 保存 / 冲突处理 / 发布 / 离开确认 |
| `frontend/src/views/EditorView.vue` | 编辑页：三栏布局编排、状态栏、路由与文档联动 |
| `frontend/src/stores/document.ts` | `loadDocument` 重置 `lastSavedAt`（切换文档不沿用上一个文档的保存时间） |

**关键决策**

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

**实测结果**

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

**与设计的偏差**

1. **原型的「历史版本」按钮在编辑页顶栏未实现**：属 F13 范畴，当前编辑页未提供该按钮（阅读页的「查看历史版本」仍是占位提示）。
2. **原型的编辑区是纯 textarea，实现为 CodeMirror**：功能更强（语法高亮、撤销栈、括号闭合、代码补全），但视觉上与原型的等宽 textarea 略有差异，属可接受的产品升级。
3. **预览栏默认展示，可通过顶栏按钮关闭**：原型的预览栏是固定的。做成可切换是因为小屏（≤1024px）下预览栏已按响应式隐藏，显式开关让用户能主动收起。
4. **未实现「上传进度百分比」的细粒度展示**：进度已在编辑器底部显示百分比（`onUploadProgress`），但未做进度条。
5. ~~**未接入 `GET /api/spaces/{key}/attachments` 的附件列表**：F11 只做「上传后插入 Markdown」，附件的浏览与删除属独立能力，暂未纳入本轮。~~ → **已在 §5.4 A-10 完成**（新增 `EditorAttachmentDrawer.vue`，按 `document_id` 拉取附件列表并支持删除）

**遗留待办**

- F13：历史抽屉接入后，编辑页可加「历史版本」入口，并在冲突时提供「与该版本对比」 → **已在 F13 完成**（编辑页顶栏加时钟图标入口，恢复后编辑器与版本号同步刷新）
- ~~后端：`DocumentOut` 建议补 `modify_name`（最后编辑人），以匹配原型的页脚信息~~ → **已解决**（后端 `DocumentOut` 新增 `modify_name`，来源为 `Document.modifier` 关系的昵称 / 账号；前端 `ReaderArticle.vue` 页脚已展示「最后编辑人」）
- F16：移动端把左侧文档树改为抽屉式（左滑出） → **已在 F16 完成**（`EditorView` 用 `MobileSidebarDrawer` 承载树）
- 部署：`enable_export=false` 时前端不显示导出按钮；开启后需确认中文字体路径（§6.5.11）

---

### F13 历史抽屉（2026-11-28）

**完成内容**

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

**关键决策**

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

**实测结果**

- `npm run check:history`：**34 条断言全部通过**（列表结构 / 详情 / 对比方向 / 恢复后内容与版本号 / 删除后总数 / 游客只读与写操作被拒）。
- 浏览器实测（后端 `uvicorn` + 前端 `vite dev` 同跑，登录 `f13demo`）：
  - **阅读页**：点「查看历史版本」→ 抽屉打开，列表显示 3 个版本（操作类型 / 时间 / 版本号 / 操作人）；选中某条 → 下方显示该版本 Markdown 渲染正文；
  - **对比**：点「对比」→ 面板切换为 diff 视图，14 行差异（insert 绿 / delete 红），与后端 `DiffOut.added / removed` 一致；
  - **恢复**：弹确认框（文案含「当前内容会先被存为一条历史版本」）→ 确认后正文回到第二版、版本数 3 → 4、提示「已恢复到该历史版本」；
  - **删除**：弹确认框 → 确认后版本数 4 → 3、提示「历史版本已删除」；
  - **游客态**：抽屉只显示「对比」，不显示「恢复 / 删除」；游客直接调删除接口被后端拒绝（401/403）；
  - **编辑页**：顶栏时钟图标 → 抽屉打开；恢复后编辑器内容同步为第二版，状态栏版本号从 4 刷新为 5、字数 47。
- `npm run type-check` / `lint` / `build` 全部通过；新增/改动文件均 < 300 行。

**与设计的偏差**

1. **抽屉宽 760px 而非全屏**：原设计未规定宽度。当前取 760px —— 差异视图需要足够的横向空间展示行号与长行，但全屏会遮挡正文失去参照。
2. **列表为「选中文本行」而非整行可点**：行内嵌了「对比 / 恢复 / 删除」三个操作按钮，整行可点会导致误触。点击区域限定在左侧文本块。
3. **未实现「恢复前预览该版本全文」**：详情面板已能预览，点击「恢复」时不再二次展示全文 —— 内容已在详情面板中可见，再弹一次是重复。
4. **分页用「加载更多」而非独立分页器**：抽屉空间有限，且历史版本通常在 20 条以内。后端接口本身支持 `page` / `page_size`，需要时可换成 `el-pagination`。
5. **未实现「任意两个历史版本互相比」**：后端 `compare` 接口固定「历史版本 vs 当前内容」，前端不额外实现（后端 B9 已明确此边界）。

**遗留待办**

- F14：后台页可展示历史版本总量（复用 `AdminStatsOut.history_count`） → **已在 F14 完成**（统计概览的「文档」卡片副标题显示「历史 N」）
- ~~后端：`DocumentOut` 仍缺 `modify_name`（最后编辑人），阅读页页脚无法显示编辑者~~ → **已解决**（`DocumentOut` 新增 `modify_name`，取 `Document.modifier` 的昵称 / 账号）
- ~~后端：`compare` 只能对比「历史版本 vs 当前内容」，不支持两版本互比~~ → **已解决**（后端新增 `GET /api/spaces/{key}/documents/{id}/compare?base_history_id=&target_history_id=`，可对比任意两个历史版本）
- ~~后端：历史列表固定按 `history_id` 倒序，不支持按修改人 / 时间排序~~ → **已解决**（历史列表接口支持 `order_by` / `order` / `modify_at` 查询参数）
- F16：抽屉在窄屏（≤768px）需改为全屏宽度，否则 760px 会超出视口 → **已在 F16 完成**（`HistoryDrawer.vue` 窄屏下 `size="100%"`）

---

### F14 后台管理页（2026-11-28）

**完成内容**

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

**接口覆盖对照（§6.5.1 后台 11 个接口）**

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

**关键决策**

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

**实测结果**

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

**与设计的偏差**

1. **后端无「删除用户」接口**：后端 B13 的用户管理只提供新建 / 启用禁用 / 重置密码，没有删除（账号注销涉及数据归属，比停用复杂得多）。前端据此不提供「删除用户」入口，改用「禁用」停用账号。自测脚本的清理动作也改为「禁用」而非删除。
2. **配置项以「可编辑项表单 + 只读项表格」两段呈现**：后端返回的配置里既有可改项（站点名、公告、开关）也有只读项（如 `default_cover` 之外的系统项）。若全部渲染成表单，只读项会给用户「能改」的错觉。分段呈现更诚实。
3. **统计概览放在页头而非独立 Tab**：原设计把「统计」作为一个 Tab，本实现放在页头卡片区 —— 统计是全局概览，放在 Tab 里会被折叠掉，且与「重建索引」按钮同处页头更符合操作直觉。
4. **日志 Tab 不用 `el-date-picker` 的默认快捷筛选**：只提供起止时间范围与操作名关键字，后端接口只支持这两个维度，前端不虚构后端不支持的筛选项（如按用户筛选的输入框在接口不支持时只会静默失效）。
5. **未展示后端插件清单（`GET /api/plugins`）**：F1 遗留待办提到「后台页可展示插件清单」。本轮未做 —— 插件清单属于「系统信息」，与后台的四组管理职责不同，且当前插件只有 3 个内置实现，展示价值有限。待 F15 设置页或后续「系统信息」区再补。 → **已解决**（后台页新增独立「插件」Tab，展示 renderer / storage / exporter 三类插槽的注册快照）
6. **「保存配置」按钮在无改动时禁用**：初版无条件可点，保存会把全部 9 个可编辑项重写一遍（后端日志留下 `keys=` 一长串），既无意义又会增加写冲突面。改为逐项比对服务端值、无差异时禁用按钮。代价是用户改了值又改回原样时按钮也是禁用的 —— 这与「无改动」的语义一致，是可接受的。

**本轮修复的真实缺陷（浏览器 / 自测发现，非代码审查可察觉）**

1. **`AdminLogsTab.vue` 的 `</style>` 被误写成 `</script>`**：整个 `<style>` 块被解析成脚本内容，导致 Vite 编译报「Element is missing end tag」，**后台页完全白屏**。`vue-tsc` 与 `eslint` 都不报错（前者只做类型检查，后者不解析模板）—— 只有实际跑起来才暴露。故 F14 的验证必须包含浏览器实测，不能只靠类型检查。
2. **`AdminOptionsTab.vue` 的 MB 换算提示永远不显示**：说明文案与 MB 换算用了 `v-if` / `v-else-if` 串联，而 `max_upload_size` 恰好**有**自己的说明文案（「单位为字节；修改后立即生效」），于是永远走不到 MB 分支。改为两个独立的 `v-if` 同时展示。
3. **`HistoryDetailPanel.vue` 漏写 `<script setup lang="ts">` 开头标签**：从 `HistoryDrawer.vue` 拆分时只复制了脚本体的注释开头，导致整个文件被当成模板解析，读历史版本的页面同样白屏。**拆分后必须逐个文件检查 SFC 块结构**（脚本 → 模板 → 样式），不能只依赖 `vue-tsc`。

**遗留待办**

- F14：设置页（个人资料 / 修改密码 / 头像）尚未开发 → **已在 F15 完成**（资料只读展示 + 修改密码；头像上传后端无接口，未提供入口）
- F16：移动端适配尚未开发；后台页的统计卡片与四 Tab 表格在窄屏下需改为单列 → **已在 F16 完成**（统计卡片单列 + 表格包 `.pd-table-scroll` 横向滚动）
- ~~后端：`GET /admin/logs` 不支持按 `user_id` 筛选，前端日志 Tab 因此只有操作名与时间范围两个筛选维度~~ → **已解决**（后端 `GET /admin/logs` 新增 `user_id` 查询参数，前端 `AdminLogsTab.vue` 加了用户下拉筛选）
- ~~后端：无可删除用户的接口，账号只能停用不能注销~~ → **已解决**（后端新增 `DELETE /api/admin/users/{member_id}`，删除时把空间 / 文档 / 历史归属改挂到操作管理员，避免孤儿数据；前端 `AdminUsersTab.vue` 加了「删除」入口）
- ~~后端：`AdminStatsOut` 无「本月新增」类指标，统计卡片只有 5 项累计值~~ → **已解决**（`AdminStatsOut` 补 `new_user_count` / `new_space_count` / `new_document_count`，前端 `AdminStatsCards.vue` 展示「本月 +N」）
- ~~部署：`md_options.admin_accounts` 是后台准入的唯一依据，新增管理员必须改数据库（`python scripts/add_test_admin.py <账号>`），无界面入口~~ → **已解决**（后端新增 `PUT /api/admin/users/{member_id}/admin` 授予 / 撤销管理员资格，前端 `AdminUsersTab.vue` 加了「设为管理员 / 取消管理员」入口）
- ~~前端规则 §13 的行数上限（**已回归**）：**F13–F16 新增与改动的文件已全部达标**，早前模块的遗留超限文件已在 F16 收尾时一并拆分：`LoginView.vue` 443→258 行（拆出 `LoginForm.vue` / `RegisterForm.vue` + `utils/login-rules.ts`）、`EditorView.vue` 418→270 行（拆出 `EditorPageBar.vue` / `EditorPreviewPane.vue` + `views/editor-view.css`）、`ReaderView.vue` 325→268 行（拆出 `views/reader-view.css`）、`MarkdownEditor.vue` 309→205 行（拆出 `composables/useAttachmentUpload.ts`）。**当前 `src/` 下所有 `.vue` 文件均 < 300 行。**~~ → **已解决**（2026-11-29 复核 + §5.4 A-7 完成：`MarkdownViewer.vue` 472→130 行、`HomeView.vue` 312→240 行、`EditorView.vue` 362→290 行，**当前 `src/` 下所有 `.vue` 文件均 < 300 行**）

---

### F15 设置页（2026-11-28）

**完成内容**

| 文件 | 职责 |
|---|---|
| `frontend/src/composables/useProfile.ts` | 设置页业务逻辑：拉取资料 / 修改密码 + 密码强度规则（`passwordProblems`） |
| `frontend/src/views/ProfileView.vue` | 页面编排：资料卡 + 密码卡 |
| `frontend/src/components/ProfileInfoCard.vue` | 个人资料卡（只读展示：头像 / 账号 / 昵称 / 邮箱 / 手机 / 状态 / 注册时间 / 最近登录） |
| `frontend/src/components/ProfilePasswordCard.vue` | 修改密码表单（当前密码 / 新密码 / 确认密码 + 强度指示 + 客户端校验） |
| `frontend/scripts/check-profile.ts` | 联调自测脚本（31 条断言） |
| `frontend/package.json` | 新增 `check:profile` 脚本 |

**接口覆盖对照（§6.5 后端 B4 认证接口）**

| 接口 | 前端调用处 | 覆盖 |
|---|---|---|
| `GET /auth/me` | `useProfile.loadProfile` → 资料卡 | ✅ |
| `PUT /auth/password` | `useProfile.changePassword` → 密码卡 | ✅ |
| `PUT /auth/profile`（更新资料） | — | ❌ **后端无此接口** |
| `POST /attachments`（头像上传） | — | ❌ **后端无头像专用接口，且附件为文档级** |

**关键决策**

1. **资料卡做成只读，不虚构「保存资料」入口**：后端 `/auth` 下只有 `login` / `logout` / `me` / `register` / `password` / `csrf` 六个端点，**没有**「更新个人资料」的接口。若前端渲染一个资料编辑表单，提交必然 404 / 405 —— 这类「点了才报错」的入口比不做更糟。故资料只读展示，并在卡片底部明确说明「资料由管理员在后台维护，可修改密码」。
2. **头像显示图片或首字母缩写，不提供上传入口**：后端无头像上传接口（`/attachments` 绑定的是文档库 + 文档，不是用户）。`MemberOut` 里若无头像 URL，则用账号首字母生成首字母头像，保证卡片不留空洞。
3. **密码强度规则与后端 `core/identity.py` 对齐**：长度 8~64 位、至少含一个字母与一个数字。规则抽成纯函数 `passwordProblems()`，可在无 DOM 环境直接断言（`check:profile` 依赖这一点）。
4. **前端预校验不替代后端**：前端校验只为提前反馈，**后端仍是唯一判定方**。前端额外拦下「新旧密码相同」这一条 —— 后端也会拒，但拦在前面能省一次请求。
5. **页面级错误与密码错误分两个状态**：资料加载失败是页面级（展示为警示条），密码修改失败是表单级（展示在表单下方）。共用一个 `error` 会让「资料没加载出来」覆盖掉「密码错误」这种更具体的提示。
6. **`errorStatus` 单独保留 HTTP 状态码**：`useProfile` 捕获 `(err as { status?: number })?.status`，用于区分 401（未登录 → 由 http 拦截器统一跳登录页）与其它失败。初版只存了文案，导致自测脚本无法断言 401 分支 —— 这是 `check:profile` 首次失败的原因。
7. **拆分到 300 行以内**：`ProfileView.vue` 只做编排，资料卡与密码卡各自独立。

**实测结果**

- `npm run check:profile`：**31 条断言全部通过**（资料字段解析 / 密码强度四条规则 / 客户端校验拦下弱密码与不一致密码 / 后端错误文案透传 / 修改密码后用新密码可登录 / 游客 401 分支）。
- 浏览器实测：设置页展示资料卡（账号 / 昵称 / 邮箱 / 状态标签 / 注册时间 / 最近登录）与密码卡；弱密码提交被前端拦下并给出具体原因；新密码与确认密码不一致被拦下；修改成功后提示「密码已修改」并清空表单；用新密码可重新登录、用旧密码被拒。
- 全部自测脚本通过；`type-check` / `lint` / `build` 通过；新增文件均 < 300 行。

**与设计的偏差**

1. **未实现「编辑个人资料」与「上传头像」**：后端无对应接口，属后端能力缺口而非前端取舍。补齐需后端新增 `PUT /auth/profile` 与 `POST /auth/avatar`。
2. **未展示后端插件清单（`GET /api/plugins`）**：F14 遗留待办提到可放在「系统信息」区。设置页是面向普通用户的，与插件清单的受众不符，本轮仍放在 F14 遗留。 → **已解决**（最终放在 F14 的后台「插件」Tab —— 后台才是管理员受众）
3. **资料卡的「昵称 / 邮箱 / 手机」为只读文本**：真实产品里这些通常是用户可改的，此处受限于后端接口能力。

**遗留待办**

- 后端：新增 `PUT /auth/profile`（改昵称 / 邮箱 / 手机）与 `POST /auth/avatar`（头像上传），补齐后前端资料卡可改为可编辑 → **已解决**（后端已新增 `PUT /api/auth/profile`、`POST /api/auth/avatar`、`GET /api/auth/avatar/{member_id}`、`DELETE /api/auth/avatar`；前端 `ProfileEditCard.vue` 已落地可编辑资料卡 + 头像上传）
- F16：`ProfileInfoCard` 在窄屏下的字段排列已按单列处理，无需额外改造 → **已解决**（2026-11-29 复核：`ProfileInfoCard.vue` 的 `@media (max-width: 768px)` 已改单列）

---

### F16 移动端适配（2026-11-28）

**完成内容**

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

**关键决策**

1. **断点定义集中在 `useResponsive` 一处**：前端规则 §7.2 已规定 `768 / 1024 / 1440` 三个断点，但 CSS 与 JS 各写一套会漂移。`BREAKPOINTS` 常量是唯一来源，CSS 侧通过 `variables.css` 的同名变量对齐。
2. **用 `matchMedia` 而非监听 `resize`**：断点判定只在跨过阈值时需要重算，`resize` 事件高频触发会浪费；`matchMedia` 在浏览器内部已做节流，且能精确在跨过 768 / 1024 时回调。
3. **`matchMedia` 缺失时判为宽屏**：`useResponsive` 检测 `typeof window.matchMedia === 'function'`，非浏览器环境（SSR / 自测脚本）退化为宽屏而非抛异常 —— 自测脚本因此能在 Node 环境直接跑断点边界断言。
4. **侧栏抽屉化只在 ≤768px 生效**：平板（768–1024px）保留常驻侧栏。理由是 768px 以上的宽度够放 280px 侧栏，抽屉化反而增加一次点击。
5. **编辑页窄屏用「分时显示」而非并排**：并排会让编辑器与预览各只剩半个屏宽 —— CodeMirror 的编辑体验与预览的可读性都不可接受。改为两者共用同一区域，顶栏按钮切换「编辑 / 预览」两种视图。
6. **分时显示用 props 控制而非 CSS 类**：`.is-hidden-mobile` 这类 scoped 样式类对**子组件的根元素**无效（scoped 会加上父组件的属性选择器，子组件根元素不带该属性）。改为给 `EditorPreviewPane` 传 `hidden` prop，由组件自身的 scoped 样式处理 —— 这是一处只有实际渲染才能发现的问题。
7. **抽屉宽度按断点切换而非固定**：历史抽屉桌面端 760px（差异视图需要横向空间），窄屏下 100%，否则会超出视口。
8. **后台表格用横向滚动而非改列**：四个 Tab 的表格字段多（用户表 8 列、日志表 5 列），窄屏下改成单列会失去表格的对比性。实测发现 `el-table` 自身已内置 `el-scrollbar` 横向滚动（用户表内容宽 890px > 容器 341px 时可横向滑动），因此**不需要**额外包裹 `.pd-table-scroll` 也能滚动。外层包裹只作为兜底（防止 Element Plus 版本差异导致表格撑破页面），实测页面 `scrollWidth === clientWidth`，无横向溢出。
9. **`is-hidden-mobile` 在父组件内仍可用**：编辑器区（`.pd-editor-page-editor`）是 `EditorView` 自己的元素，scoped 样式对它有效 —— 只有子组件根元素才有上面的问题。

**实测结果**

- `npm run check:responsive`：**25 条断言全部通过**（768 / 768+1 / 1024 / 1024+1 四个边界值 → 断点映射正确、互斥不重叠、无 `matchMedia` 时判宽屏且不抛异常）。
- 浏览器实测（375px 视口 iframe 内嵌实测 + 973px 桌面视口）：
  - **375px**：顶栏搜索折叠为图标按钮（`display: flex`，搜索框 `display: none`，点开展开整行输入框）；阅读页左侧树收进抽屉（顶栏目录按钮唤出，抽屉宽 306px，内含文档树，选中文档后自动收起）；编辑页同样抽屉化，编辑器与预览分时切换（默认编辑器 `flex` / 预览 `none`，点击后编辑器 `none` / 预览 `flex` 且预览占满 373px）；后台页用户表内容宽 890px > 容器 341px，`el-table` 内置 `el-scrollbar` 提供横向滑动；页面 `scrollWidth === clientWidth`，无横向溢出。
  - **973px**：阅读页左侧树常驻（抽屉关闭）、右栏 TOC 隐藏；编辑页预览栏隐藏（≤1024px），顶栏按钮可手动打开。
- 全部自测脚本通过：`check:registry`（9）/ `check:api`（68）/ `check:stores`（52）/ `check:tree`（13）/ `check:editor`（25）/ `check:markdown`（67）/ `check:history`（34）/ `check:admin`（50）/ `check:profile`（31）/ `check:responsive`（25）。
- `npm run type-check` / `lint` / `build` 全部通过；`src/` 下所有 `.vue` 文件均 < 300 行。

**与设计的偏差**

1. **未做移动端手势（滑动边缘唤出抽屉）**：当前通过顶栏按钮唤出抽屉。加手势需处理与 CodeMirror 横向滚动的冲突，收益不抵复杂度。
2. **未做移动端专属底部导航栏**：原型未给出，移动端沿用顶栏导航。
3. **编辑器预览在窄屏是「切换」而非「上下分栏」**：分栏在 375px 宽度下两边都过窄。
4. **首页栅格在窄屏降为单列而非两列**：375px 下两列每列约 170px，卡片内的标题与摘要会被截断。

**遗留待办**

- ~~后端：`logo` / `default_cover` 指向的 `/static/images/*` 未挂载静态资源，前端目前自带兜底，不消费后端配置值~~ → **已解决**（后端已挂载 `/static` 并落地默认 SVG 资源；前端仍自带兜底，两者并存不冲突）
- ~~后端：`markdown_theme` 是文档级字段，若要支持「按站点切换 Markdown 主题」需前端读取该字段并映射到渲染器的 class~~ → **已解决**（前端新增 `utils/theme.ts` 把 `theme__light` / `theme__dark` / `theme__gray` / `theme__sepia` 映射为 `pd-theme-*` class，配合 `assets/styles/markdown-theme.css` 实现文档级主题；站点级主题由 `md_options.markdown_theme` 决定默认值）
- 部署：`xhtml2pdf` + `reportlab` 与中文字体未确认，导出 PDF 在窄屏与生产环境下均未验证

---

### F17 遗留待办收口（2026-11-28）

**收口背景**

F13–F16 完成后，`docs/ARCHITECTURE.md` 各模块的「遗留待办」里仍有 12 条未闭环的条目。后端模块（B1–B14）已开发完毕，因此本轮把**所有指向后端的待办补齐**，并同步落地前端入口。

**后端新增能力**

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

**前端新增能力**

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

**关键决策**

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

**测试与验证**

- 后端新增测试：`tests/test_profile_api.py`、`tests/test_document_modify_name.py`、`tests/test_admin_pending_api.py`、`tests/test_history_compare_api.py`。
- 后端全量：`pytest` **全部通过**（`ruff check` 亦全绿）。
- 前端：`npm run type-check` / `lint` 通过；全部自测脚本通过 —— `check:registry`（9）/ `check:api`（68）/ `check:stores`（52）/ `check:tree`（13）/ `check:editor`（25）/ `check:markdown`（67）/ `check:history`（34）/ `check:admin`（50）/ `check:profile`（31）/ `check:responsive`（25）。
- `src/` 下所有 `.vue` 文件仍 < 300 行（前端规则 §13）。

**遗留待办**

- 部署：`xhtml2pdf` + `reportlab` 与中文字体未确认，导出 PDF 在生产环境下未验证
- 部署：`PER_DOC_STATIC_DIR` 指向的运行期目录需保证可写，否则静态资源播种失败（日志会给出告警，不影响主流程）
- ~~后续：存量 435 篇文档的 golden 基准文件尚未补齐（B8 / B10 遗留项），补齐后可用于渲染与检索的一致性回归~~ → **已在 §5.4 A-8 完成**（60 篇存量文档的 golden 基准已生成并纳入 pytest 回归）

---

### R1 全量梳理与修复（2026-11-29）

**背景**

前后端模块开发完毕（B1–B15 / F1–F17）后，做一次整体梳理：框架逻辑成文、启动前后端实测、清理中间产物。
本轮定位并修复了 **2 个会导致前端完全不可用的问题**。

#### R1.1 白屏修复：模块顶层取 store（Pinia 未安装）

**现象**

前端 dev server 正常启动、页面能返回 HTML，但浏览器里 `#app` 恒为空 —— **整站白屏**。

**根因**

```text
main.ts
  ├─ import router from './router'      ← 模块在此刻被求值
  │     └─ const appStore = useAppStore()   ← ❌ 顶层调用
  └─ app.use(pinia)                     ← Pinia 到这里才安装
```

`router/index.ts` 在模块顶层调用 `useAppStore()`，而该模块在 `main.ts` 的 **import 阶段**就被求值 ——
此时 `app.use(pinia)` 尚未执行，`getActivePinia()` 返回空，抛出：

```text
[🍍]: "getActivePinia()" was called but there was no active Pinia.
```

模块求值抛错 → `main.ts` 整个 import 链中断 → `app.mount('#app')` 永不执行 → 白屏。

浏览器实测确认报错位置为 `src/router/index.ts:78`（即顶层 `const appStore = useAppStore()`）。

**修复**

把「站点名异步到达后重刷标题」的监听改为**由 main.ts 在 Pinia 安装后显式安装**：

| 文件 | 改动 |
|---|---|
| `frontend/src/router/index.ts` | 移除顶层 `useAppStore()`；新增导出函数 `installSiteNameWatcher()` |
| `frontend/src/main.ts` | 在 `app.use(pinia)` 之后调用 `installSiteNameWatcher()` |

**影响面排查**：全仓扫描 `useXxxStore()` 的顶层调用，只有 `router/index.ts` 一处越界。
其余均在组件 `<script setup>`（组件实例化时 Pinia 必然已安装）或函数体内。

#### R1.2 编辑页构建失败：`EditorAttachmentDrawer.vue` 丢失 `<script setup>` 开标签

**现象**

`npm run build` 失败：

```text
[vite:vue] src/components/EditorAttachmentDrawer.vue (30:39): Element is missing end tag.
```

**根因**

该文件开头的 `<script setup lang="ts">` **开标签整行丢失**，只剩 `</script>` 闭标签。
`@vue/compiler-sfc` 解析时把整个文件当成模板，扫到 `</script>` 之外的 `<` 即报缺结束标签。

该文件未被 Git 跟踪（`git cat-file -e HEAD:...` 报 `exists on disk, but not in HEAD`），
所以是某次编辑事故导致、且未被版本控制捕获。

**修复**：补回 `<script setup lang="ts">` 开标签。全仓扫描确认**仅此一个文件**受影响。

#### R1.3 框架逻辑成文

新增 `per_doc/FRAMEWORK.md` —— 面向接手者的整体框架与运行逻辑说明：

| 章节 | 内容 |
|---|---|
| §1 | 目录结构与职责边界 |
| §2 | 后端：启动序列 / 请求分层 / 认证安全 / FTS5 检索 / 数据模型 |
| §3 | 前端：启动序列 / 引导与守卫 / HTTP 层 / 状态层 / 路由 / Markdown 渲染 |
| §4 | 前后端交互契约（59 个接口 + 3 个接入陷阱 + 状态码口径） |
| §5 | 扩展插槽（后端 7 个 + 前端 3 个） |
| §6 | 核心不变式 |
| §7 | 本地运行与自测命令 |
| §8 | 配置速查 |
| §9 | 与 MinDoc 存量系统的关系 |

#### R1.4 清理中间产物

| 类别 | 删除内容 |
|---|---|
| 临时冒烟脚本 | `backend/scripts/_e2e_smoke.py`（文件头自述「临时…之后删除」）、`smoke_b7.py` ~ `smoke_b14.py`（8 个模块开发期临时脚本） |
| 临时前端脚本 | `frontend/scripts/_f13demo.ts`（「临时」数据准备脚本） |
| 运行日志 | `backend/backend*.log`（9 个）、`backend/dev_api*.log`（2 个）、`frontend/dev*.log`、`frontend/data_vite*.log`、`frontend/vite.f13*.log` |
| 运行期残留 | `backend/data/_uvicorn_*.log`、`_uvi_*.log`、`_b10_migrate_test.db`、`backend/data/uploads/`（冒烟测试上传物） |
| 工具缓存 | `backend/.mypy_cache/`、`.pytest_cache/`、`.ruff_cache/`、全部 `__pycache__/`、`frontend/dist/` |

**保留**（均为项目代码或长期资产）：

- `backend/scripts/`：`init_db.py`、`migrate_legacy_data.py`、`migration/` 子包、`verify_migration.py`、`evaluate_search.py`、`generate_golden.py`、`rebuild_search_index.py`、`add_test_admin.py`、`count_legacy_todos.py`
- `frontend/scripts/`：10 个 `check-*.ts` 自测脚本 + `cookie-jar.ts` / `dom-setup.ts`（被 check 脚本引用）
- `backend/tests/`：全部单测 + `fixtures/golden/` 基准文件（回归依赖）
- `backend/data/per_doc.db`：运行期数据库（`.gitignore` 已忽略）
- `prototype/`：HTML 原型（评审用，`ARCHITECTURE.md` §7 目录交付物有登记）

#### R1.5 验证结果

| 项 | 结果 |
|---|---|
| 后端 `pytest tests` | ✅ 全量通过 |
| 前端 `npm run type-check` | ✅ 通过 |
| 前端 `npm run lint` | ✅ 通过 |
| 前端 `npm run build` | ✅ 构建成功（R1.2 修复后） |
| 前端 10 个 `check:*` 自测脚本 | ✅ 全部通过（367 条断言） |
| 浏览器实测：注册 → 登录 → 建库 → 建文档 → 编辑保存 → 阅读渲染 → 搜索 → 历史版本 | ✅ 全流程通过 |
| 浏览器实测：后台页（5 Tab + 统计）/ 个人设置页 / 附件抽屉 | ✅ 全部正常渲染 |
| FTS5 检索 | ✅ `engine: "fts"`，命中新建文档 |
| 插件清单 `GET /api/plugins` | ✅ `renderers: [markdown-it]` / `exporters: [pdf]` / `storages: [local-fs]` |

---

### R3 编辑页输入回滚与卡顿修复（2026-11-30）

**背景**

用户反馈：进入 Markdown 编辑页后在线编辑出现卡顿；录入字符无效
（写入后自动清除，需要再写一次）；回车与删除键失灵
（当时生效，但立马恢复，需要重新按一次）。

**定位结论**：这不是编辑器渲染慢，而是**状态回写竞态** ——
服务端返回的**旧快照**覆盖了用户正在编辑的草稿。

#### R3.1 根因：保存响应无条件写回草稿

时间线（用户持续打字时）：

| 时刻 | 事件 | draft 内容 | 编辑器可见内容 |
|---|---|---|---|
| T0 | 用户输入 `abc` | `abc` | `abc` |
| T0+500ms | 防抖触发自动保存，**请求体快照 = `abc`** | `abc` | `abc` |
| T0+600ms | 用户又输入 `d`，此时请求在途 | `abcd` | `abcd` |
| T0+700ms | 响应返回，body 里 `markdown` 是 **`abc`** | 被改回 `abc` | — |
| T0+700ms | 编辑器 watch 发现不一致 → `setValue('abc')` | `abc` | **回到 `abc`，`d` 被抹掉** |

回车 / 删除键失灵是同一机制：按键先改变了 CodeMirror 文档，
随后在途的保存响应把内容回滚 —— 视觉上就是「生效了但马上又回去了」。

#### R3.2 修复方案

| 层 | 改动 | 文件 |
|---|---|---|
| 判定 | 新增纯函数 `resolveDraftSync`：用**本地修订号**判定「保存期间用户是否又改过」 | `frontend/src/utils/draft-sync.ts` |
| 状态层 | store 引入 `revision`；保存响应仅在「期间无新输入」时才接受服务端内容，否则只更新版本号、保留草稿 | `frontend/src/stores/document.ts` |
| 状态层 | 新增 `replaceDraftFromServer`：外部整体替换内容时推进修订号，避免在途响应覆盖 | `frontend/src/stores/document.ts` |
| 组件 | `MarkdownEditor` 用「最近一次 emit 的内容」识别回环，**移除布尔标记**（布尔标记在提前 return 分支不复位，会吞掉用户下一次真实输入） | `frontend/src/components/MarkdownEditor.vue` |
| 组件 | 预览渲染加 300ms 防抖，避免每次按键都跑完整渲染管线 | `frontend/src/components/EditorPreviewPane.vue`、`composables/useMarkdownRender.ts` |
| 性能 | CodeMirror 全文改为按 `update.changes` 增量维护，避免每次按键 O(n) 拷贝 | `frontend/src/utils/text-patch.ts`、`composables/useCodeMirror.ts` |
| 性能 | 自动保存走轻量接口（`lite=true`），不回传正文与渲染 HTML | `backend/app/api/documents.py`、`frontend/src/api/documents.ts` |
| 性能 | 后端仅在内容**真的变化**时才重渲染 HTML 与重建全文索引 | `backend/app/services/document_service.py` |
| 节奏 | 自动保存防抖 500ms → 1500ms | `frontend/src/stores/document.ts` |

#### R3.3 验证结果

| 项 | 结果 |
|---|---|
| `frontend/scripts/check-draft-sync.ts`（新增） | ✅ 11 条断言全通过 |
| `frontend/scripts/check-text-patch.ts`（新增） | ✅ 14 条断言全通过 |
| `frontend/scripts/check-stores.ts` | ✅ 54 条断言全通过（含「保存期间的新输入不被覆盖」用例） |
| 前端 `npm run type-check` / `npm run lint` | ✅ 通过 |
| 后端 `pytest tests` | ✅ 全量通过（含 lite 接口 5 条 + 不重渲染 2 条新用例） |
| 浏览器实测：连续中文输入 8 字 | ✅ 全部保留，无丢失 |
| 浏览器实测：4 秒网络延迟下按 Enter + 续写 | ✅ 回车未被撤销，字符全保留 |

---

### R2 启动脚本进程清理修复（2026-11-30）

**背景**

用户反馈：用 `./start.sh` 启动后能注册、登录、编辑文档；`Ctrl+C` 关闭时脚本打印
「正在停止服务… 已退出」，**但前端页面仍能打开、仍能编辑**。

定位结论：`start.sh` 的 `cleanup` 在 Windows（Git Bash）下**一个进程都没杀掉**，
但因为所有错误都被 `>/dev/null 2>&1` 吞掉，脚本照样打印「已退出」，
制造了「服务已停」的假象。

#### R2.1 根因：Git Bash 下的三套 PID 空间错配

Git Bash（MSYS2）同时存在两个 PID 空间：

- **MSYS PID** —— `ps` / `$!` 看到的进程号（如 271）
- **Windows PID** —— 任务管理器 / `taskkill` 认的进程号（如 16024）

两者**数值不同**。原实现叠加了三个坑：

| # | 坑 | 实测证据 | 后果 |
|---|---|---|---|
| 1 | `pgrep` 不存在 | Git Bash 下 `command -v pgrep` → MISSING（Git for Windows 不带 procps） | `kill_tree` 的子进程收集空转 |
| 2 | `ps -eo pid=,ppid=` 不支持 | 实测报 `ps: unknown option -- o` | 无法退化到 `ps` 解析父子关系 |
| 3 | `taskkill` 收到的是 MSYS PID | `kill -INT` 后 `taskkill //F //T //PID <MSYS_PID>` → `ERROR: The process "X" not found.`（exit 128） | native 进程一个没死，错误却被 `>/dev/null 2>&1` 吞掉 |

**为什么 MSYS 的 `kill` 也不行**：MSYS 的 `kill` 只作用于 MSYS 进程表里的包装进程，
native 进程（`node.exe` / `python.exe`）不在其可控范围内。
实测 `start_frontend` 的实际链路是 `bash → npm.cmd → cmd.exe → node.exe`，
`start_backend` 是 `bash → python.exe →(reloader)→ python.exe`——
真正在服务的是链路末端的 native 进程。

#### R2.2 修复策略：改以「端口」为锚点

真正在提供服务的进程，就是**监听端口的那个 native 进程**：

- vite 的 `node.exe`（监听 5173）
- uvicorn reloader 的**子进程**（监听 8281 的那个 `python.exe`，
  父进程只是 watcher）

所以清理改为「按端口反查 Windows PID → `taskkill /F /T`」，一击命中，
且天然覆盖「父进程已死、子进程变孤儿」的残留形态。

#### R2.3 改动清单

| 文件 | 改动 |
|---|---|
| `start.sh` | 见下方逐项说明 |

`start.sh` 的具体改动：

1. **新增 `IS_WINDOWS` 判定**（基于 `uname -s`，不依赖 `$OS`）；
2. **`windows_pid_on_port()`** —— `netstat -ano` 精确匹配「本地地址:端口 且 状态为 LISTENING」：
   - 只看**本地地址**列（第 2 列），避免误匹配到远端端口相同的连接行；
   - 状态列兼容中文系统（中文 locale 输出「侦听」而非 `LISTENING`）；
3. **`pid_on_port()`** —— 跨平台封装：Windows 走 `netstat`，类 Unix 走 `ss`（退化 `lsof`）；
4. **`child_pids()`** —— 放弃 `pgrep`，改用 `ps -W`（MSYS 唯一可用的父子关系来源，
   实测输出 PID / PPID / PGID / WINPID 四列）；
5. **`msys_to_windows_pid()`** —— `ps -W` 的 WINPID 列即 MSYS PID → Windows PID 映射；
6. **`taskkill_tree()`** —— 强杀并**输出结果**：
   - 成功 → `已结束 xxx（Windows PID n）`
   - `not found` → 视为正常（进程已自行退出），不算错误
   - 其他失败 → `warn` 打印 taskkill 原始输出，**不再静默吞掉**；
7. **`force_kill_windows()`** —— 两步走：
   - 第一步：按 MSYS PID 映射到的 Windows PID 杀整棵树（`/T` 连带杀 native 子进程）；
   - 第二步：按端口反查，补杀「已脱离进程树」的孤儿监听进程；
   - **不再**把 MSYS PID 直接喂给 `taskkill`（会误杀无关的 Windows 进程）；
8. **`verify_ports_released()`** —— 退出前校验端口确已释放，未释放则打印残留 PID
   与手动清理命令；**只校验本次实际启动过的端口**（`--backend-only` /
   `--frontend-only` 时不启动那一侧的端口可能属于别的程序）；
9. **新增 `STARTED_BACKEND_PORT` / `STARTED_FRONTEND_PORT` / `STARTED_ANY`**
   —— 记录「本次实际启动的端口」（可能是顺延后的值），供清理与校验使用；
10. **端口顺延时补提示** —— 明确告知「浏览器请改用新地址，旧页面仍在旧实例上」
    （旧页面继续对着旧实例编辑，会写入旧进程，存在数据错乱风险）；
11. **`cleanup` 未启动过服务时直接返回** —— 避免 `--help` 等路径打印误导性的「正在停止服务…」。

#### R2.4 验证结果

| 项 | 结果 |
|---|---|
| `bash -n ./start.sh`（Git Bash） | ✅ 语法通过 |
| 端到端：启动 → 确认 5173 / 8281 均 LISTENING | ✅ 两个端口都起来（Windows PID 2068 / 36144） |
| 端到端：发 SIGTERM → 退出 | ✅ `5173 -> ''`、`8281 -> ''`，两个端口**均已释放** |
| 孤儿进程专项：`setsid` 造出脱离进程树的监听进程 → 调 `force_kill_windows` | ✅ `已结束 端口 8281 上的服务（Windows PID 22864）`，端口释放 |
| 端口反查函数单测（135 / 5173 / 8281 / 9999） | ✅ 正确返回 PID，未占用端口返回空串 |
| `ps -W` 映射验证（MSYS 1137 → Windows 16024） | ✅ 映射正确 |
| `taskkill` 对不存在 PID 的返回 | `ERROR: The process "999999" not found.` / exit 128 → 已被识别为「已不在运行」 |
| 清理临时测试脚本 | ✅ `.tmp_port_test.sh` 已删除；验证后端口无残留 |

#### R2.5 与设计的偏差

1. **未采用 `Start-Process -PassThru` 直接拿 Windows PID**：该方案要求后端 / 前端都
   改为「不经过 `exec` 的间接启动」，会改变 `start.sh` 的进程模型；
   而「按端口反查」对两种启动方式都成立，且能顺带清理**上一轮遗留的孤儿**——
   这正是本 bug 的核心场景。代价是清理依赖 `netstat`（Windows 内置，无额外依赖）。
2. **保留了 `kill_tree` 的温和退出作为第一步**：端口强杀是「一击必杀」但不给
   uvicorn / vite 收尾时间（Vite 可能有未落盘的 HMR 状态）。
   先 TERM 再强杀，语义更干净。
3. **类 Unix 分支用 `ss` / `lsof` 反查 PID**：本次未在 Linux 实机验证
   （当前环境为 Windows + WSL2），代码路径按 `ss -ltnp` 的标准输出格式编写，
   属于「未经实机验证」的兜底路径。Windows 主路径已实测通过。

#### R2.6 遗留待办

**遗留待办**

- `start.sh` 的 Linux / macOS 分支（`pid_on_port` 走 `ss` / `lsof`）**未实机验证** → **保留**（Windows 为主用平台；如需 Linux 支持，后续在 Linux 环境补一次端到端验证）。
- `ss -ltnp` 的输出解析依赖 `pid=` 字段格式，在部分发行版上 `ss` 需要 root 才能看到 `pid=` → 非 root 时反查会失败并静默跳过（端口校验会报出残留 PID，不会误判为已释放）→ **保留**。

---

### R4 启动必重新登录 + 内容全站登录可见（2026-11-30）

**背景**

用户反馈：通过 `start.sh` 启动后，因为浏览器里存着上次的会话 Cookie，
**直接就进站了**，没有登录界面。要求「每次启动后必须显示登录界面」。

进一步确认需求为**方案 B**：
「每次重启服务后必须重新登录，且首页也必须登录才能进（游客完全不能浏览公开库）」。

**问题定位**

「重启后仍登录」的根因是**会话 Cookie 的有效期（7 天）远长于服务进程的生命周期**。
Cookie 本身签名有效，浏览器每次都自动带上，服务端自然认得出「这是上次那个登录用户」。

单纯「把有效期调短」不可行 —— 有效期还承担着「记住我」的语义，
调短会连带破坏正常使用的免登录体验。

**解决思路：把「进程实例」引入会话**

会话不只证明「你是谁」，还要证明「你是**这个服务进程**认的谁」。
给每个进程实例发一个唯一标识，写进会话负载；校验时不匹配就当作没登录。

```text
进程启动 → 生成实例标识 A → 登录 → Cookie = { member_id, csrf_token, login_at, instance_id: A }
进程重启 → 生成实例标识 B → 浏览器带旧 Cookie → instance_id A ≠ B → 判定未登录 → 401
```

#### R4.1 改动清单

| 层 | 文件 | 改动 |
|---|---|---|
| 后端 | `app/core/session.py` | 新增 `INSTANCE_ID_KEY` / `current_instance_id()` / `is_current_instance()`；会话负载写入 `instance_id` |
| 后端 | `app/core/config.py` | 新增 `session_instance_id`（对应 `PER_DOC_SESSION_INSTANCE_ID`）与 `require_login`（对应 `PER_DOC_REQUIRE_LOGIN`） |
| 后端 | `app/core/deps.py` | `read_session` 校验实例标识，不匹配返回空会话；新增 `require_login_if_configured` 依赖 |
| 后端 | `app/api/{spaces,tree,documents,history,search,export,attachments}.py` | 读取类接口的依赖从 `current_user_optional` 换成 `require_login_if_configured` |
| 后端 | `app/schemas/admin.py`、`app/api/options.py` | 公开配置新增 `require_login` 字段 |
| 后端 | `start.sh` | 启动批次内注入并导出 `PER_DOC_SESSION_INSTANCE_ID` |
| 前端 | `src/api/types.ts`、`src/stores/app.ts` | `PublicOptionsOut` 新增 `require_login`，store 暴露 `requireLogin` 计算属性 |
| 前端 | `src/router/index.ts` | 首页与阅读页标注 `meta.guestReadable`；守卫在 `requireLogin` 生效且未登录时跳登录页 |
| 前端 | `src/views/LoginView.vue` | 要求登录时隐藏「返回首页」链接（首页本就进不去） |
| 后端 | `tests/conftest.py` | 新增 `allow_guest_read` fixture（关闭强制登录）；默认改为要求登录 |
| 后端 | `tests/test_auth_api.py` | 新增 `TestSessionInstance`：同实例有效 / 实例变化后失效 / 重新登录恢复 |
| 前端 | `scripts/check-history.ts` | 游客读取断言由「成功」改为「被拒绝」 |

#### R4.2 关键决策

1. **实例标识放在会话负载里，而不是服务端存储**：若服务端维护「有效会话 id 集合」，
   每次登录都要写库、重启还要清理，属于额外状态；放进签名负载里则天然随 Cookie 过期，
   且不引入新的存储依赖。
2. **实例标识在「启动批次内固定」而非每次请求变化**：`uvicorn --reload` 在改代码时会重启子进程，
   若标识跟着进程变，开发者每改一行代码就会被踢出登录态。
   故 `start.sh` 在启动前生成一次并 `export`，同批次所有子进程共用同一个值。
3. **手动启动后端时留空即可**：配置项为空时后端退化为「每个进程随机一个值」，
   效果与 `start.sh` 一致（进程重启即失效），无需用户额外配置。
4. **登录后立即绑定当前实例**：`build_session_payload` 在构造时写入当时的实例标识，
   因此登录那一刻的会话一定有效 —— 否则会出现「登录成功但立刻被踢出」的死循环。
5. **强制登录做成配置开关而非硬编码**：`PER_DOC_REQUIRE_LOGIN` 默认为 `true`，
   设为 `false` 可退回「游客可读公开库、私有库仍需访问密码」的旧行为，
   便于对比验证与特殊部署场景。
6. **前端守卫与后端接口双保险**：前端拦截只是体验优化（避免白屏），
   真正的权限边界在后端 —— 直接 `curl` 接口同样会被 401 拦下。
   前端 `requireLogin` 来自公开配置接口，未加载时默认按 `true` 处理（保守默认）。
7. **实例标识校验放在 `read_session` 而非各个接口**：会话读取是唯一的入口，
   在此处统一判定，避免每个接口各写一遍（也避免新接口漏加）。

#### R4.3 验证结果

| 项 | 结果 |
|---|---|
| 后端全量测试 | ✅ 1092 条通过 |
| 后端 `ruff check app tests` | ✅ 通过 |
| 前端 `type-check` / `lint` | ✅ 通过 |
| 游客访问 `/api/spaces` | ✅ 401 `{"code":4010,"message":"未登录或登录已过期"}` |
| 游客访问 `/api/search` | ✅ 401 |
| 登录后 `/api/auth/me`、`/api/spaces` | ✅ 200 |
| 同实例内 Cookie 复用 | ✅ 200 |
| **换实例 ID 重启后沿用旧 Cookie** | ✅ 401（`/api/auth/me` 与 `/api/spaces` 均为 401） |
| 重启后重新登录 | ✅ 200，恢复正常访问 |

#### R4.4 与设计的偏差

1. **`PER_DOC_SESSION_INSTANCE_ID` 暴露为配置项而非纯内部值**：本意是「用户不需要配置」，
   但多实例部署（负载均衡）时需要显式指定同一个值，否则实例间互踢。
   故保留为可配置项，默认留空。
2. **强制登录覆盖了「公开库」概念**：开启后「公开库」仅对**已登录用户**公开，
   对游客等同于私有。这是需求明确要求的（游客完全不能浏览公开库），
   但配置项名称 `require_login` 的语义比「公开/私有」更宽，
   文档中已显式说明，避免后续维护者误判。

**遗留待办**

- 强制登录下的多用户隔离尚未实现 —— 当前所有登录用户看到**同一套**文档库与内容，
  仅管理员/普通用户在**后台管理入口**上有区别 → **保留**（属需求明确暂不优化的范围；
  若后续要做数据隔离，建议独立立项为「空间成员 / 可见性矩阵」模块，不在 B 系列内塞）
- `PER_DOC_SESSION_INSTANCE_ID` 在多实例部署下的推荐配置（所有实例用同一个值）
  尚未写进部署文档 → **保留**（部署阶段统一补）

---

### R5 文档库编辑与文档改名（2026-11-30）

**背景**

per_doc 的内容管理能力此前缺两块闭环：

1. **文档库建好后改不了** —— `space_service.update_space` 要求「必须是创建者本人」，
   而后台删除走 `require_owner=False`（管理员可删任意库）。
   两者口径不一致，导致管理员能删掉别人的库，却改不了它的名字。
2. **文档树上的节点改不了名** —— 改名只能走 `PUT /documents/{id}`，
   而该接口带乐观锁，必须携带 `version`。
   改名入口在文档树上，树上的 `version` 可能已过期（例如该文档正被另一个会话编辑），
   用户会遇到「明明只是想改个名字，却被 409 拒绝」。

**完成内容**

| 层 | 文件 | 改动 |
|---|---|---|
| 后端 | `app/services/space_service.py` | `update_space` 去掉 `_require_owner` 校验，与删除口径对齐；普通用户仍由接口层 `require_writer` 拦截 |
| 后端 | `app/services/document_service.py` | 新增 `rename_document`：不校验乐观锁，但**版本号仍自增** |
| 后端 | `app/schemas/document.py` | 新增 `DocumentRename`（只有 `document_name`，无 `version`） |
| 后端 | `app/api/documents.py` | 新增 `PATCH /api/spaces/{key}/documents/{id}/rename` |
| 后端 | `app/core/audit.py` | `_refine` 识别 `/rename` 后缀 → 操作名「重命名文档」 |
| 后端 | `tests/test_rename_and_space_edit_api.py` | 新增 11 条：管理员可改他人库 / 普通用户被拒 / 改名成功 / 版本自增 / 不需 version / 空名拒绝 / 根节点拒绝 / 未登录 / 非管理员 / 404 |
| 前端 | `src/api/http.ts` | 新增 `patch()` |
| 前端 | `src/api/types.ts` / `src/api/documents.ts` | 新增 `DocumentRename` 类型与 `renameDocument()` |
| 前端 | `src/components/SpaceEditDialog.vue` | **新增**：编辑文档库对话框（改名 / 描述 / 分组 / 封面 / 可见性 / 访问密码） |
| 前端 | `src/components/SpaceCard.vue` | 封面右上角加「更多」下拉菜单（编辑 / 导出 / 删除）；删除收进菜单避免误触 |
| 前端 | `src/components/HomeSpaceGrid.vue` / `src/views/HomeView.vue` | 接线：卡片菜单 → 编辑对话框 / 删除确认 |
| 前端 | `src/components/AdminSpacesTab.vue` / `src/views/AdminView.vue` | 后台文档库 Tab 补「编辑」入口，共用同一个 `SpaceEditDialog` |
| 前端 | `src/components/DocTreeNode.vue` | 节点级「重命名」入口 → **行内编辑**（输入框替代节点名，回车提交 / Esc 取消） |
| 前端 | `src/composables/useTreeWrite.ts` | 新增 `renameDoc` |
| 前端 | `src/composables/useReaderWrite.ts` | **改为委托 `useTreeWrite`**，消除两份重复的树写操作实现 |
| 前端 | `src/stores/document.ts` | 新增 `applyRenamed`：把改名后的名称与新 version 同步到编辑态 |
| 前端 | `src/components/DocTree.vue` / `ReaderSidebar.vue` / `EditorTreePanel.vue` | 透传 `rename` 事件与 `canWrite` |
| 前端 | `src/views/ReaderView.vue` / `EditorView.vue` / `src/composables/useEditorTree.ts` | 接线改名与删除确认文案 |

**关键决策**

1. **改名接口不校验乐观锁，但版本号仍自增**。
   不校验是因为改名是元数据操作，不存在「两人同时改同一段正文」这类竞争；
   强制校验会让「树上改个名字」在文档正被编辑时完全不可用。
   仍然自增是因为客户端缓存的 `version` 必须失效 ——
   否则该文档后续的正文保存会带着过期 `version` 撞 409，
   表现为「刚改完名字，正文就存不进去了」。
2. **改名后必须同步编辑态的 version**（`documentStore.applyRenamed`）。
   这是最容易漏的一环：后端自增了版本号，但前端 store 里还是旧值，
   且**草稿内容不动** —— 改名不影响正文，用户正在写的东西必须原样保留。
3. **文档库编辑对话框按 `identify` 加载详情，而不是接收列表项对象**。
   首页卡片拿到的是 `SpaceBrief`、后台表格拿到的是 `AdminSpaceOut`，两者字段都不全；
   按 `identify` 自己拉一次详情，首页与后台就能共用同一个组件。
4. **文档库 `identify` 不可改**：它是 URL 路径，改了会让所有已分享的链接失效。
   对话框里只读展示并明确提示。
5. **访问密码留空 = 不改**：后端只存哈希、无法回显，
   因此每次打开对话框都清空密码输入框，「留空」明确表示「不改密码」。
6. **删除确认文案给出具体影响面**：前端从树节点算出后代数量，
   提示「其下的 N 篇子文档也会一并删除，共 N+1 篇文档受影响，且无法恢复」，
   而不是一句模糊的「其所有子文档也会一并删除」。
7. **树的写操作只维护一份**：`useReaderWrite` 与 `useTreeWrite` 此前各有一份
   「新建 / 重命名 / 删除 / 移动」的实现，改一处忘另一处必然漂移。
   现改为 `useReaderWrite` 委托 `useTreeWrite`，阅读页独有的导出 PDF 仍留在前者。
8. **改名用行内编辑而非弹窗**：新建与删除都用弹窗时，
   用户分不清当前改的是哪一篇文档；行内编辑让「改哪篇」一目了然。
9. **写入口按 `canWrite` 显隐而非置灰**：per_doc 是两级身份（管理员可写 / 普通用户只读），
   隐藏比置灰更好，避免给出「点了没反应」的预期落差。
   编辑页原先没把 `canWrite` 传给树面板，本次一并补上。

**验证结果**

| 项 | 结果 |
|---|---|
| 后端全量测试 | ✅ 1103 条通过（含新增 11 条） |
| 后端 `ruff check app tests` | ✅ 通过 |
| 前端 `type-check` / `lint` | ✅ 通过 |

**与设计的偏差**

1. **删除接口仍要求「创建者本人」**（`space_service.delete_space` 默认 `require_owner=True`），
   后台删除走 `require_owner=False`。
   本次只统一了「编辑」侧 —— 删除的口径是「谁建的谁删，后台可删任意」，
   属于有意保留的分层，未纳入本次改动范围。
2. **`SpaceEditDialog` 未提供「删除」按钮**：删除放在卡片菜单与后台表格里，
   对话框只管编辑 —— 把「改」和「删」放一起容易误触删除。

**遗留待办**

- 文档库删除的口径是否也要统一为「管理员可删任意库」→ **保留**（当前后台路径已覆盖该场景）
- 「导出整库」在后台文档库 Tab 里没有入口（仅首页卡片有）→ **保留**（后台面向管理操作，不面向内容消费）

---

### R6 文档库 / 文档管理菜单（2026-12-01）

**背景**

R5 把「编辑文档库」与「重命名文档」的**能力**补齐了，但入口仍不可发现。
实测反馈是「前端浏览器界面上还是没找到编辑文档库或者文档的地方」。

根因是**入口全部是隐藏式设计**：

| 操作 | 入口 | 问题 |
|---|---|---|
| 编辑 / 删除文档库 | 首页卡片封面右上角「⋯」 | 默认 `opacity: 0.75` 的半透明小圆钮，且**只在 `canWrite` 时渲染** |
| 重命名 / 删除文档 | 文档树节点行尾 3 个图标 | `display: none` → 仅 hover 时 `display: flex` |
| 编辑文档 | 阅读页工具栏「编辑」按钮 | 指的是**编辑正文**，不指管理 |

其中**移动端是硬伤**：触屏没有 hover，悬停式入口在手机上等于不存在 ——
用户把浏览器窗口拉窄到 499px 时侧栏收进抽屉，桌面端的 hover 交互根本没机会触发。

**完成内容**

| 层 | 文件 | 改动 |
|---|---|---|
| 前端 | `src/composables/useSpaceWrite.ts` | **新增**：文档库级写操作（删除 / 整库导出 / 导出能力查询），含删除确认文案与后代数口径 |
| 前端 | `src/composables/useSpaceManagement.ts` | **新增**：阅读页与编辑页共用的文档库管理编排（对话框开关 / 删除后跳首页 / 改名后刷新树） |
| 前端 | `src/components/SpaceMenu.vue` | **新增**：文档库管理下拉菜单（编辑文档库 / 导出 PDF / 删除文档库），三处页面共用 |
| 前端 | `src/components/DocActionMenu.vue` | **新增**：文档节点管理下拉菜单（新建子文档 / 重命名 / 删除文档） |
| 前端 | `src/components/types/doc-menu.ts` | **新增**：菜单命令类型（`<script setup>` 导出类型支持有限，独立成文件） |
| 前端 | `src/components/SpaceCard.vue` | 改用 `SpaceMenu`；移除组件内自建的 `el-dropdown` |
| 前端 | `src/components/ReaderToolbar.vue` | 工具栏右侧加 `SpaceMenu` |
| 前端 | `src/components/EditorPageBar.vue` | 顶栏右侧加 `SpaceMenu` |
| 前端 | `src/components/DocTreeNode.vue` | 行尾 3 个图标 → 单个 `DocActionMenu`；拖拽逻辑抽到 `useTreeDrag` |
| 前端 | `src/components/DocTree.vue` | 拖拽状态仍集中在此（落点高亮需全局唯一目标），节点只上报事件 |
| 前端 | `src/composables/useTreeDrag.ts` | **新增**：拖拽 DOM 事件处理与落点位置判定 |
| 前端 | `src/views/ReaderView.vue` / `EditorView.vue` | 接线 `useSpaceManagement`，共用同一套管理动作 |
| 前端 | `src/views/HomeView.vue` | 删除 / 导出逻辑改为委托 `useSpaceWrite`，与阅读页共用一份 |
| 前端 | `src/assets/styles/tree.css` | `.pd-tree-actions` 由 `display: none` 改为**常驻显示**（`opacity: 0.55` → hover/选中时 1） |

**关键决策**

1. **节点操作入口从「3 个行内图标」改为「单个 ⋯ 下拉菜单」**。
   除了解决 hover 依赖，还因为三个图标按钮会把节点名挤到很窄；
   收成一个按钮后节点名有更多展示空间，且删除这类不可恢复操作收进菜单更安全。
2. **操作按钮常驻显示，不再 hover 才浮现**。
   这是本次的核心修复：悬停式入口在移动端等于不存在。
   常驻的代价是视觉噪音，用 `opacity: 0.55` + hover/选中时 `1` 缓解。
3. **拖拽状态仍由父组件持有**，只有 DOM 事件处理抽到 `useTreeDrag`。
   落点高亮需要「当前唯一的目标节点」——若各节点各存一份，
   鼠标从 A 移到 B 时 A 会残留高亮。
4. **菜单项集合收敛到独立组件**，三处页面共用。
   此前 `SpaceCard` 自建 `el-dropdown`、阅读页与编辑页则完全无入口；
   集中后权限判断（`canWrite`）只有一处，不会出现某处漏判导致普通用户看到删除入口。
5. **文档库删除 / 导出的底层动作抽到 `useSpaceWrite`**，
   页面编排（对话框、跳转、刷新树）抽到 `useSpaceManagement`。
   首页、阅读页、编辑页三处共用同一份实现。
6. **`useSpaceWrite` 与 `useSpaceManagement` 分层**：
   前者不含路由依赖（可被首页直接调用），后者处理「删除后跳首页」这类页面级善后。
7. **`<script setup>` 不导出类型**：菜单命令类型放 `components/types/doc-menu.ts`。

**验证结果**

| 项 | 结果 |
|---|---|
| 后端全量测试 | ✅ 通过 |
| 前端 `vue-tsc` 类型检查 | ✅ 通过 |
| 前端 `eslint` | ✅ 通过 |
| 前端生产构建 | ✅ 成功 |
| 浏览器实测（1440px 桌面） | ✅ 首页卡片菜单 / 阅读页工具栏菜单 / 编辑页顶栏菜单 / 树节点菜单 均可用 |
| 浏览器实测（390px 移动） | ✅ 树节点菜单**无需 hover** 即可见可点；抽屉内菜单正常弹出 |
| 浏览器实测（改名） | ✅ 菜单 → 重命名 → 行内输入框 → 回车提交，树与数据库同步 |
| 浏览器实测（删除确认） | ✅ 确认弹窗文案含文档名与「无法恢复」提示；取消不误删 |
| 浏览器实测（只读用户） | ✅ 普通用户看不到任何写入口（文档菜单 0 个、文档库菜单 0 个、编辑/新建按钮 0 个） |
| 文件行数 | ✅ 本次涉及的文件均 < 300 行（`DocTreeNode.vue` 334 → 283，`EditorView.vue` 310 → 274） |

**与设计的偏差**

1. **「重命名」仍用行内编辑而非弹窗**：与 R5 决策一致（新建与删除都用弹窗时用户分不清改哪篇）。
2. **文档库「重命名」未做独立的行内编辑**：文档库改名走 `SpaceEditDialog` 弹窗 ——
   文档库是页面级对象，弹窗里能同时改描述 / 分组 / 封面 / 可见性，行内编辑表达不了。

**遗留待办**

- 文档库的「快速重命名」（只改名字不动其他）→ **保留**（`SpaceEditDialog` 已覆盖，单独加一行内编辑收益有限）
- 移动端长按菜单 → **不需要**（改成常驻的 `⋯` 按钮后，触屏直接点即可）
- 后台文档库 Tab 补「导出整库」→ **保留**（后台面向管理操作）

---

