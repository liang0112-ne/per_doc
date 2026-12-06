# per_doc 智能体模块规划 & ARCHITECTURE 重构方案

> 状态：**方案已定稿，待开工**（未动任何代码）
> 版本：v3（2026-12-01）
> 适用范围：`per_doc` 仓库根目录，含 `docs/ARCHITECTURE.md` 重构方案
>
> **v2 变更**：按评审意见落实四项决定 ——
> ① 模型走 OpenAI 兼容协议（API 接入）② 落库支持「直接写入 / 人工介入」双模式自由切换
> ③ token 用量计入 per_doc 审计 ④ Skills 引入本地轻量沙箱（子进程级）执行脚本
>
> **v3 变更**：五项待定项全部确认 —— 默认落库模式 `manual` / 审批挂起 1 小时后自动拒绝 /
> 目标端点支持 tool calling / token 用量只落明细不做聚合报表 / 文档重构合并为一次提交。
> 本版已无待定项，可直接进入实施。
>
> **v4 变更（2026-12-01）**：提交粒度再调整 —— **M0 阶段（AG0–AG13）的全部改动统一在
> M0 完成后一次提交**，中途不单独提交。理由：M0 是一次连续的架构落地，
> 中途提交会产生「文档已拆但 agent 还没建」的中间态，对回滚与评审都不友好。
> 归档先行（`docs/history/`）仍然保证任一步出问题都能零成本回滚。

---

## 0. 结论摘要

| 问题 | 结论 |
|---|---|
| `docs/ARCHITECTURE.md` 要不要重构？ | **要，但方式是「拆分 + 归档」，不是重写**。总纲保留在原位并重写，历史完成记录按域拆到 `docs/modules/`，原文一字不改地归档到 `docs/history/`。详见 §2 |
| 智能体怎么独立？ | **独立进程 + 独立目录 + 独立依赖**：`agent/` 放在仓库根，独立 `pyproject.toml`，独立端口（8382），不把 langchain/langgraph 装进 per_doc 后端镜像。详见 §3 |
| per_doc 与智能体怎么交互？ | per_doc 后端做**薄代理**（`/api/agent/*`），前端只连 per_doc；agent 服务只信任来自 per_doc 的请求。详见 §4 |
| 模型怎么接？ | **OpenAI 对话协议 / OpenAI 兼容格式**，通过 `base_url` + `api_key` 接入任意兼容端点（DeepSeek / 通义 / 智谱 / OpenAI 官方 / Ollama / vLLM）。见 D7 |
| 落库要不要人工确认？ | **两种模式都支持，可自由切换**：全局默认（`manual`）+ 单次请求级覆盖 + 工具级白名单。见 D8 |
| token 用量怎么记？ | agent 侧聚合 `AIMessage.usage_metadata` → 回传 per_doc → 写入 `md_logs`，**只落明细不做聚合报表**。见 D12 |
| 沙箱怎么做？ | **本地子进程级轻量沙箱**（AST 白名单 + 子进程隔离 + 资源上限 + 禁网），不引 Docker。见 D11 |
| MVP 做多少？ | 1 个智能体（知识库问答）+ 1 个检索工具 + Skills 加载与沙箱执行 + SSE 流式。向量检索、知识库管理 agent、外部 Skill 导入推迟到 M1/M2。详见 §7 |

---

## 1. 现状诊断

### 1.1 代码现状（已核对）

| 维度 | 现状 | 评价 |
|---|---|---|
| 后端分层 | `api → services → plugins(base+registry) → models → db`，单向依赖，边界清晰 | ✅ 健康，无需改动 |
| 插件插槽 | `base.py` 定义 7 个 Protocol，`registry.py` 唯一注册入口，`agent/` `tool/` `indexer/` 三个空插槽已预留 | ✅ 插槽设计正确，是本次扩展的地基 |
| 全文检索 | FTS5 + jieba，已分词口径统一，有降级与自愈重建 | ✅ 可直接被智能体复用，是 MVP 检索层的现成底座 |
| 权限模型 | 两级身份（管理员 / 普通用户），白名单实时查库 | ⚠️ 智能体若自行实现权限会出现第二套口径，必须避免（见 D8） |
| 写操作鉴权 | 依赖层 `require_writer` + CSRF Token | ⚠️ 服务间调用不能走浏览器 CSRF 流程，需另设内部通道（D8） |
| 审计 | 写操作中间件统一落 `md_logs` | ✅ 智能体的写操作与 token 用量应同样进审计表 |

### 1.2 文档现状（问题所在）

`docs/ARCHITECTURE.md` 当前 **3374 行 / 318 KB**，结构如下：

| 章节 | 行数区间 | 性质 | 问题 |
|---|---|---|---|
| §1–§4 定位/技术栈/总体架构/插槽 | 1–163 | 稳定事实 | ✅ 保留，是「总纲」的价值所在 |
| §5 模块进度总表 + 5.4 遗留待办总清单 | 164–440 | 活文档（进度表） | ✅ 保留，但 5.4 的 A/B/D 类已全部闭环，只剩 C 类部署期条目 |
| **§6 模块完成记录（B1–B16 / F1–F17 / R1–R6）** | **441–3335** | **纯历史归档** | ❌ **占全文 86%**，且内容全是「已完成」的设计决策与实测记录 |
| §6.5 前端接入契约 | 1987–2335 | 活契约 | ✅ 独立成文有价值，建议抽成 `docs/modules/CONTRACT.md` |
| §7 目录交付物 | 2336–2382 | 稳定事实 | ✅ 保留 |

**核心矛盾**：
1. **信噪比失衡** —— 文件 86% 是已完结的历史记录，新增一个模块要在一个 3000 行的历史档案里找位置，规则 §12「每完成一个模块必须回填」这条强制约定正在制造维护成本而非价值。
2. **「事实来源」名不副实** —— 一份 318KB 的文件没法当事实来源查；读者要的是「现在系统长什么样」，而不是「B7 当时为什么这么设计」。
3. **单文件违反项目自身的行数约束** —— 全局规则限制 Python 400 行 / Vue 300 行，文档没有对等约束，但同样的复杂度必然带来同样的维护问题。
4. **脚本耦合** —— `backend/scripts/count_legacy_todos.py` 硬编码解析 `ARCHITECTURE.md` 的 `## 6.` 起点与 `**遗留待办**` 区块格式，重构后必须同步改指向。

**但**：不能简单删掉 §6。里面的「关键决策」「实测结果」「与设计的偏差」是**历史决策的证据**，删了就再也无法回答「为什么当初这么选」。所以方案是**归档而非删除**。

---

## 2. `docs/ARCHITECTURE.md` 重构方案

### 2.1 目标结构

```text
per_doc/docs/
├── ARCHITECTURE.md          # ★ 架构总纲（重写，控制在 700–900 行）
│                             #   定位 / 全景图 / 分层 / 插槽 / 进度总表 / 契约索引 / 待办
├── modules/
│   ├── BACKEND.md           # B 系列模块档案（含原 §6 后端部分）
│   ├── FRONTEND.md          # F 系列模块档案（含原 §6 前端部分 + §6.5 契约）
│   ├── AGENT.md             # ★ 新增：智能体模块设计（本次新增内容的主载体）
│   └── REFACTORING.md       # R 系列（工程可靠性）模块档案
├── history/
│   └── ARCHITECTURE-2026-12.md   # ★ 原 ARCHITECTURE.md 全文，一字不改
└── README.md                # 文档导航：哪份文档回答什么问题
```

### 2.2 迁移映射表

| 原文位置 | 迁移到 | 处理方式 |
|---|---|---|
| §1–§4 | `ARCHITECTURE.md` | **重写并扩充**：新增「双服务全景图」与「智能体边界规则」 |
| §5.1 / §5.2 进度总表 | `ARCHITECTURE.md` | 原样保留 + 新增 `AG1–AGn` 行 |
| §5.3 里程碑 | `ARCHITECTURE.md` | 保留 + 新增 M8/M9 智能体里程碑 |
| §5.4 遗留待办 | `ARCHITECTURE.md` | **精简**：A/B/D/E 类已闭环，移入 `modules/*.md`；只保留未闭环的 C 类部署项与新增智能体待办 |
| §6 B1–B16 | `modules/BACKEND.md` | 迁移 + 每模块加统一小节结构（见 §2.3） |
| §6 F1–F17、§6.5 契约 | `modules/FRONTEND.md` | 迁移 |
| §6 R1–R6 | `modules/REFACTORING.md` | 迁移 |
| §7 目录交付物 | `ARCHITECTURE.md` | 更新（加入 `agent/`） |
| 全文 | `history/ARCHITECTURE-2026-12.md` | 原样归档，文件头加一段「本文档已于 2026-12-01 归档」的说明 |

### 2.3 模块档案统一结构

每个模块在 `modules/*.md` 中固定用同一套小节，方便横向检索与脚本解析：

```markdown
### B7 文档模块

**状态**：✅ 完成（2026-11-24）　**依赖**：B6, B3

#### 设计要点
- ...

#### 关键决策
1. **...**：为什么这么选（放弃了什么方案）

#### 实现与设计的偏差
- ...

#### 遗留待办
- [ ] ...

#### 遗留观察
- ...
```

> 保留 `遗留待办` / `遗留观察` 这两个**原样的小节标题**，是为了让 `count_legacy_todos.py` 的解析规则（正则 `^\*\*遗留(待办|观察)\*\*$`）继续可用 —— 见 §2.5。

### 2.4 迁移步骤（合并为一次提交）

按评审意见，5 个步骤**合并为一次提交**完成。合并提交仍需保证中间状态可验证 —— 手段是先在本地逐步做完并自测，最后 `git add` 一次性提交。

| # | 步骤 | 验证方式（合并提交前逐项自测） |
|---|---|---|
| 1 | 复制原文件到 `docs/history/ARCHITECTURE-2026-12.md`，加归档说明头 | `git diff` 应显示新文件内容与原文逐字节一致（除文件头） |
| 2 | 建 `docs/modules/` 与 `docs/README.md`，把 §6 按域切三份 | `python -m scripts.count_legacy_todos` 改造后跑一次，条目数与改造前一致 |
| 3 | 重写 `docs/ARCHITECTURE.md` 总纲 | 人工评审：总纲能否独立回答「系统现在长什么样」 |
| 4 | 改 `count_legacy_todos.py` 指向 `docs/modules/*.md` | 脚本输出与第 2 步前**完全一致**（区块数/条目数/已闭环数） |
| 5 | 同步 `README.md`、`FRAMEWORK.md` 的文档索引与目录结构 | 链接可达性检查 |

**风险控制**：第 1 步的归档是安全网 —— 任何一步出问题都可以从 `history/` 原样恢复。合并提交虽然一次交付，但因为归档先行，回滚成本仍是零。

### 2.5 连带影响（必须一并处理）

| 连带项 | 处理方式 |
|---|---|
| `backend/scripts/count_legacy_todos.py` | 改为扫描 `docs/modules/*.md`（去掉 `## 6.` 起点假设，改为按 `### ` 标题分段），输出增加「按文件分组」 |
| `README.md`「开发规范」小节指向的架构事实来源 | 改为 `docs/ARCHITECTURE.md`（总纲）+ `docs/modules/`（模块档案）两个入口 |
| `FRAMEWORK.md`（框架逻辑总览，510 行） | 内容与总纲有重叠。建议**保留独立**，定位为「运行时逻辑说明书」（启动序列、请求链路、HTTP 层），与「架构设计」分工。目录结构图需加入 `agent/` |
| `.cursor/rules/global.mdc` §14「总体设计文档维护」 | 明确「回填 `docs/ARCHITECTURE.md` 的模块状态表 + 对应 `docs/modules/*.md` 的模块档案」两处 |
| `count_legacy_todos.py` 在 §5.4 里被引用的数字 | §5.4 精简后不再引用具体条数，或改为引用脚本实时输出 |

---

## 3. 智能体模块总体架构

### 3.1 目录结构

```text
per_doc/
├── agent/                        # ★ 独立智能体服务（独立进程 / 独立依赖 / 独立端口）
│   ├── pyproject.toml            # 独立依赖：langchain / langgraph / langchain-core
│   ├── README.md                 # 服务启动说明、模型配置、扩展指南
│   ├── app/
│   │   ├── main.py               # 独立 FastAPI 应用（:8382），异常收敛 + 路由挂载
│   │   ├── core/
│   │   │   ├── config.py         # 独立配置前缀 AGENT_（模型、密钥、per_doc 地址）
│   │   │   ├── exceptions.py     # 业务异常基类（不与 per_doc 的 core 耦合）
│   │   │   ├── auth.py           # 服务间鉴权：共享密钥 + 请求来源校验
│   │   │   └── logging.py
│   │   ├── llm/
│   │   │   ├── factory.py        # ★ OpenAI 兼容协议接入（base_url + api_key）
│   │   │   └── usage.py          # ★ token 用量采集与聚合（D12）
│   │   ├── graph/
│   │   │   ├── state.py          # 状态 schema（TypedDict + reducer）
│   │   │   ├── builder.py        # 状态图构建：节点 → 边 → 条件路由
│   │   │   ├── nodes.py          # 节点实现：检索 / 回答 / 工具 / 总结
│   │   │   ├── checkpointer.py   # 会话持久化（SQLite）
│   │   │   └── middleware.py     # ★ HITL 中间件装配（按模式动态配置，D8）
│   │   ├── agents/
│   │   │   ├── base.py           # 智能体契约（Protocol）+ 元信息
│   │   │   ├── registry.py       # 智能体注册表（唯一注册入口）
│   │   │   ├── prompt.py         # 系统提示词渲染 + A8 防护
│   │   │   ├── skill_selector.py # skill 关键词预选（英文词 + 中文二元组）
│   │   │   ├── runner.py         # 装配计划 → 建图 → 流式执行
│   │   │   └── kb_qa.py          # ★ 知识库问答智能体（MVP）
│   │   ├── tools/
│   │   │   ├── base.py           # 工具契约（Protocol）
│   │   │   ├── registry.py
│   │   │   └── per_doc_tools.py  # 调用 per_doc API 的工具（search / get_document）
│   │   ├── skills/
│   │   │   ├── base.py           # SkillManifest（第一层）/ ParsedSkill（第二层）
│   │   │   ├── parser.py         # frontmatter 解析 + 字段校验（纯函数）
│   │   │   ├── loader.py         # 目录扫描 + 正文加载 + 脚本定位（路径越权防护）
│   │   │   ├── registry.py       # 运行时注册表（渐进加载 + allowed-tools 映射）
│   │   │   ├── script_runner.py  # 脚本执行（交沙箱，规则 A9）
│   │   │   └── bootstrap.py      # 启动装配（严格模式）
│   │   ├── sandbox/              # ★ 本地轻量沙箱（D11）
│   │   │   ├── base.py           # SandboxBackend Protocol + 结果结构
│   │   │   ├── ast_guard.py      # AST 白名单校验（纯函数，易单测）
│   │   │   ├── policy.py         # 沙箱策略（模块白名单 / 资源上限 / 环境变量白名单）
│   │   │   ├── limits.py         # 资源上限实现（Windows Job Object / POSIX rlimit）
│   │   │   └── subprocess_backend.py  # 默认实现：子进程隔离 + 超时 + 资源限制
│   │   ├── retrieval/
│   │   │   └── hybrid.py         # 检索策略（MVP：FTS；M2：+向量）
│   │   ├── integrations/
│   │   │   └── per_doc_client.py # per_doc HTTP 客户端（透传用户身份）
│   │   └── schemas/              # Pydantic 契约
│   ├── skills/                   # ★ 自带 skills 目录（本地，可直接编辑）
│   │   ├── kb-answer/SKILL.md
│   │   └── kb-curation/SKILL.md
│   ├── tests/
│   └── data/                     # 会话库（SQLite，独立文件）
│
├── backend/                      # per_doc 主服务（:8281），只加薄代理层
│   └── app/
│       ├── api/agent.py          # ★ 代理路由（解析/校验/转发/SSE 透传）
│       ├── services/agent_proxy_service.py  # 代理业务逻辑
│       └── clients/agent_client.py           # agent 服务 HTTP 客户端
│
└── frontend/src/
    ├── views/AgentChatView.vue   # ★ 独立对话页
    ├── composables/useAgentChat.ts
    ├── api/agent.ts              # 前端 HTTP 出口（唯一）
    └── stores/agent.ts           # 对话状态（Pinia）
```

### 3.2 双服务全景图

```text
┌──────────────┐  HTTP(SSE)  ┌─────────────────────────────────────┐
│  浏览器前端   │ ───────────▶ │  per_doc 后端 :8281                 │
│  Vue 3       │              │  api/agent.py → agent_proxy_service  │
└──────────────┘              │        │ client/agent_client        │
                              │        ▼  内部调用（共享密钥）        │
                              │  ┌───────────────────────────────┐  │
                              │  │  agent 服务 :8382             │  │
                              │  │  graph(节点/边/状态)          │  │
                              │  │  agents/kb_qa                 │  │
                              │  │  tools/ ─────► per_doc API ◄──┼──┼──┐
                              │  │  skills/ → sandbox/ 子进程    │  │  │
                              │  └───────────────────────────────┘  │  │ 工具调用时
                              │        ▲ 透传用户 session Cookie    │  │ 携带调用者身份
                              │        └──────────────────────────┘  │  ▼
                              │  api/spaces, api/search, ...       │
                              └─────────────────────────────────────┘
```

**关键点**：agent 服务**不直连 per_doc 数据库**。它通过 per_doc 的 HTTP API 访问文档，**身份透传调用者的 session Cookie**，因此权限判定完全复用 per_doc 现有的两级模型，不出现第二套口径。

### 3.3 依赖方向约束

```text
agent/app/tools → agent/app/integrations → per_doc HTTP API
agent/app/agents → agent/app/graph → agent/app/llm
agent/app/agents → agent/app/skills → agent/app/sandbox
agent/app/graph → agent/app/tools（经注册表）
```

- agent 服务**不 import** per_doc 的任何 Python 包（两者是独立进程、独立依赖）。
- 两侧通过 HTTP + JSON 契约耦合，契约变更需同步两侧。
- per_doc 后端**不 import** langchain / langgraph —— 依赖不进入 per_doc 镜像。

---

## 4. 交互契约

### 4.1 前端 → per_doc → agent

| 方法 | 路径（per_doc 侧） | 说明 |
|---|---|---|
| `GET` | `/api/agent/agents` | 列出可用智能体（名称、能力、描述） |
| `GET` | `/api/agent/conversations` | 会话列表（当前用户） |
| `POST` | `/api/agent/conversations` | 新建会话，返回 `conversation_id` |
| `DELETE` | `/api/agent/conversations/{id}` | 删除会话 |
| `POST` | `/api/agent/chat` | **SSE 流式**对话，请求体 `{conversation_id, agent, message, write_mode?}` |
| `POST` | `/api/agent/approvals` | **提交人工审批决策**（HITL 恢复），请求体 `{conversation_id, thread_id, decisions[]}` |

SSE 事件类型（`event:` 字段）：

| 事件 | 载荷 | 前端处理 |
|---|---|---|
| `token` | `{text}` | 追加到当前气泡 |
| `citations` | `{sources: [{document_id, space_key, title, snippet}]}` | 渲染引用来源列表 |
| `tool_call` | `{name, args}` | 展示「正在检索文档库…」 |
| `approval_required` | `{request_id, tool, args, preview}` | ★ 渲染审批卡片（approve / edit / reject） |
| `usage` | `{input_tokens, output_tokens, total_tokens}` | 可选：展示本轮 token 消耗 |
| `done` | `{message_id, conversation_id}` | 结束流，固化消息 |
| `error` | `{code, message}` | 统一错误提示 |

### 4.2 agent → per_doc（工具调用）

agent 服务调用 per_doc 现有 API，携带**调用者的 session Cookie**：

| 工具 | 调用 | 用途 |
|---|---|---|
| `search_documents` | `GET /api/search?q=...` | 检索文档（FTS5），返回带 snippet 的结果 |
| `get_document` | `GET /api/spaces/{key}/documents/{id}` | 取完整正文用于精读 |

### 4.3 agent → per_doc（内部回写，token 用量）

| 方法 | 路径（per_doc 侧） | 说明 |
|---|---|---|
| `POST` | `/api/internal/agent/usage` | 上报本轮 token 用量 → 写 `md_logs`（`action=agent_chat`） |

### 4.4 per_doc → agent（内部调用）

`client/agent_client.py` 调用 agent 服务：

| 方法 | 路径（agent 侧） | 说明 |
|---|---|---|
| `GET` | `/agent/agents` | 智能体清单 |
| `POST` | `/agent/chat` | SSE 流式对话（代理透传） |
| `POST` | `/agent/approvals` | 提交审批决策（恢复被 interrupt 的运行） |

**服务间鉴权**：请求头 `X-Agent-Token: <AGENT_SERVICE_TOKEN>`，两侧共享同一密钥（配置项，非数据库）；agent 服务拒绝无有效 Token 的请求。同时 agent 服务只监听内网/本机地址。

---

## 5. 关键技术决策

> 每条决策给出**推荐项**、**理由**与**代价**，避免后续反复讨论。

### D1. 智能体服务形态：**独立进程 + 独立目录 + 独立依赖**（推荐）

| 方案 | 优点 | 缺点 | 结论 |
|---|---|---|---|
| **A. 独立服务（同仓库 `agent/`）** | 依赖隔离（langchain 不进 per_doc 镜像）、可单独部署/扩缩容、故障不拖垮主服务、与「独立于 per_doc 各模块」的要求一致 | 多一个进程要启动与运维；跨进程调用多一跳 | ✅ **推荐** |
| B. 嵌进 per_doc 后端进程 | 零运维成本，直接复用 DB Session | langchain/langgraph 进 per_doc 镜像（体积 + 依赖冲突风险）；智能体崩溃影响文档服务；违背「独立」诉求 | ❌ |
| C. 拆成独立仓库 | 隔离最彻底 | 版本协同成本高，MVP 阶段过度设计；且要求「方案落在根目录下」暗示同仓 | ❌（预留：M2 后可拆） |

**代价**：MVP 阶段 `start.sh` 要多拉起一个进程，两端口。

### D2. 通信方向：**per_doc 做代理，前端只连 per_doc**（推荐）

- **推荐 A（代理）**：前端只认识 per_doc 的 `/api/agent/*`；per_doc 校验自己的会话后转发给 agent；SSE 由 per_doc 原样透传。
  - 优点：前端只有一套鉴权与 CSRF 流程；per_doc 的 `require_login` / 审计 / 限流统一生效；agent 服务无需暴露到公网。
  - 代价：多一跳转发；SSE 透传需处理连接关闭与背压。
- 备选 B（前端直连 agent）：少一跳，但前端要处理两套会话/Token，agent 服务必须暴露公网 —— 攻击面与运维复杂度都更高。
- **结论**：A。per_doc 侧代理层保持「薄」（不做业务判断、不做消息编排），只做鉴权 + 转发 + 错误翻译。

### D3. 检索方案：**MVP 复用 FTS5，不上向量库**（推荐）

| 方案 | 召回质量 | 成本 | 结论 |
|---|---|---|---|
| **A. FTS5 + jieba（复用 `search_service`）** | 关键词精确命中强；**同义改写召回弱** | 零新增依赖，索引已是生产级 | ✅ **推荐（MVP）** |
| B. 向量库（Chroma / pgvector）+ Embedding | 语义召回强 | 需新增模型服务 + 向量存储 + 索引同步点 + 文档更新时重建 | ⏭ M2 |
| C. 混合检索 | 最强 | 复杂度最高 | ⏭ M2，在 A 基础上加 B |

**代价**：用户问「这个功能怎么做」但文档写「实现方法」时，MVP 可能召不回。这是已知能力边界，需在 MVP 界面明示「当前为关键词检索」。

**架构预留**：`agent/app/retrieval/hybrid.py` 作为检索策略接口，MVP 只落 FTS 实现，M2 加向量实现时**主流程零改动**。

### D4. Skills 形态：**遵循 Agent Skills 开放规范**（推荐）

依据 Anthropic 主导的 [Agent Skills 开放标准](https://agentskills.io/specification)：

```text
skill-name/
├── SKILL.md          # 必需：YAML frontmatter + Markdown 指令正文
├── scripts/          # 可选：可执行脚本（★ 走沙箱执行，见 D11）
├── references/       # 可选：参考资料
└── assets/           # 可选：模板、资源
```

`SKILL.md` frontmatter 必填 `name`（≤64 字符，小写字母/数字/连字符，须与目录同名）与 `description`（≤1024 字符，须说明「做什么 + 何时用」）。可选 `license` / `compatibility` / `metadata` / `allowed-tools`。

- **渐进式加载**：启动时只把 `name` + `description` 注入上下文（供模型判断是否相关）；命中后才加载正文。这样 skill 数量增长不会撑爆上下文。
- **`allowed-tools` 映射**：skill 声明的 `allowed-tools` 直接映射到该 skill 运行时可见的工具白名单，实现「按 skill 收窄能力」。
- **MVP 范围**：仅支持**本地目录扫描**（`agent/skills/`）。外部导入（M2）：仓库导入（`git clone` 到 `agent/skills/` 后重启生效）或后台上传 zip。
- **不要求粘贴 SKILL.md**（按评审意见）：Skills 以目录为单位管理，用户通过编辑/新增目录来添加。

### D5. 会话与记忆：**LangGraph checkpointer（SQLite）**（推荐）

- `thread_id = f"{account}:{conversation_id}"`，天然按用户隔离。
- 用 `langgraph-checkpoint-sqlite` 的 `AsyncSqliteSaver`，落在 `agent/data/agent.db`，**独立于 per_doc 数据库**（避免跨进程写同一个 SQLite 文件的锁问题）。
- **HITL 依赖 checkpointer**：LangGraph 的 `interrupt()` 必须有 checkpointer 才能恢复 —— 这条是 D8 的前提。
- 代价：会话表在 agent 侧，per_doc 后台无法直接统计 —— 通过 agent 的 `GET /agent/conversations` 代理查询解决。

### D6. 智能体数量：**MVP 只做 1 个，但用注册表设计支持多智能体**

- `agents/base.py` 定义 Protocol，`agents/registry.py` 唯一注册入口（与 per_doc 插件注册表同构，但**独立实现**，不跨进程共享）。
- MVP 只实现 `kb_qa`（知识库问答）。
- M1 加 `kb_manager`（知识库管理：自动落库，写模式按 D8）。
- **代价**：注册表抽象在只有一个实现时略显超前 —— 但这是「智能体可扩展」的核心诉求，且实现成本极低，保留。

### D7. 模型接入：**OpenAI 对话协议 / OpenAI 兼容格式**（推荐，已按评审意见确定）

**协议约定**：agent 服务只认 OpenAI 的对话协议（`/v1/chat/completions` 风格的请求与响应）。任何提供 OpenAI 兼容接口的服务都能接：

| 端点 | `base_url` 示例 |
|---|---|
| OpenAI 官方 | `https://api.openai.com/v1` |
| DeepSeek | `https://api.deepseek.com/v1` |
| 通义千问 | `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| 智谱 | `https://open.bigmodel.cn/api/paas/v4` |
| 本地 Ollama | `http://127.0.0.1:11434/v1` |
| 自建 vLLM | `http://<host>:<port>/v1` |

**实现要点**：
- 用 `langchain.chat_models.init_chat_model(model=..., model_provider="openai", base_url=..., api_key=...)`（LangChain v1 的 openai provider 原生支持 `base_url`，因此兼容端点零额外适配代码）。
- 温度默认 `0.2`（问答场景低温，减少发散）。
- **密钥只存在 agent 服务的环境变量**（`AGENT_LLM_API_KEY`），**不入 per_doc 的 `md_options`**（那是运行时可改配置，密钥不适合放后台可改的表）。
- **超时与重试**：模型调用设显式超时（默认 60s）与最多 2 次重试；重试只针对网络错误与 5xx，不对 4xx 重试。
- **token 用量**：OpenAI 兼容协议的标准响应含 `usage`，LangChain 会映射到 `AIMessage.usage_metadata`（`input_tokens` / `output_tokens` / `total_tokens`）→ 供 D12 使用。部分自建端点可能不回 `usage`，此时降级为近似估算（见 D12）。
- **tool calling**：目标端点**已确认支持**（OpenAI 兼容协议的标准能力），`init_chat_model` 的 openai provider 原生透传 `tools` / `tool_calls`，无需额外适配。M0-2 的连通性脚本需实测验证一次。

**代价**：需要在 agent 服务侧配一份 `.env`；不同厂商的 tool-calling 支持度有差异（`tool_calls` 是 OpenAI 兼容协议的一部分，绝大多数兼容端点都支持，但需在连通性测试中验证）。

### D8. 落库模式：**「直接写入 / 人工介入」双模式，自由切换**（推荐，已按评审意见确定）

**模式定义**（三档）：

| 模式 | 行为 | 适用 |
|---|---|---|
| `auto`（自动） | 写工具直接执行 | 批量整理、可信场景、演示 |
| `manual`（人工） | 所有写工具在执行前中断，等待人工审批 | 关键内容、审核流程 |
| `mixed`（混合） | 白名单工具自动执行，其余进审批 | 批量整理 + 关键内容并存 |

**默认模式：`manual`（已确认）** —— 安全默认值。任何写操作都先经人工确认，避免智能体误写内容。

**三级覆盖顺序**（后者覆盖前者）：

```text
全局默认（AGENT_WRITE_MODE）
  → 智能体级默认（agents/base.py 里每个智能体可声明）
    → 单次请求级覆盖（前端聊天框的模式选择器，随请求传入 write_mode）
```

→ 最终解析出该次请求实际生效的 `write_mode`。

**实现机制**：
- 用 LangChain v1 的 `HumanInTheLoopMiddleware`，`interrupt_on` 按生效模式动态配置：

```python
HumanInTheLoopMiddleware(
    interrupt_on={
        "create_document": InterruptOnConfig(
            allowed_decisions=["approve", "edit", "reject"]
        ),
    }
)
```
- `interrupt_on` 在 agent 创建时确定，因此实现上**按请求构建 agent**（`create_agent` 构造开销很小，无需缓存）。备选是用 `when` 谓词从 state 读模式，但 per-request 构建更直白、更好测。
- **审批流**：
  1. 智能体调用写工具 → LangGraph `interrupt()` 挂起，checkpoint 落盘；
  2. agent 服务通过 SSE 发 `approval_required` 事件（含工具名、参数、影响范围预览）；
  3. 前端渲染审批卡片，用户选 **批准 / 编辑参数 / 拒绝**；
  4. 前端调 `POST /api/agent/approvals` 提交决策；
  5. agent 服务用 `Command(resume=decisions)` 恢复运行，SSE 继续流出后续内容。
- **拒绝**时，工具结果以「已被人工拒绝」回传给模型，让模型向用户解释，而不是直接报错中断。
- **编辑**让用户改写工具参数（例如改文档名、改目标父节点、改 Markdown 内容），改完再执行 —— 这是 `edit` 决策的核心价值。
- **审批挂起超时：1 小时（已确认）**。配置项 `AGENT_APPROVAL_TTL=3600`。超时的被 interrupt 运行由后台清理任务**自动拒绝**并恢复（模型收到「审批超时未响应，已自动拒绝」的工具结果）→ 不会永久占用 checkpoint 与连接资源。

**安全前提**：无论哪种模式，agent 的写操作都**必须**经 per_doc 的内部通道（D8 的服务间写路径），per_doc 侧按操作者账号做权限判定并强制审计。模式只决定「是否先问人」，不决定「能不能写」。

**代价**：多一套审批 UI 与恢复逻辑；被 interrupt 的运行会挂起直到用户响应（超长 TTL 见上文 `AGENT_APPROVAL_TTL`）。

### D9. 流式：**SSE**（推荐）

- 理由：对话场景必须流式，否则首字延迟体验差；SSE 比 WebSocket 简单（单向够用），且天然穿透 HTTP 代理。
- per_doc 侧用 `StreamingResponse` 透传 agent 的 SSE，**逐块转发不做缓冲**。
- 代价：需要处理客户端断连时的上游取消（`asyncio` 取消传播）。

### D10. ARCHITECTURE 重构方式：**拆分归档，不重写历史**（推荐）

- 重写 = 丢失「为什么当初这么选」的历史决策证据，且 diff 巨大无法评审。
- 拆分归档 = 总纲重写（有评审价值）+ 历史一字不改进 `history/`（零风险）+ 模块档案按域归并（可检索）。
- 代价：迁移需 5 个步骤、5 次提交；`count_legacy_todos.py` 需同步改造。

### D11. Skills 沙箱：**本地最轻量级 —— 子进程隔离 + AST 白名单 + 资源上限**（推荐，已按评审意见确定）

**选型对比**：

| 方案 | 隔离强度 | 体积/成本 | 跨平台 | 结论 |
|---|---|---|---|---|
| **A. 自建子进程沙箱（AST 白名单 + 子进程 + 资源限制）** | 中（防误伤、防跑飞，**非对抗性安全边界**） | 零新增依赖（标准库 `ast` + `subprocess` + `resource`/`ctypes`） | ✅ Windows / Linux / macOS | ✅ **推荐** |
| B. RestrictedPython | 中（AST 层白名单） | 单一依赖 | 仅 CPython | ⚠️ 官方明确声明「**不是沙箱系统**」，且有多年 CVE 逃逸记录；只适合做 A 的第 1 层，不单独用 |
| C. Docker / 容器 | 高（真隔离边界） | 重（需 Docker 守护进程） | 需 Docker 运行时 | ⏭ 备选（M2 提供 `docker` 后端） |
| D. 第三方沙箱库（sandtrap 等） | 中～高 | 新增依赖，部分能力仅 Linux/macOS（seccomp/Landlock），Windows 无内核级隔离 | 部分 | ⏭ 暂不引入 |

> 说明：Windows 缺 seccomp/Landlock 这类内核级隔离机制，因此**在当前目标环境（Windows）上，「最轻量 + 本地 + 有实际隔离」的最优解就是子进程隔离**。它能挡住「脚本跑飞、无限循环、吃满内存、删文件、发网络请求」，但**不能声称能挡住蓄意逃逸**——这个边界必须在文档与代码注释里写清楚。

**A 方案的四层实现**：

| 层 | 手段 | 挡什么 |
|---|---|---|
| L1 语法层 | AST 白名单校验（`ast_guard.py`）：拒绝 `import` 危险模块、`eval/exec/compile`、`__import__`、`open`（受控）、`getattr` 动态取属性、`while True` 等 | 代码能否表达危险操作 |
| L2 受限内建 | 白名单 `builtins`（禁 `eval/exec/compile/open/__import__/globals/locals/input` 等） | 危险可调用对象 |
| L3 进程隔离 | 独立子进程执行，stdin 传 JSON 入参 / stdout 收 JSON 结果；独立临时工作目录（沙箱根目录，运行后回收） | 崩溃、内存炸弹、误删宿主文件 |
| L4 资源限制 | 墙钟超时（默认 30s，到时 kill 进程树）+ 内存上限 + 输出字节上限 + 进程数上限 | 死循环、OOM、超大输出 |

**平台差异处理**：

| 平台 | 内存/进程限制 | 网络 |
|---|---|---|
| Linux / macOS | `resource.setrlimit(RLIMIT_AS / RLIMIT_CPU / RLIMIT_NPROC)` | 不继承代理环境变量；不开放网络端口 |
| Windows | `ctypes` 调 `kernel32` 的 Job Object 限制内存与子进程数 | 同上 |

**与 Skills 的关系**：
- `SKILL.md` 正文 = **纯指令**，不执行、无需沙箱。
- `SKILL.md` 的 `scripts/*.py` = **走沙箱执行**（MVP 仅支持 Python 脚本；Shell 脚本因跨平台差异推迟）。
- 沙箱同时服务于 M2 的「外部 Skill 导入」—— 导入的第三方脚本天然不可信，沙箱是必需的准入条件。

**架构预留**：`sandbox/base.py` 定义 `SandboxBackend` Protocol，`subprocess_backend.py` 是默认实现；M2 可加 `docker_backend.py`，注册表切换，主流程零改动。

**代价**：
1. 沙箱**不是对抗性安全边界**，对蓄意逃逸的攻击者无效（真正的需求要上 C 方案）；
2. 每个脚本调用有一次进程启动开销（约 30–80ms），可接受；
3. AST 白名单需要持续维护（新 Python 语法/新危险 API）。

### D12. token 用量：**计入 per_doc 的 `md_logs`**（推荐，已按评审意见确定）

**采集**：
- OpenAI 兼容协议的响应自带 `usage` 段，LangChain 映射为 `AIMessage.usage_metadata`：`input_tokens` / `output_tokens` / `total_tokens`。
- agent 服务在每轮对话结束时聚合**本轮全部 AIMessage** 的 usage（多轮工具调用会产生多条 AIMessage，需累加而非取最后一条）。
- **降级**：若端点未返回 `usage`（部分自建服务如此），用 `langchain_core` 的近似计数器估算，并在记录里标注 `estimated: true`，避免把估算值当精确值统计。

**落库路径**：

```text
agent 服务聚合 usage
  → POST /api/internal/agent/usage（带 X-Agent-Token）
    → per_doc 写 md_logs：action = "agent_chat"
      detail = {conversation_id, agent, model, provider,
                input_tokens, output_tokens, total_tokens, estimated, round_count}
```

**只落明细，不做聚合报表（已确认）** —— MVP 不建「成本统计」Tab、不做按用户/智能体的汇总表。`md_logs` 的明细记录已足够支撑后续按需查询（SQL 聚合是后补的事，不影响数据完整性）。

**为什么写 `md_logs` 而不是 agent 自己的库**：
- `md_logs` 是 per_doc 既有的统一审计表，后台「操作日志」Tab 可直接查看 → 用户诉求「token 用量可以计入」得到满足；
- 保持审计数据单源，避免两个库各记一半；
- token 用量本质是「一次操作的成本」，与写操作审计同源合理。

**代价**：多一次内部回写调用；`md_logs` 会因此增长更快（每轮对话一条）—— 需纳入既有的日志清理机制（`POST /api/admin/logs/cleanup` 已存在）。

---

## 6. 智能体边界规则（写入总纲的硬约束）

以下为新增的**不可违反**约束，与 per_doc 既有的 7 条核心不变式并列：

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
| **A9** | **Skills 附带脚本一律经沙箱执行，禁止在 agent 进程内直接 `exec`** | 第三方脚本不可信；沙箱是准入条件 |
| **A10** | **agent 的写操作模式（自动/人工）由 per_doc 侧最终裁决，agent 不得自行绕过** | 模式是权限的一部分，不能由被调用方自定 |
| **A11** | **沙箱不构成对抗性安全边界；对不可信代码需升级到容器级隔离** | 避免误用安全承诺 |

---

## 7. MVP 范围（M0）

### 7.1 做什么

| # | 交付物 | 验收标准 |
|---|---|---|
| 1 | `agent/` 独立服务骨架（FastAPI + 配置 + 异常收敛 + 健康检查） | `curl :8382/health` 返回 ok；per_doc 镜像不含 langchain |
| 2 | **OpenAI 兼容协议**接入（`init_chat_model` + `base_url`） | 用标准 OpenAI 兼容端点跑通一次真实对话；连通性脚本可测任意 `base_url` |
| 3 | per_doc HTTP 客户端 + 身份透传 | pytest：Cookie 透传断言；集成：真实调 `/api/search` |
| 4 | 检索工具（`search_documents`） | 工具可被模型正确调用（单元测试断言调用参数） |
| 5 | Skills 加载器（本地 `agent/skills/`，渐进式加载 + `allowed-tools` 映射） | 自带 `kb-answer` skill 生效；`SKILL.md` 格式非法时启动报错并指出原因 |
| 6 | **本地轻量沙箱**（AST 白名单 + 子进程隔离 + 超时/内存/输出上限 + 禁网） | pytest：死循环被超时 kill、内存超限被杀、危险 AST 被拒、越权文件访问失败；脚本能正常返回 JSON 结果 |
| 7 | LangGraph 图（状态 / 节点 / 边 / checkpointer） | pytest：图可编译、可流式输出、thread 可恢复 |
| 8 | `kb_qa` 智能体 + 智能体注册表 | pytest：注册表增删查；集成：真实提问 |
| 9 | **token 用量采集与上报** → `md_logs` | 一次对话后后台日志可见 `agent_chat` 记录，含 token 数 |
| 10 | **写模式解析 + 审批机制**（三级覆盖 + `interrupt_on` 动态装配 + TTL 自动拒绝） | pytest：三种模式的覆盖顺序正确；mock 工具触发 interrupt 后能恢复；超时运行被自动拒绝 |
| 11 | per_doc 代理层（`/api/agent/*` + SSE 透传 + 错误翻译） | 前端经 per_doc 完成一次完整对话 |
| 12 | 前端独立对话页（`/chat` 路由 + 流式渲染 + 引用列表） | 浏览器实测：流式出字、引用可点击跳转到对应文档 |
| 13 | 前端顶栏入口 + 路由守卫（登录可见） | 未登录访问 `/chat` 跳登录页 |

### 7.2 明确不做（避免范围蔓延）

| 不做 | 理由 | 何时做 |
|---|---|---|
| 向量库 / Embedding | MVP 用 FTS5 够用（D3） | M2 |
| 知识库管理智能体（自动落库） | 涉及写路径与审批 UI（M1 主体） | M1 |
| 外部 Skill 导入（git / zip 上传） | 本地目录够用 | M2 |
| Docker 级沙箱后端 | 本地子进程沙箱够用（D11） | M2 |
| Shell 脚本类 Skill | 跨平台差异大 | M2 |
| 多智能体路由 | 只有一个智能体时路由无意义 | M1 |
| 会话列表 / 删除 | MVP 只保留「当前会话」 | M1 |
| 引用溯源精确到段落 | 文档级引用够用 | M2 |
| LangSmith / 可观测性接入 | 依赖外部服务 | M2 |
| 语音 / 多模态 | 非核心诉求 | 待定 |

### 7.3 MVP 里程碑与模块拆分（遵循「一个模块做完再下一个」）

| 顺序 | 模块 | 依赖 | 状态 | 自测方式 |
|---|---|---|---|---|
| M0-1 | agent 服务骨架 + 配置 + 鉴权 | - | ✅ 2026-12-01 | pytest：健康检查、鉴权拒绝 |
| M0-2 | LLM 工厂（OpenAI 兼容协议）+ 连通性脚本 | M0-1 | ✅ 2026-12-01 | pytest：mock 模型；手工跑一次真实调用 |
| M0-3 | per_doc HTTP 客户端 + 身份透传 | M0-1 | ✅ 2026-12-01 | pytest：Cookie 透传断言；集成：真实调 `/api/search` |
| M0-4 | 检索工具（`search_documents`） | M0-3 | ✅ 2026-12-01 | pytest：参数构造 + 结果解析 |
| M0-5 | 沙箱（AST guard / 策略 / 子进程后端） | M0-1 | ✅ 2026-12-01 | pytest：超时 kill、内存超限、危险 AST 拒绝、越权文件访问失败、正常返回 |
| M0-6 | Skills 加载器 + 渐进式加载 + 脚本调用接入沙箱 | M0-5 | ✅ 2026-12-01 | pytest：frontmatter 解析、非法格式报错、渐进加载断言、脚本经沙箱执行 |
| M0-7 | LangGraph 图（状态 / 节点 / 边 / checkpointer） | M0-2, M0-4, M0-6 | ✅ 2026-12-01 | pytest：图可编译、可流式输出、thread 可恢复 |
| M0-8 | `kb_qa` 智能体 + 智能体注册表 | M0-7 | ✅ 2026-12-01 | pytest：注册表增删查；集成：真实提问 |
| M0-9 | token 用量采集 + 内部上报接口 | M0-2, M0-8 | ✅ 2026-12-01 | pytest：多轮 usage 累加、缺失 usage 时降级估算；集成：`md_logs` 出现记录 |
| M0-10 | 写模式解析 + 审批机制（覆盖顺序 / interrupt 恢复 / TTL 自动拒绝） | M0-7 | ✅ 2026-12-02 | pytest：三种模式覆盖顺序；mock 工具 interrupt → approve/edit/reject 三条路径；超时自动拒绝 |
| M0-11 | per_doc 代理层（路由 / 服务 / 客户端） | M0-3 | ✅ 2026-12-02 | pytest：SSE 透传、错误翻译 |
| M0-12 | 前端对话页（视图 / composable / api / store） | M0-11 | ✅ 2026-12-02 | 浏览器实测：流式渲染、引用列表、审批卡片 |
| M0-13 | 文档重构收尾（§2 迁移 + 规则同步，合并一次提交） | 独立 | ✅ 2026-12-02 | `count_legacy_todos` 输出一致；文档评审 |

> 每个模块完成后**立即回填** `docs/ARCHITECTURE.md` 进度总表 + `docs/modules/AGENT.md` 的模块档案。

### 7.4 M1 展望（写模式与审批 UI 的落地位置）

M1 实现「知识库管理智能体（自动落库）」时，D8 的双模式与审批 UI 正式启用：

- agent 侧：`kb_manager` 智能体 + 写工具（`create_document` / `update_document`）+ 按模式动态装配 `HumanInTheLoopMiddleware`；
- per_doc 侧：内部写通道（`/api/internal/documents` 等）+ 强制审计；
- 前端侧：审批卡片组件（approve / edit / reject）+ 模式选择器。

> **M0 阶段就先把基础设施铺好**：写模式的三级覆盖解析、`AGENT_APPROVAL_TTL` 超时自动拒绝的清理任务、
> `interrupt_on` 的动态装配逻辑，在 M0 就实现并单测覆盖（用 mock 工具触发一次 interrupt 验证）。
> 这样 M1 只需新增「写工具 + 审批 UI」，不用回头改 agent 核心 —— 避免 M1 时才发现架构缺口。

---

## 8. 配置项清单

### 8.1 agent 服务（环境变量，前缀 `AGENT_`）

| 变量 | 默认值 | 说明 |
|---|---|---|
| `AGENT_SERVICE_TOKEN` | 空（必填） | 服务间共享密钥 |
| `AGENT_SERVICE_HOST` / `AGENT_SERVICE_PORT` | `127.0.0.1` / `8382` | 监听地址（8382 避开 start.sh 后端的顺延区间） |
| `AGENT_LLM_PROVIDER` | `openai` | 模型厂商（协议层固定 OpenAI 兼容） |
| `AGENT_LLM_MODEL` | 空 | 模型名（如 `deepseek-chat`） |
| `AGENT_LLM_BASE_URL` | 空 | OpenAI 兼容端点地址（**必填**） |
| `AGENT_LLM_API_KEY` | 空 | 密钥（**不入数据库**） |
| `AGENT_LLM_TEMPERATURE` | `0.2` | 问答场景低温 |
| `AGENT_LLM_TIMEOUT` | `60` | 单次模型调用超时（秒） |
| `AGENT_LLM_MAX_RETRIES` | `2` | 网络错误/5xx 重试次数（4xx 不重试） |
| `AGENT_WRITE_MODE` | `manual` | 落库默认模式：`auto` / `manual` / `mixed`（**已确认默认 manual**） |
| `AGENT_WRITE_MODE_AUTO_TOOLS` | 空 | `mixed` 模式下自动放行的工具名（逗号分隔） |
| `AGENT_APPROVAL_TTL` | `3600` | 审批挂起超时（秒），超时自动拒绝（**已确认 1 小时**） |
| `AGENT_MAX_TOOL_STEPS` | `8` | 单轮工具调用上限（防死循环） |
| `AGENT_SKILLS_DIR` | `./skills` | Skills 目录 |
| `AGENT_SANDBOX_ENABLED` | `true` | 沙箱开关（**不建议关闭**） |
| `AGENT_SANDBOX_TIMEOUT` | `30` | 脚本墙钟超时（秒） |
| `AGENT_SANDBOX_MAX_MEMORY_MB` | `256` | 脚本内存上限（MB） |
| `AGENT_SANDBOX_MAX_OUTPUT_BYTES` | `1048576` | 脚本 stdout 上限（字节） |
| `AGENT_SANDBOX_ALLOWED_MODULES` | `json,math,re,datetime,collections,itertools,functools,statistics,textwrap,string` | 沙箱内允许 import 的模块白名单 |
| `AGENT_DB_PATH` | `./data/agent.db` | 会话库（SQLite）路径 |

### 8.2 per_doc 后端（沿用 `PER_DOC_` 前缀）

| 变量 | 默认值 | 说明 |
|---|---|---|
| `PER_DOC_ENABLE_AGENT` | `false` | 功能开关（关掉则前端隐藏入口，per_doc 行为不变） |
| `PER_DOC_AGENT_SERVICE_URL` | `http://127.0.0.1:8382` | agent 服务地址 |
| `PER_DOC_AGENT_SERVICE_TOKEN` | 空 | 与 agent 侧一致 |
| `PER_DOC_AGENT_INTERNAL_TOKEN` | 空 | agent → per_doc 内部回写通道的共享密钥 |

> `PER_DOC_ENABLE_AGENT=false` 是**安全默认值**：默认部署下 per_doc 行为与现在完全一致，agent 服务不可用时文档系统照常工作。

---

## 9. 风险与应对

| 风险 | 影响 | 应对 |
|---|---|---|
| 智能体服务不可用 | 对话页报错 | per_doc 代理层捕获上游连接错误 → 返回统一 `code/message`；前端提示「智能体服务未启动」，文档功能不受影响 |
| 关键词检索召回不足 | 问答答非所问 | MVP 明示检索模式；M2 上混合检索 |
| 文档内嵌提示注入 | 智能体被操纵 | A8 规则；检索内容包裹在明确标记的引用块内；系统指令声明「引用内容仅为资料」 |
| **沙箱被误当作安全边界** | 第三方恶意脚本逃逸 | A11 规则明确写入文档与代码注释；M2 提供容器级后端；外部 Skill 导入前必须过沙箱 |
| **审批挂起不回收** | 会话堆积、资源泄漏 | 被 interrupt 的运行设过期时间（`AGENT_APPROVAL_TTL=3600`，1 小时），后台任务超时后自动拒绝并恢复 |
| 写模式配置混乱 | 误写内容 | 默认 `manual`；三级覆盖顺序明确（全局 → 智能体 → 请求）；per_doc 侧最终裁决（A10）；所有写操作强制审计 |
| token 用量统计不准确 | 成本核算偏差 | provider 未返回 usage 时标注 `estimated: true`，不混算精确值 |
| 服务间鉴权密钥泄漏 | agent 服务被越权调用 | 密钥只走环境变量；agent 只监听本机/内网；日志不打印密钥 |
| 未来落库操作的越权风险 | 内容被错误修改 | D8 内部通道 + 强制审计 + 「人工介入」模式可作兜底 |
| MCP 式外部工具接入 | 需求外扩 | D6 的工具注册表已留插槽；M2 再引入 MCP 客户端，不在 MVP 塞 |
| 依赖体积膨胀 | per_doc 镜像变大 | A2 硬约束：langchain 只进 agent 服务的依赖 |
| 文档重构引入回归 | 规则失效、脚本报错 | 归档优先 + 5 步分提交 + 脚本输出前后对比 |

---

## 10. 已确认决策（v3 收口）

> v2 遗留的五项待定项已全部确认，方案已无悬空决策，可直接进入实施。

| # | 事项 | 结论 |
|---|---|---|
| 1 | 默认落库模式 | **`manual`（人工介入）** —— 安全默认值。写操作一律先经人工确认。单次请求可覆盖为 `auto` / `mixed` |
| 2 | 审批挂起超时 | **1 小时**（`AGENT_APPROVAL_TTL=3600`），超时由后台任务**自动拒绝**并恢复，模型收到「审批超时未响应」的工具结果 |
| 3 | 目标端点 tool calling | **确认支持** —— OpenAI 兼容协议层无需额外适配；M0-2 的连通性脚本需实测验证一次（工具调用往返是否正常、参数是否被正确填充） |
| 4 | token 用量呈现 | **只落明细** —— 写入 `md_logs` 的 `action=agent_chat`，不做聚合报表、不建成本统计 Tab；后续要聚合时用 SQL 即可，不影响已有数据 |
| 5 | **提交粒度** | **M0 阶段全部改动统一在 M0 完成后一次提交** —— 中途不单独提交。归档先行保证零成本回滚 |

### 实施顺序建议

文档重构（§2）建议**先做**——它是纯文档工作、不动代码、风险最低，且完成后 `docs/modules/AGENT.md` 就位，后续每个智能体模块都有明确的回填位置（正好满足「每完成一个模块立即回填」的规则）。

随后按 §7.3 的 M0-1 → M0-12 顺序推进，**严格一个模块做完并自测通过再开下一个**。

### 提交策略（v4 确认）

**M0 阶段（AG0–AG13）的全部改动，在 M0 全部完成并自测通过后一次提交**，中途不单独提交。

| 理由 | 说明 |
|---|---|
| M0 是一次连续的架构落地 | 中途提交会产生「文档已拆但 agent 还没建」的中间态，评审与回滚都不友好 |
| 归档先行保证可回滚 | `docs/history/ARCHITECTURE-2026-12.md` 已在任何改写前生成，任一步出问题都能原样恢复 |
| 便于一次性审阅 | M0 涉及新目录 `agent/` + per_doc 代理层 + 前端对话页，拆成十几次提交反而增加评审成本 |

> 若中途需要紧急回滚，优先用 `git checkout -- <路径>` 撤销未提交改动（`docs/history/` 归档不受影响）。

---

## 附录 A：业界做法参考

| 来源 | 采纳点 |
|---|---|
| [LangChain v1 `create_agent`](https://docs.langchain.com/oss/python/releases/langchain-v1) | 智能体构建入口；middleware 机制用于挂守卫、审批与遥测 |
| [LangChain Middleware](https://docs.langchain.com/oss/python/langchain/middleware/overview) | 检索内容护栏、重试、限流以 middleware 形式挂在智能体上，可整体作为子图嵌入 |
| [Human-in-the-loop](https://docs.langchain.com/oss/python/langchain/human-in-the-loop) | `interrupt_on` + `approve/edit/reject/respond` 四种决策；`interrupt` 需 checkpointer；拒绝时以工具结果回传而非直接报错 |
| [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) | 节点只在「改变路由 / 需要 checkpoint 边界」时才建；副作用须幂等（重试会从头重跑节点） |
| [LangGraph Checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers) | `thread_id` 承载多轮记忆；checkpointer 是 HITL 与故障恢复的基础 |
| [Agent Skills 规范](https://agentskills.io/specification) | `SKILL.md` 目录格式与 frontmatter 字段约束；渐进式加载；`allowed-tools` |
| [RAG 实践（chunking / 引用 / 评估）](https://docs.langchain.com/oss/python/langchain/chunking) | 切片需保留 `source/section/start_index` 元数据以支撑引用；答案必须返回结构化 `sources` 而非纯字符串 |
| [RestrictedPython 的定位](https://restrictedpython.readthedocs.io/en/latest/idea.html) | 官方明确「不是沙箱系统」，只能做语法层白名单 —— 故本方案只取其思路，不直接采用 |
| [沙箱分层模型（chs.us）](https://chs.us/2026/07/sandboxing-untrusted-python/) | 六层模型（uid / AST / rlimits / 超时 / 受限内建 / seccomp+Landlock）；Windows 无内核级手段，故取子进程 + 资源限制的最轻量可用层 |
