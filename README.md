<div align="center">

# per_doc

**轻量级个人 / 小团队文档管理系统 —— 文档录入管理 + 智能体融合**

`FastAPI` + `Vue 3` + `LangGraph` ｜ 文档库 → 文档树 → Markdown 文档 → AI 问答与整理

[快速开始](#快速开始) · [架构](#架构总览) · [配置](#配置说明) · [文档导航](#文档导航)

</div>

---

## 这是什么

per_doc 是一套**面向个人与小型团队**的轻量级文档管理系统，核心闭环是：

```text
文档库 (Space) → 文档树 (Tree) → Markdown 文档 (Document)
```

在文档管理之上，它内置了一套**独立运行的智能体服务**，把「文档录入」变成「对话式录入」：

| 智能体 | 做什么 | 典型场景 |
|---|---|---|
| `kb_qa`（智能问答） | **只读**。检索你的文档库并给出带引用的回答 | 「我们上季度定的报销标准是多少？」 |
| `doc_curation`（文档管理） | **可写**。联网检索 → 加工成文档 → **人工审批后**落库；也能改名 / 移动 / 追加 / 删除已有文档 | 「查一下最新的 LangGraph 官方实践，整理成一篇笔记放进技术库」 |

设计上刻意保持**轻量**：单机可跑、SQLite 够用、检索能到「够用」即可，不追求大规模性能。

---

## 目录

- [功能概览](#功能概览)
- [技术栈](#技术栈)
- [快速开始](#快速开始)
- [架构总览](#架构总览)
- [智能体服务](#智能体服务)
- [配置说明](#配置说明)
- [数据库与迁移](#数据库与迁移)
- [测试与自测](#测试与自测)
- [扩展插槽](#扩展插槽)
- [开发规范](#开发规范)
- [常见问题](#常见问题)
- [文档导航](#文档导航)

---

## 功能概览

### 文档管理

| 能力 | 说明 |
|---|---|
| 账号体系 | 注册 / 登录 / 登出 / 修改密码 / 资料与头像、记住我、登录失败锁定 |
| 文档库 | 创建、编辑、删除、公开 / 私有、访问密码、分组展示 |
| 文档树 | 目录树、拖拽移动、排序、展开收起 |
| 文档 | Markdown 编辑（CodeMirror 6）、实时预览、自动保存、乐观锁冲突提示 |
| 渲染 | Markdown → HTML（代码高亮 / KaTeX 公式 / 表格 / 任务列表）+ TOC + DOMPurify 净化 |
| 历史版本 | 每次保存生成快照、版本列表、回滚、任意两版本 Diff 对比 |
| 全文检索 | SQLite FTS5 倒排索引（jieba 分词），标题 / 正文命中，索引可自愈重建 |
| 附件 | 上传、下载、删除、类型与大小限制 |
| 导出 | 单文档 / 整库导出 PDF（可开关） |
| 后台管理 | 统计概览、文档库管理、用户管理、站点配置、操作日志、全文索引重建、插件清单 |
| 站点配置 | 站点名、公告、是否允许注册、管理员白名单等，运行时热生效 |
| 权限模型 | 两级身份：管理员（读写全部 + 后台）/ 普通用户（只读全部，仅可改自己的资料） |
| 操作审计 | 写操作统一记入 `md_logs` |

### 智能体

| 能力 | 说明 |
|---|---|
| 双智能体 | `kb_qa`（只读问答）/ `doc_curation`（写操作 + 联网） |
| 模型档案后台 | `base_url` / `api_key` / `model` **在后台页面配置**，不进环境变量；API Key 加密存储 |
| 切片级混合检索 | BM25（FTS5）+ 向量检索，RRF 融合；支持自定义切片脚本 |
| 引用溯源 | 回答逐条标注 `[KB-x]` 引用，前端可展开查看命中片段 |
| 邻读 | `read_chunk_neighbors` 精确取相邻切片，接上被截断的上下文 |
| 写操作审批 | 写工具挂起 → 前端展示 Diff → 人工批准后落库 |
| Skills | `SKILL.md` 渐进式加载（目录 → 正文 → 资源），支持从 URL 安装 |
| 沙箱 | AST 白名单 + 子进程隔离 + 资源上限（超时 / 内存 / 输出 / 进程数） |
| 记忆 | 三层记忆（HOT / WARM / COLD） |
| 中间件栈 | 10 层可插拔中间件（引用追踪、上下文注入、调用限额、工具摘要、审批、预热记忆…） |
| 会话管理 | 会话列表、历史消息、删除；LangGraph Checkpointer 持久化 |
| SSE 流式 | 事件契约 `token` / `citations` / `tool_call` / `approval_required` / `usage` / `done` |

---

## 技术栈

| 层 | 选型 | 版本 |
|---|---|---|
| 后端语言 | Python | 3.12+ |
| 后端框架 | FastAPI | 0.115+ |
| ORM | SQLAlchemy | 2.0（`Mapped[]` 语法） |
| 校验 | Pydantic v2 | 2.x |
| 迁移 | Alembic | 1.13+ |
| 数据库 | SQLite（默认）/ PostgreSQL | - |
| 密码哈希 | Argon2id | argon2-cffi |
| 会话签名 | itsdangerous | 2.x |
| 智能体框架 | LangChain / LangGraph | 1.x |
| 模型接入 | OpenAI 兼容协议（langchain-openai） | 1.x |
| 前端 | Vue | 3.5+ |
| 前端语言 | TypeScript | 5.x（strict） |
| 构建 | Vite | 5.x |
| 状态管理 | Pinia | 2.x |
| UI | Element Plus | 2.x |
| 编辑器 | CodeMirror 6 | 6.x |
| Markdown | markdown-it + highlight.js + KaTeX | - |

---

## 快速开始

### 环境要求

| 依赖 | 版本 | 说明 |
|---|---|---|
| Python | 3.12+ | 后端与智能体服务**共用一个虚拟环境**，需带 `venv` 模块 |
| Node.js | 18+ | 前端构建与 dev server |
| npm | 9+ | 随 Node.js 安装 |
| Git Bash / Bash | 任意 | 运行 `start.sh` / `stop.sh`（Windows 需 Git for Windows） |

> 后端依赖 SQLite **FTS5**。若 Python 自带的 SQLite 未编译 FTS5，
> 搜索会自动降级为 `LIKE` 匹配（功能可用，但性能与分词精度下降）。

### 方式一：一键启动（推荐）

```bash
cd per_doc
./start.sh                 # Windows Git Bash / Linux / macOS（前台，Ctrl+C 停止）
./start.sh -d              # 后台运行，用 ./stop.sh 停止
```

脚本会：

1. 检查 Python / Node 环境，**自动定位 `per_doc/.venv`**（后端与智能体共用）
2. `.env` 不存在时自动从 `.env.example` 生成，并校验
   `PER_DOC_AGENT_SERVICE_TOKEN` 与 `AGENT_SERVICE_TOKEN` 两侧一致
   （不一致时智能体拿不到模型配置，属于**硬失败**，直接退出）
3. 执行 `alembic upgrade head`（数据库迁移到 head）
4. 检测端口占用：被占用时自动顺延到空闲端口，并同步调整前端代理目标与智能体上游地址
5. 拉起**三个**服务：后端 `http://127.0.0.1:8281`、智能体 `http://127.0.0.1:8382`、
   前端 `http://127.0.0.1:5173`
6. PID 写入 `.run/*.pid`，日志写入 `logs/*.log`
7. `Ctrl+C` 同时结束三个服务（含派生子进程），并**校验端口确已释放**；
   若仍有残留，会打印残留 PID 与手动清理命令（不会静默假装退出）

脚本参数：

| 参数 | 作用 |
|---|---|
| `-d` / `--daemon` | **后台运行**（日志落 `logs/*.log`，用 `./stop.sh` 停止） |
| `--restart` | 先停止已有服务再重新启动 |
| `--install` | 启动前先安装前后端依赖 |
| `--init-db` | 启动前执行数据库初始化 / 迁移升级 |
| `--backend-only` | 只启动后端 |
| `--agent-only` | 只启动智能体服务 |
| `--frontend-only` | 只启动前端 |
| `--no-reload` | 关闭后端热重载（生产式运行） |
| `--help` | 查看用法 |

**停止服务**

```bash
./stop.sh                  # 按 PID 停止，Windows 下按端口反查 native 进程兜底
```

### 方式二：手动启动

```bash
# 1. Python 虚拟环境（项目根目录，后端与智能体共用）
cd per_doc
python -m venv .venv
.venv\Scripts\activate      # Windows
# source .venv/bin/activate # Linux / macOS
pip install -r requirements.txt
pip install -r requirements-dev.txt    # 开发依赖（pytest / ruff / mypy）

# 2. 前端依赖
cd frontend && npm install && cd ..

# 3. 配置（复制模板并修改）
cp .env.example .env        # Windows: copy .env.example .env

# 4. 初始化数据库 + 创建管理员
cd backend && ..\.venv\Scripts\python -m scripts.init_db --admin admin --password '你的密码' && cd ..

# 5. 启动三个服务（三个终端）
cd backend  && ..\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8281 --reload
cd agent    && ..\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8382
cd frontend && npm run dev
```

> **不想激活虚拟环境**也可以，直接用解释器路径：
> `.venv\Scripts\python.exe`（Windows）/ `.venv/bin/python`（Linux / macOS）。
> `start.sh` 会自动定位这两种路径。

**验证环境是否就绪**

```bash
.venv\Scripts\python -c "import fastapi, sqlalchemy, argon2, langgraph; print('deps ok')"
```

### 访问地址

| 地址 | 说明 |
|---|---|
| `http://127.0.0.1:5173` | 前端页面（开发入口） |
| `http://127.0.0.1:8281/api` | 后端 API 根路径 |
| `http://127.0.0.1:8281/docs` | Swagger 接口文档 |
| `http://127.0.0.1:8281/api/health` | 后端健康检查 |
| `http://127.0.0.1:8382/health` | 智能体服务健康检查 |

> ⚠️ **端口说明**：per_doc 开发端口为 **8281**，前端 **5173**，智能体 **8382**。
> Vite 代理目标必须写 `127.0.0.1` 而非 `localhost` —— 后者会解析到 IPv6 `::`，
> 可能打到错误的服务上。

### 生产构建

```bash
# 前端产物输出到 frontend/dist
cd frontend && npm run build

# 后端以非开发模式运行
cd backend && ..\.venv\Scripts\python -m uvicorn app.main:app --host 0.0.0.0 --port 8281

# 智能体服务以非开发模式运行
cd agent && ..\.venv\Scripts\python -m uvicorn app.main:app --host 0.0.0.0 --port 8382
```

前端生产构建产物为纯静态文件，`/api` 需由反向代理转发到后端。

---

## 架构总览

### 三个进程

```text
┌──────────────┐   HTTP /api   ┌──────────────────┐  X-Agent-Token  ┌──────────────────┐
│   浏览器      │ ────────────▶ │  backend :8281   │ ──────────────▶ │  agent :8382     │
│  Vue 3 SPA   │ ◀─ SSE ─────▶ │  FastAPI         │ ◀── SSE ─────── │  FastAPI         │
└──────────────┘               └──────────────────┘                 └──────────────────┘
                                        ▲                              │
                                        │ 透传调用者 session Cookie      │ 工具调用
                                        │                              ▼
                                        └────────────────────── per_doc HTTP API
```

- **backend** —— 文档系统本体。唯一持有业务数据库的进程。
- **agent** —— 智能体服务。**不直连数据库**，一切读写都通过 per_doc 的 HTTP API，
  并**透传调用者身份**（谁的会话，就以谁的身份读写）。
- **frontend** —— Vue 3 SPA。**只与 backend 交互**，不直接调 agent；
  backend 负责薄代理与 SSE 透传。

### 目录结构

```text
per_doc/
├── start.sh                 ★ 一键启动脚本（后端 + 智能体 + 前端）
├── stop.sh                  ★ 一键停止脚本（按 PID + 端口双重兜底）
├── .env                     ★ 统一环境配置（后端 PER_DOC_* / 智能体 AGENT_*）
├── .env.example             ★ 环境配置模板（复制成 .env 后修改）
├── requirements.txt         ★ 统一 Python 依赖（backend + agent 合并）
├── requirements-dev.txt     ★ 统一开发依赖（pytest / ruff / mypy）
├── .venv/                   ★ 统一虚拟环境（后端与智能体共用，不入库）
├── logs/                    运行日志（不入库）
├── .run/                    PID 文件（不入库）
├── data/                    运行时数据：SQLite 库 / 上传附件 / 静态资源（不入库）
│
├── backend/                 FastAPI 后端（:8281）
│   ├── app/
│   │   ├── main.py          应用入口：异常处理器、中间件、静态资源、插件注册
│   │   ├── core/            横切层：配置 / 安全 / 依赖注入 / 异常 / 日志 / 审计 / 密钥
│   │   ├── db/              数据访问基础设施：engine、session、FTS5 原语
│   │   ├── models/          SQLAlchemy 表映射（只声明结构，不写业务）
│   │   ├── schemas/         Pydantic 数据契约（入参 / 出参）
│   │   ├── api/             HTTP 边界：解析 → 校验 → 调 service → 组装响应
│   │   ├── services/        业务核心：规则、事务边界、权限判定
│   │   ├── clients/         外部服务 HTTP 客户端（agent_client）
│   │   ├── plugins/         ★ 扩展插槽（Protocol 契约 + 注册表 + 具体实现）
│   │   ├── utils/           纯函数工具（diff / identifier / tokenizer）
│   │   ├── static/          站点静态资源（logo、默认封面）
│   │   └── migrations/      Alembic 迁移脚本
│   ├── scripts/             运维与迁移脚本（init_db / migrate_legacy_data / e2e_check / …）
│   ├── tests/               pytest 单测 + golden 基准文件
│   └── pyproject.toml       工具配置（ruff / mypy / pytest）
│
├── frontend/                Vue 3 + TS + Vite 前端
│   ├── src/
│   │   ├── api/             Axios 封装 + TS 契约类型（HTTP 唯一出口）
│   │   ├── stores/          Pinia：auth / spaces / document / app
│   │   ├── composables/     组合式函数（useEditor / useReader / useHistory / …）
│   │   ├── components/      可复用组件（50+）
│   │   ├── views/           页面级组件（Home / Login / Reader / Editor / Admin / Profile / Agent×3）
│   │   ├── plugins/         ★ 前端扩展插槽（契约 + 注册表）
│   │   ├── router/          路由表 + 守卫
│   │   ├── utils/           纯工具（markdown 渲染、主题、树辅助）
│   │   ├── assets/styles/   全局样式与 CSS 变量
│   │   ├── bootstrap.ts     首屏初始化（主题 / 配置 / 登录态）
│   │   └── main.ts          应用装配
│   ├── scripts/             Node 自测脚本（vite-node）
│   └── rules/frontend.mdc   前端规范
│
├── agent/                   ★ 独立智能体服务（:8382，独立进程 / 共享虚拟环境）
│   ├── app/
│   │   ├── agents/          智能体契约 + YAML 注册表
│   │   ├── graph/           LangGraph 编排（Harness 阶段 + Checkpointer）
│   │   ├── llm/             档案驱动的模型工厂（不读环境变量）
│   │   ├── tools/           工具契约 + 注册表（检索 / 联网 / 写）
│   │   ├── retrieval/       切片 + 嵌入 + RRF 混合检索 + 索引同步
│   │   ├── memory/          三层记忆（HOT / WARM / COLD）
│   │   ├── skills/          SKILL.md 解析 + 渐进式加载 + 安装器
│   │   ├── sandbox/         AST 白名单 + 子进程沙箱 + 资源上限
│   │   ├── middlewares/     10 层中间件栈
│   │   ├── approvals/       写操作审批（diff / store / sweeper）
│   │   ├── citations/       引用抽取与追踪
│   │   ├── observability/   可插拔追踪
│   │   ├── integrations/    per_doc HTTP 客户端 + 用量上报
│   │   └── api/             HTTP 边界
│   ├── agents/              YAML 智能体定义（kb_qa / doc_curation）
│   ├── skills/              自带 Skills 目录（本地，可直接编辑）
│   ├── evals/               评测集（RAG 检索 / 知识库问答）
│   └── tests/               pytest 单测
│
├── docs/                    文档导航 + 架构总纲 + 模块档案
├── prototype/               HTML 原型（评审用，非运行时依赖）
├── FRAMEWORK.md             框架逻辑总览（运行时说明书）
├── RULES.md                 规则文件索引
└── .cursor/rules/           Cursor 自动加载的全局规则
```

### 后端分层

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
│  插件调用        │             ❌ 核心逻辑不 import 具体插件
└────────┬────────┘
         ▼
┌─────────────────┐  models/ → db/  ORM 映射 → SQLAlchemy → SQLite
└─────────────────┘
```

**依赖方向单向，禁止反向**：`api → services → plugins(base + registry) → models → db`。

### 前端分层

```text
视图/组件 → composables → stores → api/ → axios
```

- 组件**不直接 import axios**，统一走 `@/api`
- `store` **不直接调 http**，一律经 `api/` 层函数
- 核心组件**不 import 具体插件**，只遍历插件注册表

### 核心不变式

**后端**

1. `api/` 层不写 ORM 查询，不写 `db.commit()`
2. `services/` 层不抛 `HTTPException`，不 import `Depends`
3. 核心存储逻辑只依赖 `plugins/base.py` 的 Protocol，不 import 具体插件
4. 插件之间不互相 import
5. 事务边界在 service 层；异常统一在 `main.py` 收敛
6. **后端不 import langchain / langgraph**（智能体依赖不进文档服务）

**前端**

1. 组件不 import `axios`，只走 `api/`
2. 核心组件不 import 具体插件，只遍历 `registry`
3. `store` 不直接调 `http`
4. **模块顶层不调用 `useXxxStore()`**（Pinia 尚未安装 → 白屏）
5. 阅读页与编辑页预览必须使用同一个 `MarkdownViewer.vue`
6. 禁止硬编码颜色，一律用 `var(--pd-*)`

### 数据模型

| 表 | 作用 |
|---|---|
| `md_members` | 用户 |
| `md_spaces` | 文档库 |
| `md_documents` | 文档 / 目录节点 |
| `md_document_history` | 历史版本快照 |
| `md_attachments` | 附件 |
| `md_options` | 站点配置（运行时热生效） |
| `md_logs` | 操作日志（审计中间件写入） |
| `md_agent_settings` | 智能体配置（模型档案 / 检索 / 记忆分组） |
| `md_agent_skills` | 用户私有 Skills |
| `md_agent_chunks` | 派生索引：文档切片 |
| `md_agent_embeddings` | 派生索引：切片向量 |
| `md_documents_fts` | FTS5 虚拟索引表（派生数据，不设外键） |
| `md_agent_chunks_fts` | 切片级 FTS5 索引（BM25 路） |

> 后三张 `*_fts` 与 `md_agent_chunks` / `md_agent_embeddings` 都是**派生数据**，
> 可以随时从正文重建，丢了不影响主数据。

### 安全机制

| 机制 | 实现 |
|---|---|
| 密码哈希 | Argon2id（存量旧格式校验通过后自动升级） |
| 会话 | Cookie + `URLSafeTimedSerializer` 签名，`per_doc_session` |
| CSRF | `GET /api/auth/csrf` 取 Token，写操作需回传 `X-CSRF-Token` |
| 私有库凭据 | 独立 salt 的签名 Cookie `per_doc_access` |
| 登录锁定 | 5 次失败 / 900 秒，按账号计数 |
| 审计日志 | 写操作中间件统一落 `md_logs` |
| XSS 防护 | 前端 DOMPurify 净化，后端 `html: false` |
| 机密加密 | 模型 API Key 用 **Fernet** 加密存储，密钥由 `PER_DOC_SECRET_KEY` 经 **HKDF** 按用途派生 |
| 服务间鉴权 | agent 服务只信任带 `X-Agent-Token` 的请求；未配置令牌则**拒绝一切业务请求**（fail-closed） |

### 权限模型

per_doc 的身份模型只有**两级**，不引入角色权限矩阵（RBAC）：

| 身份 | 判定方式 | 权限 |
|---|---|---|
| **游客** | 未登录 | 只读公开库（`PER_DOC_REQUIRE_LOGIN=true` 时完全不可读） |
| **普通用户** | 已登录，不在管理员白名单 | **只读全部内容**，可修改自己的账号资料 / 密码 / 头像 |
| **管理员** | 账号在 `md_options.admin_accounts` 白名单中 | 读写全部内容 + 后台管理（用户 / 文档库 / 配置 / 日志 / 索引 / 智能体配置） |

**管理员身份不是用户表的一列**，而是「账号是否在白名单里」的**计算字段**，
判定大小写不敏感、每次请求实时查库（不缓存），因此后台改白名单**立即生效**。

#### 管理员资格从哪来

| 来源 | 说明 |
|---|---|
| `scripts/init_db --admin <账号>` | 初始化建库时创建并授予（推荐路径） |
| 后台「用户」Tab → 设为管理员 | 日常操作；**禁止撤销自己的资格** |
| `scripts/add_test_admin.py <账号>` | 脚本追加，用于自测账号 |
| **首个注册账号兜底** | 仅当库里一个账号都没有时，第一个注册的人自动进白名单 |

> 兜底规则的用途：部署方跳过 `init_db` 直接开放注册时，
> 避免出现「谁都不是管理员、谁也进不了后台、谁也改不了内容」的死局。
> 库里已有账号时，注册**永远**只产生普通用户。

#### 普通用户被禁用的写操作

| 操作 | 接口 |
|---|---|
| 新建 / 修改 / 删除文档库 | `POST/PUT/DELETE /api/spaces` |
| 新建 / 编辑 / 删除文档 | `POST/PUT/DELETE /api/spaces/{key}/documents` |
| 拖拽移动 / 调整顺序 | `POST /api/spaces/{key}/documents/{id}/move` |
| 重新发布（重渲染） | `POST /api/spaces/{key}/documents/{id}/publish` |
| 上传 / 删除附件 | `POST /api/attachments`、`DELETE /api/attachments/{id}` |
| 恢复 / 删除历史版本 | `POST .../history/{id}/restore`、`DELETE .../history/{id}` |

**唯一保留给普通用户的写操作**是「展开 / 收起节点」——
它是浏览偏好而非内容，普通用户需要它来展开文档树。

未登录者访问写接口返回 **401**（未认证），已登录但非管理员返回 **403**（权限不足）。

### 重启后必须重新登录

会话 Cookie 里除了用户信息，还带一个**实例标识**（`instance_id`）。
后端每次进程启动生成一个实例标识，校验会话时逐条比对：

```text
启动进程 → 生成实例标识 A → 登录 → Cookie 写入 { member_id, instance_id: A }
重启进程 → 生成实例标识 B → 浏览器带上旧 Cookie → instance_id A ≠ B → 判定未登录
```

- **`start.sh` 启动**：`PER_DOC_SESSION_INSTANCE_ID` 由脚本在启动批次内注入并导出，
  同一次启动里的所有子进程（含 `uvicorn --reload` 重启的子进程）共用同一个值，
  因此**改代码不会把开发者踢出登录态**，但**重新跑 `start.sh` 一定会要求重新登录**。
- **手动启动后端**：该变量留空即可，后端会退化为「每个进程随机一个值」，
  进程重启后旧 Cookie 同样自动失效。

配套地，`PER_DOC_REQUIRE_LOGIN=true`（默认）会让文档库 / 文档 / 搜索 / 导出
等读取接口一律要求登录，前端路由也把首页与阅读页拦到登录页 ——
即**游客完全无法浏览公开库**。设为 `false` 可退回「游客可读公开库、私有库需访问密码」的行为。

### 全文检索

采用 **SQLite FTS5 倒排索引**（非 `LIKE` 全表扫描）：

- 写入时用 jieba 搜索引擎模式分词，查询时用精确模式分词
- 索引 token 集是查询 token 集的**超集**，保证不漏召回
- 标题权重 10 / 正文权重 5
- 索引同步点：文档新建 / 更新 / 删除、文档库删除、历史版本恢复
- 索引不可用时自动降级为 `LIKE`
- 自愈：`ensure_index` 检测到「有文档但索引为空」时全量重建

---

## 智能体服务

> 详细设计见 [`docs/modules/AGENT.md`](docs/modules/AGENT.md)，
> 服务自身说明见 [`agent/README.md`](agent/README.md)。

### 为什么是独立服务

| 收益 | 说明 |
|---|---|
| 依赖隔离 | langchain / langgraph 只进本服务，**不进 per_doc 镜像** |
| 故障隔离 | 智能体崩溃不影响文档服务照常工作 |
| 独立演进 | 可单独部署 / 扩缩容 / 换模型，不牵动文档系统 |
| 权限单源 | agent **不直连** per_doc 数据库，一律走 HTTP API 并**透传调用者身份** |

**硬约束**：本服务不 import per_doc 的任何 Python 包；per_doc 后端也不 import 本服务。

### 内部结构

| 目录 | 职责 |
|---|---|
| `app/agents/` | 智能体契约 + YAML 注册表（定义「用什么工具、能写什么」） |
| `app/graph/` | LangGraph 编排、Checkpointer、会话、流式输出 |
| `app/llm/` | 档案驱动的模型工厂（**不读环境变量**，配置来自数据库） |
| `app/tools/` | 工具契约 + 注册表：检索类 / 联网类 / 写类 |
| `app/retrieval/` | 切片、嵌入、BM25 + 向量 RRF 混合检索、索引同步 |
| `app/memory/` | 三层记忆（HOT / WARM / COLD） |
| `app/skills/` | SKILL.md 解析、渐进式加载、脚本执行、安装器 |
| `app/sandbox/` | AST 白名单、子进程沙箱、资源上限 |
| `app/middlewares/` | 10 层中间件栈 |
| `app/approvals/` | 写操作审批（diff 计算、存储、超时清理） |
| `app/citations/` | 引用抽取与追踪 |
| `app/integrations/` | per_doc HTTP 客户端 + token 用量上报 |

### 智能体定义（YAML）

智能体的能力边界由 YAML 定义，**改 YAML 即改行为**，无需改代码。

```yaml
# agent/agents/kb_qa.yaml
name: kb_qa
description: 知识库问答。只读 —— 回答「我的文档里写了什么」，不修改任何内容。
write_mode: manual        # 写模式：auto / manual / mixed
web_search: false         # 是否允许联网
tools:                    # 挂载的工具（只读工具集）
  - search_chunks
  - read_chunk_neighbors
  - get_document
  - list_spaces
skills:                   # 命中后注入正文的 Skill
  - kb-answer
system_prompt: |
  你是 per_doc 的知识库问答助手。你的唯一依据是**用户自己的文档库**。
  ...
```

> **智能体定义非法就拒绝启动**（严格模式）：定义决定了这个智能体
> 「会用什么工具、能写什么」，一个写错的 YAML 会让智能体**以错误的能力运行** ——
> 那比启动失败危险得多。

### 检索方案

| 路 | 实现 | 说明 |
|---|---|---|
| BM25 | SQLite FTS5（`md_agent_chunks_fts`） | 关键词精确匹配 |
| 向量 | 嵌入 API → 内存 numpy 索引 | 语义相近召回 |
| 融合 | **RRF**（Reciprocal Rank Fusion） | 两路的排名加权合并，不需要归一化分数 |

- 切片方案**可自定义**：`app/retrieval/chunker.py` 内置多种策略，
  `script_chunker.py` 支持用脚本定义自己的切片方法（固定长度 / 指定分隔符 / 自定义逻辑）。
- 索引在文档增删改时**自动同步**（后端通过内部通道通知 agent）；
  通知丢失时由 agent 的**索引同步任务**兜底重建。

### Skills

Skills 目录：`agent/skills/<skill-name>/SKILL.md`，遵循 [Agent Skills 规范](https://agentskills.io/specification)。

```text
agent/skills/kb-answer/
├── SKILL.md          # 必需：YAML frontmatter + Markdown 指令正文
├── scripts/          # 可选：Python 脚本（一律经沙箱执行）
├── references/       # 可选：参考资料
└── assets/           # 可选：模板、资源
```

**渐进式加载**：

| 层 | 内容 | 何时进入上下文 |
|---|---|---|
| 第一层 | `name` + `description` | **常驻** —— skill 再多也不涨上下文 |
| 第二层 | Markdown 正文 | 命中后才加载 |
| 第三层 | 资源文件 | 按需通过工具读取 |

**脚本执行**一律经沙箱（不在 agent 进程内 `exec`）：
AST 白名单校验 → 子进程隔离 → 资源上限（超时 / 内存 / 输出 / 进程数）。

### 写操作审批

```text
智能体调用写工具 → 挂起，生成 Diff → 前端展示 → 用户批准 → 落库
                                            └→ 拒绝 / 超时（默认 3600s）→ 丢弃
```

`AGENT_WRITE_MODE` 三种模式：

| 模式 | 行为 |
|---|---|
| `manual`（默认） | 每次写操作都要人工审批 |
| `auto` | 直接写入 |
| `mixed` | 白名单内的工具自动放行（`AGENT_WRITE_MODE_AUTO_TOOLS`） |

### 模型档案（后台配置）

模型配置**不在环境变量里**（规则 A12）—— 数据库 `md_agent_settings` 是唯一权威源：

- 后台页面：**智能体管理 → 模型档案**，配置 `base_url` / `api_key` / `model`
- 后端通过 `POST /api/internal/agent/config` 下发给 agent 服务
- agent 通过 `POST /api/internal/agent/config` 拉取，缓存 TTL = `AGENT_CONFIG_TTL`（默认 30s）
- `embedding_api_key` / `external_api_key` 以 **Fernet 密文**存储，展示时脱敏为 `sk-****abcd`

### 事件契约（SSE）

| 事件 | 含义 |
|---|---|
| `token` | 增量文本 |
| `citations` | 引用命中片段 |
| `tool_call` | 工具调用开始 / 结束 |
| `approval_required` | 写操作挂起，等待审批 |
| `usage` | token 用量 |
| `done` | 本轮结束 |

---

## 配置说明

### 环境变量加载机制

配置分三个来源，**优先级从高到低**：

```text
系统环境变量  >  项目根目录 .env 文件  >  代码内默认值（Settings 的字段默认值）
```

后端通过 `pydantic-settings` 读取，规则如下：

- 所有配置项以 **`PER_DOC_`** 为前缀，字段名自动映射为大写
- 配置文件位置：**项目根目录 `.env`**（固定按 `backend/` 的上一级定位，不随工作目录变化）
- 找不到 `.env` 时全部使用代码内默认值，不会报错
- 列表类配置（`PER_DOC_CORS_ORIGINS`、`PER_DOC_UPLOAD_EXTENSIONS`）支持**逗号分隔**书写
- `PER_DOC_DB_PREFIX` 会自动补齐结尾下划线（写 `md` 与 `md_` 等价）
- 相对路径（数据库文件、附件目录、静态资源目录）一律相对**项目根目录 `per_doc/`** 解析

> ⚠️ **根目录 `.env` 已被 `.gitignore` 忽略，不会进仓库。** 每台机器需自行复制
> `.env.example` 为 `.env` 并修改。修改后需重启后端生效。
> 智能体服务同样从**项目根目录** `.env` 读取 `AGENT_*` 配置。

前端由 Vite 读取 `frontend/.env.development`（以及 `.env.production` 等按 mode 命名的文件）：

- 只有 **`VITE_` 前缀**的变量会暴露给浏览器代码
- Vite 的 `loadEnv` 读取的是**进程环境变量 + 项目 `.env` 文件**的合并结果，
  因此 `start.sh` 中导出的 `VITE_API_TARGET` 会覆盖 `.env.development` 里的同名项
- 修改前端环境变量需**重启 dev server**

### 后端环境变量

全部配置以 `PER_DOC_` 前缀读取自**项目根目录** `.env`（模板见 `.env.example`）。

**站点与网络**

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `PER_DOC_SITE_NAME` | `per_doc` | 站点名 |
| `PER_DOC_HOST` | `0.0.0.0` | 监听地址 |
| `PER_DOC_PORT` | `8281` | 监听端口 |
| `PER_DOC_DEBUG` | `false` | 调试模式 |
| `PER_DOC_CORS_ORIGINS` | `*` | 跨域白名单（逗号分隔） |
| `PER_DOC_STATIC_DIR` | `./data/static` | 站点静态资源目录（Logo / 默认封面） |
| `PER_DOC_DEFAULT_COVER` | `/static/images/default-cover.svg` | 默认封面路径 |

**数据库**

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `PER_DOC_DB_ADAPTER` | `sqlite` | 数据库适配器（`sqlite` / `postgresql`） |
| `PER_DOC_DB_PATH` | `./data/per_doc.db` | SQLite 文件路径 |
| `PER_DOC_DB_URL` | 空 | 完整连接串（非 SQLite 时必填，如 `postgresql+psycopg://user:pwd@host/db`） |
| `PER_DOC_DB_PREFIX` | `md_` | 表名前缀 |
| `PER_DOC_DB_ECHO` | `false` | 打印 SQL 语句（调试用，生产勿开） |

**会话与安全**

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `PER_DOC_SECRET_KEY` | 占位值 | **生产必须替换**，否则会话令牌可伪造；同时是模型 Key 加密的主密钥 |
| `PER_DOC_SESSION_BACKEND` | `cookie` | 会话后端 |
| `PER_DOC_SESSION_MAX_AGE` | `604800` | 会话有效期（秒，7 天） |
| `PER_DOC_SESSION_COOKIE_NAME` | `per_doc_session` | 会话 Cookie 名 |
| `PER_DOC_SESSION_COOKIE_SECURE` | `false` | 会话 Cookie 是否只走 HTTPS（生产启用） |
| `PER_DOC_ACCESS_COOKIE_NAME` | `per_doc_access` | 私有库访问凭据 Cookie 名 |
| `PER_DOC_CSRF_HEADER_NAME` | `X-CSRF-Token` | CSRF Token 的请求头名 |
| `PER_DOC_ALLOW_REGISTER` | `true` | 是否允许注册 |
| `PER_DOC_SESSION_INSTANCE_ID` | 空 | 会话实例标识，留空则每次进程重启自动失效旧会话 |
| `PER_DOC_REQUIRE_LOGIN` | `true` | 是否要求登录后才能浏览内容 |
| `PER_DOC_AGENT_SERVICE_TOKEN` | 空 | **服务间共享密钥**，必须与 `AGENT_SERVICE_TOKEN` 一致 |

**附件**

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `PER_DOC_UPLOAD_DIR` | `./data/uploads` | 附件目录 |
| `PER_DOC_MAX_UPLOAD_SIZE` | `104857600` | 单文件上限（100 MB） |
| `PER_DOC_UPLOAD_EXTENSIONS` | `txt,md,pdf,png,jpg,jpeg,gif,zip` | 允许上传的扩展名（逗号分隔） |

**导出**

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `PER_DOC_ENABLE_EXPORT` | `false` | 是否开启导出 |
| `PER_DOC_EXPORT_FONT` | 空 | PDF 导出中文字体（留空自动探测系统路径） |

> **生成 `PER_DOC_SECRET_KEY`**：
> ```bash
> python -c "import secrets; print(secrets.token_urlsafe(48))"
> ```

> **运行时配置以数据库为准**：站点名、公告、是否允许注册、管理员白名单等以
> `md_options` 表中的值为准，后台修改后**立即生效，无需重启**。
> `.env` 中的同名项仅在**首次建库**时用于初始化。

### 智能体服务环境变量

以 `AGENT_` 前缀读取自**项目根目录** `.env`（完整清单见 `.env.example`）。

**服务与鉴权**

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `AGENT_SERVICE_HOST` | `127.0.0.1` | 监听地址 |
| `AGENT_SERVICE_PORT` | `8382` | 监听端口 |
| `AGENT_SERVICE_TOKEN` | 空 | **服务间鉴权令牌**，必须与 `PER_DOC_AGENT_SERVICE_TOKEN` 一致；留空则拒绝一切业务请求 |
| `AGENT_TOKEN_HEADER_NAME` | `X-Agent-Token` | 校验服务间请求来源的请求头名 |
| `AGENT_DEBUG` | `false` | 调试模式 |

**上游后端**

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `AGENT_PER_DOC_BASE_URL` | `http://127.0.0.1:8281` | 智能体回调后端的基地址 |
| `AGENT_PER_DOC_TIMEOUT` | `30` | 调用后端的超时（秒） |
| `AGENT_PER_DOC_MAX_RETRIES` | `2` | 网络错误 / 5xx 的重试次数（4xx 不重试） |
| `AGENT_LLM_MAX_RETRIES` | `2` | 单次模型调用的重试次数 |

**落库模式与审批**

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `AGENT_WRITE_MODE` | `manual` | `auto` 直接写入 / `manual` 人工审批（默认）/ `mixed` 白名单自动 |
| `AGENT_WRITE_MODE_AUTO_TOOLS` | 空 | `mixed` 模式下自动放行的工具名（逗号分隔） |
| `AGENT_APPROVAL_TTL` | `3600` | 审批挂起超时（秒），超时自动拒绝 |
| `AGENT_MAX_TOOL_STEPS` | `8` | 单轮工具调用上限，防死循环 |

**运行与存储**

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `AGENT_CONFIG_TTL` | `30` | 配置缓存 TTL（秒）——「后台改配置多久生效」的上界 |
| `AGENT_SKILLS_DIR` | `./skills` | Skills 目录（相对 `agent/`） |
| `AGENT_DB_PATH` | `./data/agent.db` | LangGraph Checkpointer / 会话库 SQLite 路径 |
| `AGENT_SANDBOX_ENABLED` | `true` | 沙箱开关（不建议关闭） |
| `AGENT_SANDBOX_TIMEOUT` | `30` | 脚本墙钟超时（秒） |
| `AGENT_SANDBOX_MAX_MEMORY_MB` | `256` | 脚本内存上限（MB） |
| `AGENT_SANDBOX_MAX_OUTPUT_BYTES` | `1048576` | 脚本 stdout 上限（字节） |
| `AGENT_SANDBOX_ALLOWED_MODULES` | 见模板 | 沙箱内允许 import 的模块白名单（逗号分隔） |

> **模型 / 嵌入 / 联网搜索配置不在环境变量里**（规则 A12）：
> 数据库 `md_agent_settings` 是唯一权威源，由后台「智能体管理」维护。

### 前端环境变量

Vite 仅暴露 `VITE_` 前缀的变量，读取自 `frontend/.env.development`
（`start.sh` 会用根 `.env` 的值覆盖同名项）。

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `VITE_API_BASE` | `/api` | API 前缀，留空则走 Vite 代理 |
| `VITE_API_TARGET` | `http://127.0.0.1:8281` | dev 代理目标后端地址（**必须写 `127.0.0.1`**） |
| `VITE_DEV_PORT` | `5173` | dev server 端口 |

### 站点配置（后台可改）

| 配置项 | 作用 |
|---|---|
| `site_name` | 站点名称 |
| `site_description` | 首页公告 |
| `allow_register` | 是否允许注册 |
| `admin_accounts` | 管理员账号白名单（后台准入 **与内容写权限** 的唯一依据，逗号分隔） |
| `max_upload_size` | 附件大小上限（字节） |
| `upload_extensions` | 允许上传的后缀 |
| `markdown_theme` | Markdown 主题 |
| `export_font` | PDF 导出字体路径 |
| `logo` / `default_cover` | 站点 Logo、默认封面 |

> 导出功能开关（`PER_DOC_ENABLE_EXPORT`）当前仍以 `.env` 为准，尚未纳入后台配置。

---

## 数据库与迁移

### 初始化

```bash
cd backend
..\.venv\Scripts\python -m scripts.init_db --admin admin --password '你的密码'
```

- 自动执行 Alembic 迁移到 head
- 创建管理员账号（已存在则跳过）
- 写入默认系统配置项
- 不传 `--password` 时随机生成并打印

### Alembic

```bash
cd backend
..\.venv\Scripts\python -m alembic upgrade head          # 升级到最新
..\.venv\Scripts\python -m alembic revision --autogenerate -m "message"
```

> `start.sh` 启动时会自动执行 `alembic upgrade head`，无需手动迁移。

现有迁移脚本：

| 版本 | 内容 |
|---|---|
| `0001_create_initial_tables.py` | 7 张业务表 |
| `0002_create_fts_index_table.py` | FTS5 索引表 |
| `0003_add_avatar_path_column.py` | 用户头像字段 |
| `0004_create_agent_settings_table.py` | 智能体配置表 |
| `0005_create_agent_chunks_tables.py` | 切片 / 向量 / FTS 派生索引表 |
| `0006_create_agent_skills_table.py` | 用户私有 Skills 表 |

### 其他运维脚本

| 脚本 | 作用 |
|---|---|
| `scripts/init_db.py` | 建库 + 创建管理员 + 初始化配置 |
| `scripts/rebuild_search_index.py` | 重建全文索引 |
| `scripts/evaluate_search.py` | 检索效果评估 |
| `scripts/generate_golden.py` | 生成渲染基准文件（golden） |
| `scripts/add_test_admin.py` | 添加测试管理员 |
| `scripts/setup_siliconflow.py` | 一键写入 SiliconFlow 模型档案 |
| `scripts/e2e_check.py` | 端到端验收 |
| `scripts/verify_agent_usage.py` | 智能体用量核对 |
| `scripts/migrate_legacy_data.py` | 存量数据迁移（幂等） |

---

## 测试与自测

### 后端

```bash
cd backend
..\.venv\Scripts\python -m pytest tests -q        # 全量单测
..\.venv\Scripts\python -m pytest tests -q --cov=app --cov-report=term
..\.venv\Scripts\python -m ruff check app
..\.venv\Scripts\python -m mypy app
```

### 智能体服务

```bash
cd agent
..\.venv\Scripts\python -m pytest tests -q
..\.venv\Scripts\python -m ruff check app tests
..\.venv\Scripts\python -m mypy app

# 自检脚本
..\.venv\Scripts\python -m scripts.check_skills   # skill 本身是否合规
..\.venv\Scripts\python -m scripts.check_per_doc   # per_doc 侧连通性
```

### 前端

```bash
cd frontend
npm run type-check        # vue-tsc 类型检查
npm run lint              # ESLint
npm run format            # Prettier 格式化
npm run build             # 生产构建（含类型检查）
```

前端业务自测脚本（vite-node 运行，含真实 HTTP 联调）：

| 命令 | 覆盖内容 |
|---|---|
| `npm run check:registry` | 插件注册表 |
| `npm run check:api` | API 层 |
| `npm run check:stores` | 状态层 |
| `npm run check:tree` | 文档树 |
| `npm run check:editor` | 编辑器动作 |
| `npm run check:draft-sync` | 草稿同步 |
| `npm run check:text-patch` | 文本增量更新 |
| `npm run check:history` | 历史版本 |
| `npm run check:admin` | 后台与权限边界 |
| `npm run check:profile` | 个人设置 |
| `npm run check:responsive` | 响应式 |
| `npm run check:markdown` | Markdown 渲染 |
| `npm run check:agent-settings` | 智能体配置页 |
| `npm run check:agent-diff` | 智能体审批 Diff |
| `npm run check:agent-skills` | Skills 管理页 |

---

## 扩展插槽

### 后端插槽

契约唯一来源：`backend/app/plugins/base.py`（`typing.Protocol`，不强制继承）。

| 插槽 | Protocol | 用途 | 状态 |
|---|---|---|---|
| 文件解析 | `DocumentParser` | PDF / Word / Excel / OCR → Markdown | ⬜ 仅接口 |
| 向量索引 | `VectorIndexer` | 切片 → Embedding → 向量库 | ⬜ 仅接口 |
| 智能体 | `DocumentAgent` | 检索增强问答 | ⬜ 仅接口（由独立 `agent/` 服务实现） |
| 工具 | `AgentTool` | 智能体可调用的外部工具 | ⬜ 仅接口（由独立 `agent/` 服务的工具注册表实现） |
| 渲染器 | `MarkdownRenderer` | Markdown → HTML | ✅ `markdown-it` |
| 导出器 | `DocumentExporter` | PDF / EPUB / DOCX | ✅ `pdf` |
| 存储后端 | `StorageBackend` | 本地 / 对象存储 | ✅ `local-fs` |

**接入五步**：定义 Protocol → 实现 → 注册 → 写单测 → service 通过 registry 调用。

当前已注册插件可通过 `GET /api/plugins` 查询。

### 前端插槽

契约唯一来源：`frontend/src/plugins/base.ts`。

| 插槽 | 契约 | 用途 | 状态 |
|---|---|---|---|
| 渲染器扩展 | `RendererPlugin` | 内置渲染之后追加处理 | ✅ |
| 侧边面板 | `PanelPlugin` | AI 对话等侧栏 | ✅ |
| 工具栏扩展 | `ToolbarExtension` | 编辑器按钮 | ✅ |

---

## 开发规范

规则文件随代码一起版本管理，clone 后即可获得同样的约束：

| 文件 | 作用范围 |
|---|---|
| `.cursor/rules/global.mdc` | 前后端全部代码 |
| `.cursor/rules/personal.mdc` | 前后端全部代码 |
| `backend/rules/backend.mdc` | `backend/**/*.py` |
| `frontend/rules/frontend.mdc` | `frontend/src/**` |

优先级：`personal.mdc` → `global.mdc` → `frontend.mdc` / `backend.mdc`（冲突时更具体者优先）。

索引见 [`RULES.md`](RULES.md)。

---

## 常见问题

**Q：端口 8281 被占用怎么办？**
修改根目录 `.env` 的 `PER_DOC_PORT` 与 `VITE_API_TARGET` 保持一致即可
（`start.sh` 也会自动顺延端口）。

**Q：启动脚本报「服务令牌不一致」？**
后端用 `PER_DOC_AGENT_SERVICE_TOKEN`，智能体用 `AGENT_SERVICE_TOKEN`，
两者必须**完全一致**。改其中一个，另一个也要同步改。

**Q：智能体服务启动后模型列表是空的？**
模型档案存在数据库 `md_agent_settings` 表，不在环境变量里。
在后台「智能体管理 → 模型档案」配置，或运行 `scripts/setup_siliconflow.py` 一键写入。

**Q：忘记管理员密码？**
重新执行 `init_db --admin admin --password '新密码'`（账号已存在时会跳过），
或删除该账号后重建。

**Q：普通用户想获得编辑权限？**
由管理员在后台「用户」Tab 点「设为管理员」即可 —— 管理员资格存放在
`md_options.admin_accounts` 白名单里，改完**立即生效，无需重启**。
注意不能撤销自己的资格（会立刻失去后台入口）。

**Q：普通用户点了编辑按钮没反应？**
正常现象：普通用户只读，编辑按钮、树节点的「新建 / 删除」、拖拽排序、
首页的「新建文档库」都会**隐藏**（不是置灰），编辑页路由也会被守卫拦下。
这是两级身份模型的预期行为，不是 bug。

**Q：提示 `ModuleNotFoundError: No module named 'fastapi'`？**
当前解释器不是虚拟环境里的那个。用 `.venv/Scripts/python.exe`（Windows）
或 `.venv/bin/python`（Linux / macOS）执行命令，或先激活虚拟环境。

**Q：`npm install` 很慢或超时？**
切换国内镜像：`npm config set registry https://registry.npmmirror.com`，再重试。

**Q：搜索搜不到内容？**
执行 `python -m scripts.rebuild_search_index.py` 重建索引，
或调用后台管理页的「索引重建」。

**Q：PDF 导出中文乱码？**
在根目录 `.env` 中指定中文字体，例如
`PER_DOC_EXPORT_FONT=C:\Windows\Fonts\simhei.ttf`。

**Q：改了 `.env` 没生效？**
后端与智能体配置都在**进程启动时**读取，需**重启对应服务**。
注意 `md_options` 中的站点配置是另一套机制，在后台修改后立即生效、无需重启。

**Q：想清空所有本地数据重来？**
删除 `data/` 目录，然后重跑 `init_db`。`data/` 里的内容全部是运行时数据，不在版本控制内。

---

## 文档导航

| 你想知道 | 看哪份 |
|---|---|
| 系统现在长什么样？有哪些模块？ | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) —— 架构总纲 |
| 运行时怎么跑的？（启动序列 / 请求链路 / HTTP 层） | [`FRAMEWORK.md`](FRAMEWORK.md) —— 框架逻辑总览 |
| 前后端接口契约、状态码口径、接入陷阱 | [`docs/modules/CONTRACT.md`](docs/modules/CONTRACT.md) |
| 某个后端模块当初怎么设计的？ | [`docs/modules/BACKEND.md`](docs/modules/BACKEND.md) |
| 某个前端模块当初怎么设计的？ | [`docs/modules/FRONTEND.md`](docs/modules/FRONTEND.md) |
| 启动脚本 / 白屏 / 卡顿等工程可靠性改造 | [`docs/modules/REFACTORING.md`](docs/modules/REFACTORING.md) |
| 智能体模块怎么做的？ | [`docs/modules/AGENT.md`](docs/modules/AGENT.md) |
| 智能体重构的执行计划与进度台账 | [`docs/AGENT_EXECUTION_PLAN.md`](docs/AGENT_EXECUTION_PLAN.md) |
| 智能体服务自身说明 | [`agent/README.md`](agent/README.md) |
| 代码规范怎么定的？ | [`RULES.md`](RULES.md) |

完整索引见 [`docs/README.md`](docs/README.md)。

---

## 许可

内部项目，版权归项目所属组织所有。
