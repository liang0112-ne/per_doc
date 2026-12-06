# per_doc 智能体重构 · 执行计划与进度台账

> **本文件是智能体重构（AG2 系列）的唯一执行台账。**
> 任何时候重开对话、切换窗口、开启新任务，**先读本文件**，即可知道：
> 目标是什么、现在做到哪、下一步做什么、验收标准是什么。
>
> **设计依据**：`history/AGENT_REBUILD_PLAN-v2.md`（v2 方案，1768 行，含全部决策论证）
> **架构总纲**：`ARCHITECTURE.md`（系统现状 + 全部模块进度总表）
> **模块档案**：`modules/AGENT.md`（智能体模块的设计决策与完成记录）
> **项目规则**：`.cursor/rules/global.mdc` §13 §14 §14.1 §14.2 §14.3、`personal.mdc` §9 §12
>
> ---
>
> ## 0. 如何使用本文件（先读这段）
>
> | 场景 | 动作 |
> |---|---|
> | **重开对话窗口** | 读本文件 §0 → §1 → §4（当前阶段）→ §3（已做什么）即可接上 |
> | **开启新任务** | 读本文件 §1（目标）→ §2（阶段划分）→ §4（当前进度） |
> | **要写代码** | 先读 §5（当前阶段的任务清单 + 验收标准） |
> | **做完了** | 按 §7（回填清单）更新三处文档，再进入下一阶段 |
> | **想看设计理由** | 跳到 `history/AGENT_REBUILD_PLAN-v2.md` 对应章节 |
>
> **每次开工前必做的三件事**：
> 1. 读本文件 §4「当前进度」—— 确认最新状态
> 2. 读 `.cursor/rules/global.mdc` §3（架构原则）、§13（模块化流程）—— 确认硬约束
> 3. 确认 git 工作区干净，或明确知道哪些改动是上一阶段遗留
>
> **状态标记统一**：✅ 已完成　🚧 进行中　⬜ 未开始　❌ 已废弃

---

## 1. 目标（做什么）

### 1.1 一句话目标

> 把 per_doc 的智能体模块从「**MVP 装配器**」重写为「**可扩展的智能体平台**」，
> 支撑后台可视化配置、多智能体扩展、混合检索、可自定义 Skills 与切片策略。

### 1.2 五个具体需求（对应用户原始需求）

| # | 需求 | 交付形态 | 阶段 |
|---|---|---|---|
| **R1** | **模型配置可视化** —— 后台页面改 URL/Key，**不重启任何进程即生效** | `/manage/agent` 管理页 + `md_agent_settings` 表 | M1 |
| **R2** | **智能体可扩展** —— 支持 3–4 个智能体，新增只需加一个 YAML | YAML 声明式智能体注册表 | M3 |
| **R3** | **混合检索** —— 默认开启向量检索，可关 | FTS5 BM25 + 向量 + RRF | M2 |
| **R4** | **文档管理智能体** —— 联网搜索 → 加工 → **审批后**落库 | `doc_curation` 智能体 | M5 |
| **R5** | **记忆 / Skills / 工具调用等完整能力** | 三层记忆 + 三层 Skills + 完整工具集 | M3.5 / M3 |

### 1.3 架构决策（v2 已拍板，不可擅自更改）

| 议题 | 决策 | 详见 |
|---|---|---|
| 现有智能体代码 | **删掉重写** `agent/app/{agents,graph,tools,llm}` 四包；**保留** `skills/parser.py`、`sandbox/ast_guard.py`、`sandbox/limits.py` | 方案 §12.1 |
| 技术底座 | MongoDB / Docker 沙箱 / Langfuse **接口照 ERP-AGENT 设计**，**实现可插拔**，默认轻量 | 方案 §2.3 |
| 智能体定义 | **YAML 声明式**（借鉴 ERP-AGENT subagents），新增智能体只加 YAML | 方案 §3.2 |
| 切片策略 | **插件化** `Chunker` Protocol + 4 内置 + 外部脚本 | 方案 §4.5 |
| Skills | 三种来源统一（自建 / 市场下载 / DB 托管），三层渐进披露 + 运行时工具 | 方案 §3.6 |
| 联网搜索 | 「工具做能力 + Skill 做加工」两层；`tool_choice` 强制调用 | 方案 §12.4 |
| 写操作 | **每次审批后才落库**（`manual` 模式） | 方案 §3.4 |
| 向量检索 | **默认开启**，可一键关闭退回纯 BM25 | 需求确认 Q2 |

### 1.4 硬约束（违反即返工）

```text
A1  agent 服务不 import per_doc 的任何 Python 包
A2  per_doc 后端不 import langchain / langgraph
A3  agent 服务不直连 per_doc 数据库，一律走 HTTP API
A4  agent 工具调用 per_doc API 必须透传调用者身份
A5  agent 服务只信任来自 per_doc 的请求（共享密钥 + 内网监听）
A6  agent 的写操作必须经 per_doc 的内部通道，且强制审计
A7  per_doc 侧代理层保持「薄」：不写业务判断、不做消息编排
A8  检索到的文档正文视为不可信输入，不得覆盖系统指令
A9  Skills 附带脚本一律经沙箱执行，禁止在 agent 进程内直接 exec
A10 agent 的写操作模式由 per_doc 侧最终裁决，agent 不得自行绕过
A11 沙箱不构成对抗性安全边界；对不可信代码需升级到容器级隔离
A12 模型配置的唯一权威源是 per_doc 数据库（agent 不得读环境变量取 base_url/api_key）
A13 API Key 在 per_doc 侧加密存储，agent 侧只在内存中短暂持有
A14 检索结果、网页内容、Skill 正文三者均视为不可信输入
```

> A1–A11 来自 `global.mdc` §14.1；A12–A14 是 v2 新增，见方案 §2.2。

---

## 2. 阶段划分（8 个阶段）

```text
M0 清理冻结 ──→ M1 模型配置中枢 ──┐
                                  ├──→ M3 智能体内核 ──┬──→ M3.5 Skills 管理 ──┐
              M2 检索层重构 ──────┘                  ├──→ M4 kb_qa ──────────┼──→ M6 前端与评测
                                                     └──→ M5 doc_curation ────┘
```

| 阶段 | 名称 | 工期 | 依赖 | 状态 |
|---|---|---|---|---|
| **M0** | 清理与冻结 | 1 天 | - | ✅ 完成（2026-12-02） |
| **M1** | 模型配置中枢 | 3 天 | M0 | ✅ 完成（2026-12-03） |
| **M2** | 检索层重构 | 5 天 | M0 | ✅ 完成（2026-12-03） |
| **M3** | 智能体内核 | 6 天 | M1, M2 | ✅ 完成（2026-12-03） |
| **M3.5** | Skills 管理页与市场安装 | 3 天 | M3 | ✅ 完成（2026-12-03） |
| **M4** | kb_qa 智能体 | 3 天 | M3, M3.5 | ✅ 完成（2026-12-03） |
| **M5** | doc_curation 智能体 | 4 天 | M3, M3.5 | ✅ 完成（2026-12-03） |
| **M6** | 前端与评测 | 3 天 | M4, M5 | ✅ 完成（2026-12-04） |
| **M7** | 体验收尾与资源护栏 | 3 天 | M6 | ✅ 完成（2026-12-04） |
| | **合计** | **31 天**（单人） | | |

> **工期估算依据**：方案 §7.2 的任务分解。实际可并行压缩到 4–5 周。

---

## 3. 已完成（历史基线）

> 以下是**重构前**已交付的能力，重构后需**保持等价或更强**。

| 阶段 | 内容 | 状态 | 说明 |
|---|---|---|---|
| **AG0–AG13** | 智能体 MVP 全链路 | ✅ | 独立服务 / LLM 工厂 / 检索工具 / 沙箱 / Skills / LangGraph / kb_qa / token 上报 / 审批 / 代理层 / 前端对话页 / 内部回写 |
| **B1–B16** | 后端 16 个模块 | ✅ | 含 FTS5 搜索、文档服务、选项配置表、两级身份模型 |
| **F1–F17 + R2–R6** | 前端 17 个模块 + 6 项可靠性改造 | ✅ | 含 `/agent` 对话页、`AgentApprovalCard.vue` |

**重构必须保留的资产**（零依赖纯函数，不需重写）

```text
agent/app/skills/parser.py      → re, dataclasses, typing, yaml
agent/app/sandbox/ast_guard.py  → ast, dataclasses
agent/app/sandbox/limits.py     → contextlib, ctypes, logging, os, sys
```

**会被牵连需重写的文件**

```text
agent/app/sandbox/policy.py             → 依赖 app.core.config.settings，配置源改数据库
agent/app/sandbox/subprocess_backend.py → 改为实现新的 SandboxBackend Protocol
```

---

## 4. 当前进度 ✅ **M7 完成（v2 重构全部里程碑收官）**

### 4.1 当前状态

| 项 | 值 |
|---|---|
| **当前阶段** | **M7 — 体验收尾与资源护栏**（✅ 2026-12-04 完成） |
| **上一阶段** | M6 — 前端与评测（✅ 2026-12-04 完成） |
| **下一步** | 部署期处理（`web_search` 的 `external_api_key` 明文存库、RK15 信任分级） |
| **阻塞项** | 无 |
| **最后更新** | 2026-12-04 09:30 |

### 4.2 M0 任务清单（清理与冻结，1 天）

**目标**：删掉待废弃的代码，为重构清场，同时冻结设计决策。

| # | 任务 | 文件 / 位置 | 验收标准 | 状态 |
|---|---|---|---|---|
| M0-1 | 归档 v2 方案到 `docs/history/` | `AGENT_REBUILD_PLAN.md` → `docs/history/AGENT_REBUILD_PLAN-v2.md` | 原文一字不改地归档 | ✅ || M0-2 | 建立本台账 + 接入文档导航 | 本文件 + `docs/README.md` + `.cursor/rules/global.mdc` §14.2 §14.3 | 索引表新增一行；规则文件新增台账使用约定 | ✅ |
| M0-3 | 拆除废弃包与服务的耦合 | `agent/app/{agents,graph,tools,llm}/` + `main.py` / `api/chat.py` / `api/schemas.py` / `scripts/` | **服务仍能启动**（冒烟测试通过），删除无残留引用 | ✅ |
| M0-4 | 保留并迁移三处资产 | `agent/app/skills/parser.py`、`sandbox/ast_guard.py`、`sandbox/limits.py` | 文件不动，import 检查通过 | ✅ |
| M0-5 | 新增 v2 架构规则 | `.cursor/rules/global.mdc` §14.1 / §14.2 | 追加 A12–A14 与 B1–B10 两条规则组 | ✅ |
| M0-6 | 更新架构总纲 | `docs/ARCHITECTURE.md` §5.3 / §5.4 | AG 系列表新增 AG14–AG22；里程碑表新增 V-M0–V-M6 | ✅ |
| M0-7 | 建立新模块档案 | `docs/modules/AGENT.md` | 新增「v2 重构（AG14–AG22）」章节 | ✅ |
| M0-8 | 提交 | - | **按用户要求延后到全部完成后统一提交** | ⏸ 延后 |

> **M0 的关键原则**：**先归档再删**。`docs/history/` 里的原文快照是任一步出问题时的零成本回滚依据。

#### M0-3 执行结果（已完成）

**已删除的包**（连同其测试与脚本）：

```text
agent/app/agents/     ← base / kb_qa / prompt / registry / runner / skill_selector
agent/app/graph/      ← approvals / builder / checkpointer / middleware / nodes /
                         resume / resume_runner / runtime / state / streaming /
                         threads / write_mode / approval_sweeper
agent/app/tools/      ← base / bootstrap / perdoc_tools / registry / write_tools
agent/app/llm/        ← errors / factory / usage / usage_tracker / wrapper
```

**同步删除的测试与脚本**（16 个测试文件 + 2 个脚本）：

```text
tests/test_agents_registry.py      tests/test_agents_startup.py
tests/test_kb_qa_agent.py          tests/test_graph_builder.py
tests/test_graph_integration.py    tests/test_graph_runtime.py
tests/test_graph_state.py          tests/test_agent_api.py
tests/test_agent_core.py           tests/test_llm_factory.py
tests/test_llm_integration.py      tests/test_per_doc_tools.py
tests/test_tools_agent_integration.py
tests/test_write_tools.py          tests/test_approvals.py
tests/test_approval_integration.py tests/test_usage.py
tests/test_usage_integration.py
scripts/check_agents.py            scripts/check_llm.py
```

**为解耦而改写的文件**（占位实现，M3 重建）：

| 文件 | 改动 | M3 需重建的内容 |
|---|---|---|
| `app/main.py` | 移除 `bootstrap_tools` / `bootstrap_agents` / `setup_runtime` / `approval_sweeper` 的 import 与调用；只保留 `bootstrap_skills(strict=True)` | 工具装配、智能体装配、checkpointer 启停、审批清理任务 |
| `app/api/chat.py` | 改为占位：`/agent/agents` 返回 `[]`，`/agent/chat` 返回 501；**保留** SSE 响应头与鉴权依赖 | 对话 SSE、审批提交/查询 |
| `app/api/schemas.py` | 保留 `ChatRequest` / `AgentSummary`；移除依赖 `app.graph` 的 `write_mode` / `decision` 校验器 | 审批相关契约（随 M5） |
| `app/integrations/usage_reporter.py` | 仅改一处**文档字符串**引用（`app.llm.usage` → `md_logs` 约定），代码无依赖 | — |

**其他同步改动**：

| 文件 | 改动 | 原因 |
|---|---|---|
| `agent/README.md` | 重写：新增「当前状态」说明、标注空载能力、目录结构标注 ★ 待重建项、模块进度改为 AG14+ | 原文大量引用已删的包 |
| `agent/requirements.txt` | 移除 `langchain` / `langgraph` / `langchain-openai` / `langgraph-checkpoint-sqlite`，改为注释待 M3 加回 | M0 期间不依赖这些包 |
| `agent/pyproject.toml` | `agent` extra 保留但标注「M3 启用」；新增 `retrieval` extra（fastembed） | 同上 + M2 预备 |
| `agent/.env.example` | 模型配置段加注「M1 起以数据库为唯一权威源」 | 规则 A12 |

**保留区（未改动一个字）**：

```text
agent/app/skills/{base,loader,registry,bootstrap,script_runner}.py   ← 自洽，不依赖被删包
agent/app/sandbox/{base,ast_guard,limits,policy,subprocess_backend}.py
agent/app/core/{config,exceptions,auth,logging}.py
agent/app/integrations/{per_doc_client,usage_reporter}.py
agent/app/api/{router}.py
agent/skills/kb-answer/SKILL.md
```

#### M0-3 验收证据（实测）

```text
✅ 残留引用检查：0 处（app/、tests/、scripts/ 全扫）
✅ 冒烟：from app.main import app → OK
✅ ruff check app tests scripts → All checks passed!
✅ mypy app → Success: no issues found in 27 source files
✅ pytest tests/ → 157 passed（删除前基线 432 passed）
✅ 后端 pytest tests/ → 全绿（未受影响）
✅ 端点冒烟：
     GET  /health              → 200 {"status":"ok"}
     GET  /agent/auth-probe    → 401（无密钥，fail-closed ✅）
     GET  /agent/auth-probe    → 200（有密钥）
     GET  /agent/agents        → 200 []
     POST /agent/chat          → 501（占位，待 M3）
```

> **测试数从 432 降到 157 是预期的** —— 删掉的 16 个测试文件对应 275 个用例。
> 关键在于**剩余的 157 个全部通过**，说明没有误删保留区的代码。

#### M0-4 验收证据（三处资产完好）

```text
app/skills/parser.py      → re, dataclasses, typing, yaml       （零内部依赖）
app/sandbox/ast_guard.py  → ast, dataclasses                     （零内部依赖）
app/sandbox/limits.py     → contextlib, ctypes, logging, os, sys （零内部依赖）
```

git 状态确认这三个文件**内容未变**（无 modified 标记，仅因未跟踪而显示 `??`）。

### 4.2b M1 任务清单（模型配置中枢，3 天）

**目标**：后台改模型 URL/Key，**不重启任何进程即生效**（需求 R1）；
API Key 加密存储、脱敏展示（规则 A13）；模型配置的唯一权威源是数据库（规则 A12）。

| # | 任务 | 文件 / 位置 | 验收标准 | 状态 |
|---|---|---|---|---|
| M1-1 | 配置表 + 迁移 | `backend/app/models/agent_setting.py` + `migrations/versions/0004_create_agent_settings_table.py` | 空库 `upgrade head` 建表成功；`downgrade` 可回滚 | ✅ |
| M1-2 | 密钥派生与加解密 | `backend/app/core/secret.py` | HKDF 派生子密钥；Fernet 加解密；脱敏保留末 4 位 | ✅ |
| M1-3 | 配置服务层 | `backend/app/services/agent_settings_service.py` | 档案 CRUD；分组默认值 + 范围校验；版本号随内容变化 | ✅ |
| M1-4 | 后台管理接口 | `backend/app/api/admin_agent.py` | 7 个接口；管理员 + CSRF 保护；Key 不回显 | ✅ |
| M1-5 | 内部下发接口 | `backend/app/api/internal_agent.py` `POST /internal/agent/config` | 共享密钥鉴权；含明文 Key；版本号 | ✅ |
| M1-6 | agent 档案层 | `agent/app/llm/profiles.py` + `factory.py` | 档案驱动；默认档案 + 降级链；**不读环境变量** | ✅ |
| M1-7 | agent 配置拉取器 | `agent/app/config/provider.py` + `services/model_service.py` | TTL 缓存（30 秒）；版本号变化即重建模型实例 | ✅ |
| M1-8 | 前端管理页 | `frontend/src/views/AgentSettingsView.vue` + `components/AgentModelProfileForm.vue` + `composables/useAgentSettings.ts` | `/manage/agent`；档案增删改查 + 连通性测试 | ✅ |
| M1-9 | 测试 | `backend/tests/test_agent_settings.py` + `agent/tests/test_model_config.py` + `frontend/scripts/check-agent-settings.ts` | 50 + 33 + 35 条全绿 | ✅ |
| M1-10 | 文档回填 | 本台账 + `docs/ARCHITECTURE.md` §5.3 §5.4 + `docs/modules/AGENT.md` | 状态与代码一致 | ✅ |

#### M1 关键设计

**1. 配置表结构：`md_agent_settings`（KV + JSON）**

```text
setting_id    INTEGER  PK
setting_key   VARCHAR(100)  UNIQUE   ← 分组名（model_profiles / retrieval / agent / memory / sandbox / web_search）
setting_value TEXT                ← JSON
is_public     INTEGER            ← 恒为 0
```

选 KV + JSON 而非「一行一档案」：档案字段多且含加密串，拆表会带来大量 JOIN 与校验代码；
而检索 / 记忆等后续分组也都是「一组键值」，统一成 KV + JSON 更一致。
**代价**：字段级校验只能在 service 层做（`GROUP_SPECS` 集中声明），数据库约束不到。

**2. 密钥派生：HKDF + Fernet**

```text
PER_DOC_SECRET_KEY ──HKDF-SHA256(info="per_doc/agent/model-api-key")──→ Fernet 子密钥
```

派生而非直接用：主密钥同时用于会话签名，直接用等于「一个密钥泄露丢掉会话 + 模型配置」。
Fernet 而非裸 AES-GCM：自带完整性校验（密文被篡改会解密失败而非返回垃圾），API 简单到不会用错。

**3. 配置下发：agent 主动拉取（TTL 30 秒）**

```text
per_doc 数据库 ──POST /api/internal/agent/config（共享密钥）──→ agent 内存缓存
```

拉取而非推送的三个理由：Key 只在一条链路上传输、per_doc 不必广播明文；
agent 重启后自动拿到最新配置、不依赖 per_doc 感知 agent 生死；
「改完生效」的延迟上界 = TTL。

**4. 规则 A12 的落地与回归防线**

删除 agent 侧 6 个模型环境变量入口（`AGENT_LLM_{MODEL,BASE_URL,API_KEY,PROVIDER,TEMPERATURE,TIMEOUT}`），
只保留 `AGENT_LLM_MAX_RETRIES`（与模型选择无关的运行参数）与新增的 `AGENT_CONFIG_TTL`。
回归防线：`agent/tests/test_model_config.py::TestRuleA12` 同时断言**配置字段**与**源码文本**里
不出现 `AGENT_LLM_API_KEY` —— 防止后来者「顺手加回来」。

#### M1 验收证据（实测）

```text
✅ 后端 pytest tests/ → 全绿（新增 50 条 M1 用例）
✅ agent pytest tests/ → 全绿（新增 33 条 M1 用例，190 passed）
✅ 前端 npm run check:agent-settings → 35 条全绿
✅ 后端 ruff check app / mypy app → All checks passed! / no issues
✅ agent ruff check app tests scripts / mypy app → All checks passed! / no issues
✅ 前端 vue-tsc --noEmit / eslint / vite build → 全绿
✅ 迁移：开发库 upgrade 0003 → 0004 成功；空库 upgrade head + downgrade base 往返通过
✅ 端到端（真实 HTTP）：
     PUT  /api/admin/agent/profiles            → 200，api_key_masked=****9999
     GET  /api/admin/agent/profiles            → 200，响应中**无明文 Key**
     POST /api/internal/agent/config           → 200，version 非空，**含明文 Key**
     POST /api/internal/agent/config（错误密钥） → 401
     PUT  /api/admin/agent/settings            → 200，分组配置立即生效
     DELETE /api/admin/agent/profiles/{id}     → 200
✅ agent 侧拉取：ConfigProvider.fetch() → 拿到全部 5 个分组 + 档案集合
```

#### M1 遗留（转入后续阶段）

| 项 | 转入 |
|---|---|
| `factory.ModelClient` 是最小 HTTP 实现，M3 换 LangChain（但 `profiles.py` 保留） | M3 |
| `sandbox/policy.py` 的配置源仍读环境变量，需改读 `sandbox` 分组 | M3 |
| `retrieval` 分组已在库中声明但**尚无消费方**（向量 / 切片在 M2 实现） | M2 → ✅ 已实现 |
| `web_search` 分组已声明但 M5 才消费 | M5 → ✅ 已实现（`app/tools/web_tools.py`） |

### 4.2c M2 任务清单（检索层重构，5 天）

**目标**：把「整篇文档级检索」升级为「切片级混合检索」——
BM25 关键词路 + 向量语义路，RRF 融合；切片策略插件化；
索引可自愈（规则 B7）。

| # | 任务 | 文件 / 位置 | 验收标准 | 状态 |
|---|---|---|---|---|
| M2-1 | 新增切片与向量表 | `md_agent_chunks` / `md_agent_embeddings` + `app/migrations/versions/0005_*` | 迁移可 up/down；两表登记进 `test_models.py` 的 `EXPECTED_TABLES` | ✅ |
| M2-2 | 切片级 FTS5 原语 | `backend/app/db/chunk_fts.py` | 建表 / 写入 / 删除 / MATCH / 计数；表名走白名单校验防注入 | ✅ |
| M2-3 | 索引写入服务 | `backend/app/services/agent_index_service.py` | 替换写入（不增量）；向量维度与序号校验；分词口径复用 `app.utils.tokenizer` | ✅ |
| M2-4 | 内部通道接口 | `backend/app/api/internal_retrieval.py` | 写 / 删 / 拉向量 / 拉状态 / 切片检索 / 读正文 / 查过期；共享密钥鉴权 fail-closed | ✅ |
| M2-5 | Chunker 插件体系 | `agent/app/retrieval/{chunker,chunkers,registry,script_chunker}.py` | 四个内置策略 + 外部脚本；未注册策略降级不抛错 | ✅ |
| M2-6 | 嵌入提供方 | `agent/app/retrieval/embedding.py` | 本地 fastembed（可选依赖）+ OpenAI 兼容 API；向量失败不阻塞切片落库 | ✅ |
| M2-7 | 混合检索与融合 | `agent/app/retrieval/searcher.py` | RRF 只用排名不用分值；余弦相似度；内存 numpy 向量索引 | ✅ |
| M2-8 | 检索编排层 | `agent/app/retrieval/service.py` | 切片 → 向量 → 落库 → 检索；四路降级；配置来自 `retrieval` 分组 | ✅ |
| M2-9 | 索引自愈 | `agent/app/retrieval/sync.py` + 后端 `agent_index_notify.py` | 三种触发：主动通知 / 兜底轮询 / 启动校验 | ✅ |
| M2-10 | 文档保存钩子 | `backend/app/services/document_service.py` | 在**事务提交后**异步通知；通知失败不影响保存 | ✅ |
| M2-11 | 测试 | 两侧新增测试文件 | agent +300 / backend +52；ruff + mypy 全绿 | ✅ |
| M2-12 | 提交 | - | **按用户要求延后到全部完成后统一提交** | ⏸ 延后 |

#### M2 关键设计决策

| 决策 | 选择 | 理由 |
|---|---|---|
| 融合算法 | RRF（只用排名） | BM25 分数是负数、余弦是 0~1，分值尺度不同；RRF 免疫尺度差异 |
| 向量检索 | 内存 numpy 矩阵 | 万级切片毫秒级；引入 Chroma/Milvus 是为不存在的问题增加运维负担 |
| 嵌入默认 | 本地 fastembed | 免申请 Key、数据不出内网；fastembed 缺失时退回纯关键词路 |
| 过期判定位置 | per_doc 侧算 | 比对需要的两个值都在 per_doc 库里；放 agent 侧算要 N 次 HTTP 往返 |
| 通知时机 | 事务提交后 | 事务未提交时 agent 读到旧正文，索引会变成「旧内容的新索引」 |
| 通知线程 | 守护线程（非线程池） | `ThreadPoolExecutor` 工作线程非守护，解释器退出时会等它，卡在超时就退不出 |
| 切片策略 | 插件化 | 切分算法没有唯一最优解；新增策略只加一个类 |

#### M2 执行结果

```text
新增表      md_agent_chunks / md_agent_embeddings / md_agent_chunks_fts
新增接口    POST   /api/internal/agent/index/document
            POST   /api/internal/agent/index/delete
            GET    /api/internal/agent/index/embeddings
            GET    /api/internal/agent/index/states
            GET    /api/internal/agent/index/stale
            GET    /api/internal/agent/index/chunks
            GET    /api/internal/agent/index/document/{id}
            POST   /agent/index/changed          （agent 侧，接收通知）
            GET    /agent/index/stats            （agent 侧）

新增模块    agent/app/retrieval/  （chunker / chunkers / registry /
                                    script_chunker / embedding / searcher /
                                    service / sync）
            backend/app/db/chunk_fts.py
            backend/app/services/{agent_index_service,agent_index_notify}.py

测试        agent  282 → 300（新增 4 个测试文件）
            backend 1287 → 1339（新增切片检索 / 过期判定 / 文档读取接口测试）
质量        ruff ✅   mypy ✅（backend 107 文件 / agent 44 文件）
```

**M2 遗留（转入后续阶段）**

| 项 | 转入 |
|---|---|
| `RetrievalService` 尚未被任何智能体调用（问答链路在 M3 重建） | M3 → ✅ 已实现 |
| 向量索引常驻内存但**没有上限**，万级文档需评估内存占用 | M4 |
| 前端无检索调试页（无法可视化召回质量） | M6 |

### 4.2d M3 任务清单（智能体内核，6 天）

**目标**：把「MVP 装配器」重写为「**可扩展的智能体平台**」——
YAML 声明式智能体注册表、LangGraph Harness、中间件栈（M3 七层，M4 起八层）、三层记忆、
可插拔底座（Store / Sandbox / Observability）、审批闭环、路由层。

| # | 任务 | 文件 / 位置 | 验收标准 | 状态 |
|---|---|---|---|---|
| M3-1 | YAML 智能体定义 + 加载器 + 注册表 | `agent/app/agents/{base,loader,registry,bootstrap}.py` | 加一个 YAML 即新增一个智能体，不改 Python；格式非法时**拒绝启动**（严格模式） | ✅ |
| M3-2 | 可插拔底座三件套 | `agent/app/backends/{registry,store_registry,sandbox_registry,trace_registry}.py` + `agent/app/observability/` | 业务代码不出现 `if backend == "mongo"` 分支；默认 SQLite store / 本地 JSONL trace | ✅ |
| M3-3 | 三层记忆 | `agent/app/memory/{namespaces,types,config,extractor,scoring,keeper}.py` | 命名空间按账号隔离；语义记忆**双时态**冲突消解；否定语境不产生偏好；冷层 BM25+时间衰减且**零命中排除** | ✅ |
| M3-4 | 图与状态 | `agent/app/graph/{state,builder,checkpointer,streaming}.py` | 阶段是**状态字段**（非文本猜测）；线程 id 含账号；SQLite checkpointer 跨重启存活 | ✅ |
| M3-5 | 七层中间件栈 + Harness DSL | `agent/app/middlewares/` + `agent/app/graph/harness_config.yaml` | 上下文注入 / 温层记忆 / 渐进 Skills / 调用护栏 / 评审返工 / 工具摘要 / 沙箱熔断；**规则评审为主、模型复核可选**（M4 起加第 8 层「引用溯源」） | ✅ |
| M3-6 | Skills 三层渐进披露 + 运行时工具 | `agent/app/skills/{catalog,selector}.py` | L1 只含元数据；L2 按需加载；L3 资源有**路径越权防护**；三个运行时工具带「低信任数据」声明 | ✅ |
| M3-7 | 路由层 | `agent/app/routing/router.py` | 规则层优先（零成本）；LLM 分类器置信度 < 0.6 **回退到只读智能体**；写权限不由路由决定 | ✅ |
| M3-8 | 审批闭环 | `agent/app/approvals/{store,repository,sweeper}.py` + `agent/app/middlewares/write_approval.py` | `approval_id` 幂等；**深 diff** 展示 before/after；TTL 自动拒绝；`manual`/`auto`/`mixed` 三模式 | ✅ |
| M3-9 | 对话 API 接线 | `agent/app/api/{chat,schemas,router}.py` | SSE 事件（token / citations / tool_call / done / error）；`/agent/agents`、`/agent/approvals`；**与 per_doc 侧契约一致** | ✅ |
| M3-10 | **可见性收口（安全关键）** | `agent/app/retrieval/visibility.py` + `agent/app/tools/per_doc_tools.py` + `backend/app/clients/agent_client.py` | 切片检索走内部通道（不逐用户过滤），**agent 侧必须先算可见库白名单**；拿不到可见集合 → 返回空集而非「不限制」；**Cookie 必须从 per_doc 透传到 agent** | ✅ |
| M3-11 | 测试 + 质量门 | `agent/tests/test_m3_*.py` | pytest 全绿 + ruff ✅ + mypy ✅ | ✅ |

**M3 交付物清单**

```text
新增  agent/app/agents/{base,loader,registry,bootstrap}.py       4 个文件
      agent/app/backends/{__init__,registry,store_registry,
                          sandbox_registry,trace_registry}.py    5 个文件
      agent/app/observability/{__init__,base,local_trace}.py      3 个文件
      agent/app/memory/{__init__,namespaces,types,config,
                        extractor,scoring,keeper}.py               7 个文件
      agent/app/tools/{__init__,base,registry,per_doc_tools,
                       write_tools,bootstrap}.py                   6 个文件
      agent/app/graph/{__init__,state,builder,checkpointer,
                       harness_config,streaming}.py                6 个文件
      agent/app/middlewares/{__init__,context_injection,warm_memory,
                             progressive_skills,call_limits,
                             review_gate,tool_summarization,
                             sandbox_health,write_approval}.py     9 个文件
      agent/app/routing/{__init__,router}.py                      2 个文件
      agent/app/approvals/{__init__,store,repository,sweeper}.py  4 个文件
      agent/app/retrieval/visibility.py                           1 个文件
      agent/app/services/{__init__,model_service,runtime_service}.py
      agent/agents/kb_qa.yaml                                     1 个文件
      agent/app/graph/harness_config.yaml                         1 个文件
      agent/tests/test_m3_{assembly,memory,skills_catalog,
                           approvals,routing,api,visibility}.py   7 个文件

改写  agent/app/main.py                       装配顺序 + 全局异常处理器
      agent/app/api/chat.py                    真实 SSE 实现
      agent/app/api/schemas.py                 契约对齐 per_doc 侧
      agent/app/api/router.py                 挂载 chat + index 路由
      agent/pyproject.toml                    target-version 改 py310（对齐真实解释器）
      agent/skills/kb-answer/SKILL.md         工具名对齐 search_chunks
```

**M3 验收证据**

```text
质量  ruff check app tests → All checks passed!（双侧）
      mypy app → Success: no issues found in 96 source files（agent）
              → Success: no issues found in 107 source files（backend）
      pytest tests/ → 450 passed（agent，282 → 450，新增 168 条 M3 用例，耗时约 41s）
      pytest tests/ → 1348 passed（backend，1339 → 1348，新增 9 条 Cookie 透传用例）
端点  GET  /health              → 200 {"status":"ok"}
      GET  /agent/agents        → 200（含 kb_qa）
      GET  /agent/auth-probe    → 401（无密钥，fail-closed ✅）
      POST /agent/chat          → 200 SSE 流
      GET  /agent/approvals     → 200
      POST /agent/approvals     → 200（幂等：第二次 changed=false）
```

**M3 期间发现并修复的三个安全问题**

| 编号 | 问题 | 后果 | 修复 |
|---|---|---|---|
| RK9 | 内部检索通道只按服务密钥鉴权，不逐用户过滤 | 用户能检索到不可见文档 | agent 侧先算可见库白名单；拿不到 → 空集 |
| RK10 | Cookie 绑在 `PerDocClient` 实例上（实例是共享的） | 下一请求可能带上一个用户的身份 | Cookie 按调用传入；工具按请求装配 |
| RK11 | per_doc 代理层不透传调用者 Cookie | agent 侧白名单恒空 → **检索永远无结果** | `stream_chat` 透传 `Cookie` 头（过滤非法字符） |

**M3 遗留（转入后续阶段）**

| 项 | 转入 |
|---|---|
| `doc_curation` 智能体尚未创建（写工具已就绪，只差 YAML 与联网工具） | M5 → ✅ 已完成 |
| 审批执行链路已通，但**前端审批卡片**未实现 | M5 / M6 → M6（M5 已完成后端闭环，diff 视图留给 M6） |
| 路由的 LLM 分类器只在「规则未唯一命中」时触发，覆盖率待实测 | M5 |
| **引用溯源（`citations` 事件）尚未由模型产出，只在协议层预留** | ✅ M4 已完成 |
| **向量索引常驻内存但没有上限**，万级文档需评估内存占用 | M4 → M6（M4 未处理，仍待评估） |
| **无离线评测集** —— 检索质量目前只能靠人工抽样判断 | M4 部分完成（**引用协议级**评测集已交付）/ M6（**检索质量级**待补，见 §4.2g） |

### 4.2e M3.5 任务清单（Skills 管理页与市场安装，3 天）

**目标**：让「自定义 Skills」从概念变成可用功能 —— 用户能在后台写自己的 Skill、
从市场安装别人的 Skill，**装完立即生效，不需要重启任何进程**。

**核心设计决策**（方案 §3.6.5 / §3.6.9）：

| 议题 | 决策 | 理由 |
|---|---|---|
| 系统 Skill 存哪 | **磁盘**（`agent/skills/`） | 随代码走版本管理，可 review、可回滚 |
| 用户 Skill 存哪 | **per_doc 库**（`md_agent_skills`） | 需在线编辑 + 按账号隔离 + 随文档库备份 |
| 两者如何共存 | **叠加**（`SkillCatalog(overlays=...)`） | 磁盘注册表是进程级的；用户 Skill 是按账号的 |
| 同名冲突 | **磁盘优先** | 用户不能用同名 Skill 覆盖系统安全规则 |
| 落盘在哪 | **agent 侧** | 只有 agent 进程有 `skills/` 目录的写权限 |

| # | 任务 | 文件 / 位置 | 验收标准 | 状态 |
|---|---|---|---|---|
| M3.5-1 | `md_agent_skills` 表 + 迁移 | `backend/app/models/agent_skill.py` + `migrations/versions/0006_*.py` | 一张表装两类（`account IS NULL` = 公共，`IS NOT NULL` = 用户私有）；**部分唯一索引**拦住同名公共记录（SQLite 的 NULL 陷阱） | ✅ |
| M3.5-2 | **安装流水线（安全关键）** | `agent/app/skills/installer.py` | 八项校验：协议白名单 / 下载体积 / **路径穿越** / 结构校验 / **AST 扫描** / zip bomb / 文件数 / 单文件大小；**先在内存校验，全部通过才落盘** —— 失败时磁盘不留残留 | ✅ |
| M3.5-3 | 用户 Skill 热加载 | `agent/app/skills/{user_store.py,catalog.py}` + `runtime_service.py` | 按账号从内部通道拉取（TTL 30s + 主动失效）；**磁盘优先**；可见性按「公共池 + YAML 声明」收窄 | ✅ |
| M3.5-4 | 后端 CRUD + 安装接口 | `backend/app/{api/admin_agent_skills.py,services/agent_skill_service.py,schemas/agent_skill.py}` | 7 个接口；写操作要 CSRF；管理员白名单；**安装转发给 agent**（per_doc 不直连文件系统） | ✅ |
| M3.5-5 | 内部通道下发 | `backend/app/api/internal_agent.py` + `agent/app/api/skills.py` | `POST /api/internal/agent/skills` 按账号下发；`POST /agent/skills/notify` 让缓存立即失效 | ✅ |
| M3.5-6 | 前端管理页 | `frontend/src/{views/AgentSkillsView.vue,components/AgentSkillForm.vue,composables/useAgentSkills.ts,api/agentSkills.ts}` | 列表 / 编辑器 / URL 安装 / 只校验预览；安装面板显式说明「8 项安全校验」 | ✅ |
| M3.5-7 | 测试 + 质量门 | `backend/tests/test_agent_skills.py` + `agent/tests/test_m35_{installer,user_skills}.py` + `frontend/scripts/check-agent-skills.ts` | pytest 双侧全绿 + ruff ✅ + mypy ✅ + vue-tsc ✅ + eslint ✅ | ✅ |

**M3.5 交付物清单**

```text
新增  backend/app/models/agent_skill.py                          1 个文件
      backend/app/schemas/agent_skill.py                         1 个文件
      backend/app/services/agent_skill_service.py                 1 个文件
      backend/app/api/admin_agent_skills.py                       1 个文件
      backend/app/migrations/versions/0006_create_agent_skills_table.py
      backend/tests/test_agent_skills.py                          1 个文件
      agent/app/skills/installer.py                               1 个文件
      agent/app/skills/user_store.py                              1 个文件
      agent/app/api/skills.py                                     1 个文件
      agent/tests/test_m35_installer.py                           1 个文件
      agent/tests/test_m35_user_skills.py                         1 个文件
      frontend/src/api/agentSkills.ts                             1 个文件
      frontend/src/composables/useAgentSkills.ts                 1 个文件
      frontend/src/components/AgentSkillForm.vue                  1 个文件
      frontend/src/views/AgentSkillsView.vue                      1 个文件
      frontend/scripts/check-agent-skills.ts                      1 个文件

改写  agent/app/skills/loader.py              两级扫描（scope 目录）+ scope 字段
      agent/app/skills/catalog.py              支持 overlays（用户 Skill 叠加）
      agent/app/skills/base.py                SkillManifest.scope
      agent/app/skills/__init__.py             导出 installer / user_store
      agent/app/services/runtime_service.py    按请求装配目录 + 可见性收窄
      agent/app/services/__init__.py           挂 PerDocUserSkillProvider
      agent/app/api/router.py                 挂载 skills 路由
      backend/app/models/__init__.py          注册 AgentSkill
      backend/app/api/router.py               挂载 admin_agent_skills
      backend/app/api/internal_agent.py       加 /skills 内部通道
      backend/app/clients/agent_client.py     加 list/install/validate/notify/delete
      backend/tests/test_models.py            表清单加 md_agent_skills
      backend/tests/test_migrations.py        加升级 / 回滚用例
      frontend/src/router/index.ts            加 /manage/agent/skills 路由
      frontend/src/api/index.ts               导出 agentSkills
      frontend/src/views/AgentSettingsView.vue 加「Skills 管理」入口
      frontend/package.json                   加 check:agent-skills
```

**M3.5 验收证据**

```text
质量  ruff check app tests → All checks passed!（双侧）
      mypy app → Success: no issues found in 99 source files（agent）
              → Success: no issues found in 112 source files（backend）
      pytest tests/ → 497 passed（agent，450 → 497，新增 47 条 M3.5 用例）
      pytest tests/ → 1344 passed（backend，1314 → 1344，新增 28 条 M3.5 + 2 条 RK17 回归）
      **连续多轮全绿**（修复了 RK15 与 RK17 的间歇性失败）
      vue-tsc --noEmit → 无错误；eslint . → 无告警；vite build → 成功
端点  GET  /api/admin/agent/skills         → 200（列表）
      POST /api/admin/agent/skills          → 200（新建用户 Skill）
      GET  /api/admin/agent/skills/{name}   → 200（含正文）
      PUT  /api/admin/agent/skills/{name}   → 200（修改）
      DELETE /api/admin/agent/skills/{name} → 200（删除）
      POST /api/admin/agent/skills/install  → 200（转发 agent 安装）
      POST /api/admin/agent/skills/validate → 200（只校验）
      POST /api/internal/agent/skills       → 200（按账号下发）
      POST /agent/skills/notify             → 200（缓存失效）
```

**M3.5 期间发现并修复的问题**

| 编号 | 问题 | 后果 | 修复 |
|---|---|---|---|
| RK12 | SQLite 的 `UNIQUE(account, scope, name)` **拦不住** `account IS NULL` 的同名记录 | 能装两个同名公共 Skill，后台列表重复 | 额外建两条**部分唯一索引**（`sqlite_where`），分别约束公共与用户记录 |
| RK13 | 安装流水线的「归档根目录」判定只按「最深的 SKILL.md」 | GitHub 仓库归档（`repo-main/SKILL.md`）会把仓库名当成 Skill 名 | 以 **frontmatter 的 name** 为准；落盘目录用 name，落盘后目录名必然一致 |
| RK14 | 用户 Skill 若塞进**进程级**注册表 | A 用户的 Skill 出现在 B 用户的会话里 —— **权限事故** | 用户 Skill 走 `SkillCatalog(overlays=...)` 的**按请求叠加**，不进全局注册表 |
| RK15 | 后台索引通知的**守护线程**在测试会话结束后才结束 → pytest 日志流已关闭 → `ValueError: I/O operation on closed file` | 整个后端套件**间歇性变红**，且每次失败的用例都不同 | 通知线程里的日志用 `contextlib.suppress` 兜住；测试夹具把通知**打桩**（通知不产出可观测状态，打桩零影响） |
| RK17 | `get_settings` 用 `lru_cache` 装饰，但「构造 → 写入缓存」**不是原子操作** → 守护线程可能把**基于旧环境变量**的实例写回缓存 | 配置缓存被污染 → 后续用例读到错误的配置值（如 `enable_export` 变 False）→ **随机用例**断言失败 | 改为**手写缓存 + `RLock`**：把「构造 + 写入」与「清空」放进同一把锁；保留 `get_settings.cache_clear()` 兼容既有调用点 |

**M3.5 遗留（转入后续阶段）**

| 项 | 转入 |
|---|---|
| 用户 Skill **不能携带脚本**（正文存库，无 `scripts/` 目录） | M6（或改为「脚本随 Skill 落盘 + 按账号隔离目录」） |
| 市场 Skill 的**版本升级**未做（只能重装覆盖） | M6 |
| 市场 Skill 的**来源信任分级**未做（所有市场 Skill 与自带 Skill 同等对待） | M6 |
| 安装时**没有预览正文**（只校验不展示） | M6 |

### 4.2f M4 任务清单（kb_qa 智能体，3 天）

**目标**：让 `kb_qa` 从「能跑的骨架」变成**可信赖的知识库问答** ——
回答带**可核对**的引用，且**不产生幻觉引用**。

**核心设计决策**：

| 议题 | 决策 | 理由 |
|---|---|---|
| `[KB-x]` 的 x 是什么 | **第 x 条检索结果**（从 1 开始） | 模型能可靠复述「第几条」，记不住数据库自增 id；「指代谁」的决定权必须留在系统手里 |
| 摘要是谁写的 | **系统从原文截取** | 模型写的摘要可能对不上原文；原文摘录用户点开就能核对 |
| 幻觉引用怎么办 | **丢弃 + 记入评审** | 展示会让用户以为文档里有那句话 |
| 引用绑在哪一轮 | **after_agent**（最终产出） | 评审可能触发返工，`after_model` 拿到的是被返工掉的版本 |
| 邻读按什么定位 | **ordinal**（文档内序号） | `chunk_id` 重建索引后会变，`ordinal` 是稳定的逻辑位置 |
| 邻读的可见性 | **agent 侧收口** | 邻读走内部通道（只按服务密钥鉴权），必须自己挡一层 |

| # | 任务 | 文件 / 位置 | 验收标准 | 状态 |
|---|---|---|---|---|
| M4-1 | 后端邻读 + 批量详情接口 | `backend/app/services/agent_index_service.py` + `backend/app/api/internal_retrieval.py` | `GET /chunks/neighbors`（按 ordinal 取前后各 ≤5 片）+ `GET /chunks/details`（批量回查）；响应带**文档名与库标识**（引用溯源要用） | ✅ |
| M4-2 | agent 侧邻读工具 | `agent/app/retrieval/service.py` + `agent/app/tools/per_doc_tools.py` | `read_chunk_neighbors(document_id, ordinal, before, after)`；**可见性收口**（白名单语义：拿不到可见集合 = 什么都看不到） | ✅ |
| M4-3 | 引用抽取器 + 追踪器 | `agent/app/citations/{extractor,tracker}.py` | 解析 `[KB-x]` / `[x]` / `【x】`；绑定到**真实切片**；越界编号判为**幻觉引用**并丢弃；追踪器按**首次出现**去重（编号不能错位） | ✅ |
| M4-4 | 引用溯源中间件 | `agent/app/middlewares/citation_trace.py` + `streaming.py` | 工具执行时**当场**记录检索结果；`after_agent` 绑定引用 → 写进 `state.citations` → 翻译成 `citations` SSE 事件 | ✅ |
| M4-5 | 评审加引用有效性检查 | `agent/app/middlewares/review_gate.py` | 引用编号超出本轮检索条数 → **判不通过并返工**；规则判得比模型准（模型意识不到自己编了编号） | ✅ |
| M4-6 | 生产化 YAML 与 Skill | `agent/agents/kb_qa.yaml` + `agent/skills/kb-answer/SKILL.md` | 引用协议（编号语义、越界后果）、邻读策略（何时用、上下文完整时不用）、检索词提取、不可信数据约束 | ✅ |
| M4-7 | 测试 + 质量门 | `agent/tests/test_m4_{citations,neighbors,citation_stream,rk18_retrieval,evals}.py` + `backend/tests/test_m4_chunk_neighbors.py` | pytest 双侧全绿 + ruff ✅ + mypy ✅ | ✅ |
| M4-8 | 评测集 | `agent/evals/kb_qa/{dataset.json,grader.py,run.py,README.md}` | 20 条业务问题；**引用有效性** + **答案正确性** + **幻觉文档名**三维度判定；离线可跑（不花钱、不联网） | ✅ |

**M4 交付物清单**

```text
新增  agent/app/citations/__init__.py                  1 个文件
      agent/app/citations/extractor.py                 1 个文件
      agent/app/citations/tracker.py                   1 个文件
      agent/app/middlewares/citation_trace.py           1 个文件
      agent/evals/kb_qa/__init__.py                    1 个文件
      agent/evals/kb_qa/dataset.json                   1 个文件
      agent/evals/kb_qa/grader.py                      1 个文件
      agent/evals/kb_qa/run.py                         1 个文件
      agent/evals/kb_qa/README.md                      1 个文件
      agent/tests/test_m4_citations.py                 1 个文件
      agent/tests/test_m4_neighbors.py                 1 个文件
      agent/tests/test_m4_citation_stream.py           1 个文件
      agent/tests/test_m4_rk18_retrieval.py            1 个文件
      agent/tests/test_m4_evals.py                     1 个文件
      backend/tests/test_m4_chunk_neighbors.py         1 个文件

改写  agent/app/retrieval/service.py      加 neighbors() + 详情回查（RK18 修复）
      agent/app/retrieval/visibility.py    收紧返回类型（永不返回 None）
      agent/app/tools/per_doc_tools.py     加 read_chunk_neighbors 工具
      agent/app/tools/bootstrap.py         挂载新工具
      agent/app/middlewares/__init__.py    八层栈 + 追踪器共享
      agent/app/middlewares/review_gate.py 引用有效性检查
      agent/app/graph/streaming.py         翻译 state.citations → citations 事件
      agent/app/graph/state.py             加 citations 字段
      agent/app/services/runtime_service.py 装配引用中间件
      agent/agents/kb_qa.yaml              生产化提示词与工具绑定
      agent/skills/kb-answer/SKILL.md      引用协议与邻读策略
      agent/tests/test_skills_bootstrap.py 更新 allowed-tools 断言
      backend/app/services/agent_index_service.py 邻读 / 批量详情 / 详情带文档名
      backend/app/schemas/agent_retrieval.py       新增 3 个契约
      backend/app/api/internal_retrieval.py        2 个新端点
```

**M4 验收证据**

```text
质量  ruff check app tests evals → All checks passed!（双侧）
      mypy app → Success: no issues found in 103 source files（agent）
              → Success: no issues found in 112 source files（backend）
      pytest tests/ → 594 passed（agent，497 → 594，新增 97 条 M4 用例）
      pytest tests/ → 1362 passed（backend，1344 → 1362，新增 18 条 M4 用例）
评测  python -m evals.kb_qa.run → 用例总数 20 / 通过 20 / 引用有效率 100% / 幻觉 0
端点  GET  /api/internal/agent/index/chunks/neighbors → 200（邻读）
      GET  /api/internal/agent/index/chunks/details   → 200（批量详情）
```

**M4 期间发现并修复的问题**

| 编号 | 问题 | 后果 | 修复 |
|---|---|---|---|
| RK18 | `RetrievalService._materialize` 只保留 `self._chunk_meta` 里的命中，而该缓存**只由 `cache_chunk_meta()` 填充 —— 生产路径从不调用它**（`refresh_vector_index()` 还会清空它） | **检索命中被全部丢弃**：BM25 命中 2 条，`search()` 返回 0 条。检索「看起来在工作」却永远拿不到内容，问答智能体于是如实回答「文档里没有提到」 | 关键词路的响应**本身带详情** → 直接缓存（`_cache_details`）；仍缺详情时向 per_doc **回查**（`_fetch_details`，走新加的 `/chunks/details`）。回归测试 `tests/test_m4_rk18_retrieval.py` **不预填任何缓存**，只给会返回命中的假后端 —— 正是原测试绕过的那一步 |
| RK19 | **Python 3.10 的 async 模式下** LangGraph 用独立 asyncio Task 跑节点，`contextvar` **不跨 Task 传播** | `get_stream_writer()` 与 `runtime.stream_writer` 都抛 `RuntimeError: Called get_config outside of a runnable context` → **`stream_mode="custom"` 这条路在 3.10 下根本发不出事件**，引用事件会静默丢失 | 改走「中间件返回**状态增量**」→ `state.citations` → `StreamTranslator` 从 `updates` 里读出来。**实测验证**（裸图与真实 `create_agent` 都验证过），并由 `tests/test_m4_citation_stream.py` 守住 |
| RK20 | `resolve_visible_space_ids` 的返回类型标注是 `list[int] | None`，但实现**永远不返回 `None`** | 类型标注误导调用方 —— 按「可能不限制」写代码会引入权限漏洞 | 收紧为 `list[int]`，并在文档里说明「白名单语义：拿不到就是什么都看不到」 |

**M4 遗留（转入后续阶段）**

| 项 | 转入 |
|---|---|
| **前端引用面板还没做** —— `citations` 事件已就绪，但前端只把 `sources` 存起来，没渲染列表 | M6 |
| 引用**定位跳转**未做（前端拿不到文档的 `identify` 之外的锚点信息） | M6 |
| 向量索引**仍无内存上限**（RK 登记的老问题） | M6 |
| **离线评测是「协议级」而非「回答质量级」** —— 真实模型的质量评测需要联网脚本 | M6 |
| RAG **检索质量**评测（Recall@5 / MRR）仍未做 | M6（见 §4.2g） |

### 4.2h M5 任务清单（doc_curation 智能体，4 天）

**目标**：交付「联网 → 加工 → 审批 → 落库」的完整闭环（需求 R4）。

**为什么这一期是整个 v2 里风险最高的一期**：M3–M4 全是**只读**链路，
写操作虽然有工具、有审批中间件，但**从来没真正挂到运行时的图上**。
M5 第一次让写路径端到端跑通 —— 「审批了才落库」这条不变量必须被守住。

**任务分解**

| # | 任务 | 交付物 | 状态 |
|---|---|---|---|
| M5-1 | 联网工具 `web_search` / `web_fetch` | `agent/app/tools/web_tools.py` | ✅ |
| M5-2 | 写工具扩展（改名 / 移动 / 删除） | `agent/app/tools/write_tools.py` + 后端契约与落库 | ✅ |
| M5-3 | `doc_curation` YAML + 两个 Skill | `agent/agents/doc_curation.yaml` + `agent/skills/doc_curation/` | ✅ |
| M5-4 | 审批闭环接线（写模式 + 落库执行 + 幂等） | `agent/app/middlewares/__init__.py` + `agent/app/api/chat.py` | ✅ |
| M5-5 | 工具装配接线（联网开关 / 写工具挂载） | `agent/app/tools/bootstrap.py` + `agent/app/services/runtime_service.py` | ✅ |
| M5-6 | 测试 | agent 58 条 + backend 14 条 | ✅ |
| M5-7 | 质量门（ruff / mypy / pytest 双侧） | 全绿 | ✅ |

**M5-1 联网工具**：两种后端可配（需求 Q4）

```text
provider=builtin（默认）  → 模型厂商 Responses API 的内置 web_search 工具
                            复用模型档案的 Key（零额外配置）
provider=external         → 通用搜索 API（Tavily 兼容协议）
                            Key 来自 web_search 分组的 external_api_key
```

**关键实现细节（照抄 ERP-AGENT 的做法）**：`builtin` 后端**必须**带
`tool_choice: {"type": "web_search"}` 强制调用搜索工具 ——
不强制的话模型会凭训练记忆直接回答，这是联网场景**幻觉的主要来源**。

**为什么联网抓取是「工具」而不是「Skill 脚本」**：ERP 的 `web-scraper`
在沙箱里 `pip install requests` 联网装依赖，说明它的沙箱默认允许网络；
而 per_doc 的沙箱**默认禁网**（规则 A9 的安全底线）。
因此分工是「**能力**走工具（agent 进程内 HTTP 客户端）、**加工**走 Skill（沙箱内纯文本转换）」。

**M5-2 写工具扩展**：三个新动作 + 破坏性标注

| 动作 | 语义 | 破坏性 |
|---|---|---|
| `rename_document` | 改名（不改正文，不校验乐观锁） | 否 |
| `move_document` | 换父节点 | 是 |
| `delete_document` | 删文档**及其全部后代** | 是 |

**为什么改名不校验乐观锁**：树上的 version 可能已过期（该文档正被别处编辑），
强制校验会让「只想改个名字」被 409 拒绝 —— 与 `document_service.rename_document` 的取舍一致。

**M5-3 智能体与 Skill**：YAML 声明式 + 两个 Skill 分工

```text
agent/agents/doc_curation.yaml       工具清单 + 提示词 + 写模式 + 联网开关
agent/skills/doc_curation/doc-curation/SKILL.md   联网加工成文档
agent/skills/doc_curation/doc-admin/SKILL.md      管理已有文档
```

Skill 放在 `skills/doc_curation/` scope 目录下 —— 目录名即 scope，
是**物理隔离**的硬边界（kb_qa 看不到这两个 Skill）。

**M5-4 审批闭环接线**：把 M3 写好但**从未挂载**的中间件接上

`WriteApprovalMiddleware` 在 M3 写好并有单测，但 `MiddlewareStack.build()`
**从未把它挂进栈** —— 结果是写操作会直接落库、绕过人工确认，
直接违反需求 R4 与规则 A10。M5 把它挂上，并补上配套的通道：

```text
装配层   MiddlewareStack(write_mode / approvals / tools_registry / account)
       → 写工具调用被拦下 → 审批单落库 → 返回「已挂起」给模型
执行层   POST /agent/approvals → decide() → 用「编辑后的参数」落库 → mark_executed
```

**M5-5 装配接线**：联网开关是**智能体级权限声明**，不是配置全局开关

```text
web_enabled = definition.web_search    ← 只有 YAML 声明了才挂联网工具
```

**新增文件**

```text
agent/app/tools/web_tools.py            联网工具（web_search / web_fetch）
agent/agents/doc_curation.yaml          doc_curation 智能体定义
agent/skills/doc_curation/doc-curation/SKILL.md
agent/skills/doc_curation/doc-admin/SKILL.md
agent/tests/test_m5_web_tools.py        34 条
agent/tests/test_m5_doc_curation.py     24 条
backend/tests/test_m5_write_actions.py  14 条
```

**改写**

```text
agent/app/tools/bootstrap.py            加 web_search 组装层 + EXTERNAL 副作用
agent/app/tools/write_tools.py          加 rename / move / delete + WRITE_TOOL_NAMES 静态清单
agent/app/tools/__init__.py             导出新增模块
agent/app/middlewares/__init__.py       挂载 WriteApprovalMiddleware
agent/app/middlewares/write_approval.py 泛型化 AgentMiddleware[HarnessState]
agent/app/services/runtime_service.py   联网配置 + 写模式 + 审批仓储接线
agent/app/api/chat.py                   修复审批执行的 space 参数传递
backend/app/schemas/agent_write.py      三个新动作 + DESTRUCTIVE_ACTIONS + 新字段
backend/app/services/agent_write_service.py  三个新动作的落库分支
```

**M5 验收证据**

```text
质量  ruff check app tests → All checks passed!（双侧）
      mypy app → Success: no issues found in 104 source files（agent）
              → Success: no issues found in 112 source files（backend）
      pytest tests/ → 652 passed（agent，594 → 652，新增 58 条 M5 用例）
      pytest tests/ → 1376 passed（backend，1362 → 1376，新增 14 条 M5 用例）
智能体 doc_curation 定义加载无问题；六个写工具 + 两个联网工具全部就位
      kb_qa 仍然只读、不联网（边界未被侵蚀）
```

**M5 期间发现并修复的问题**

| 编号 | 问题 | 后果 | 修复 |
|---|---|---|---|
| RK21 | `WriteApprovalMiddleware` **从未挂进 `MiddlewareStack`** —— M3 写好了、有单测，但运行时的图里没有它 | **写操作直接落库，绕过人工确认**：违反需求 R4 与规则 A10。M3 的单测只测中间件本身，没测「它有没有被挂上」，所以漏过了 | 挂进 `MiddlewareStack.build()`，并由 `test_m5_doc_curation.py` 的「挂载」用例守住（测**在不在栈里**，而不是只测中间件行为） |
| RK22 | `AgentRuntimeService._defines_write` 查注册表的副作用标记来判定「声明了写工具」 | **写工具永远挂不上**：注册表里的标记是**装配时**写进去的，而写工具正是这一步才装配 —— 首次请求时注册表为空，判定恒为 False。`kb_qa` 不声明写工具，所以此前从未暴露 | 改用**静态工具名清单** `WRITE_TOOL_NAMES` 判定，匹配规则与 `resolve_tools` 一致（精确 → 下划线前缀 → 子串） |
| RK23 | `bootstrap_tools` 把联网工具**注册**进注册表但**没返回**给调用方 | 模型看不见联网工具（注册表里有、工具列表里没有）= 挂了等于没挂 | 联网工具 `extend` 进返回列表。**教训**：「注册」与「交给模型」是两件事，只有后者才生效 |
| RK24 | 审批执行时把 `space=""` 硬编码传给 `_perform`，而 `space` 本就在工具参数里 | 落库永远失败（`缺少文档库标识`）；若把参数一并展开则变成「重复关键字参数」 | 从参数里摘出 `space` 显式传递，缺失时给出可读失败原因并标记审批单为失败 |
| RK25 | `parse_thread_id` 用 `partition` 拆线程标识，**没找到冒号时会把整串当成账号** | 畸形线程标识被解析成「账号=整串」—— 会话列表可能把**别人的线程**列到当前账号下（**越权**） | 显式要求「冒号两侧都非空」，否则退回 `("guest", "")`。**教训**：宽松的解析器会把「不认识的输入」误认成「合法的别人的输入」 |
| RK26 | 空消息的 checkpoint 也生成一条会话记录 | 会话列表里出现点进去是空白的「空壳会话」 | `_build_brief` 里判空消息列表 |
| RK27 | **四个中间件只实现了同步版** `wrap_tool_call`，而基类的 `awrap_tool_call` 默认抛 `NotImplementedError` | **本服务跑的正是 async**（`agent.astream`）—— **每一次工具调用都会崩**；审批功能与引用溯源**完全不可用**。M3–M5 的测试用 `invoke()`（同步）或只测中间件本身，**没在 async 里跑过图**，所以全绿 | 四个中间件补 `awrap_tool_call`，`ProgressiveSkillsMiddleware` 补 `awrap_model_call`；同步与异步**共用一个判定方法**（`_prepare` / `_check` / `_record`），避免两份实现漂移。由 `tests/test_m6_async_middleware.py` 守住（**参数化**，新增中间件漏了异步实现会立刻暴露） |

**M5 遗留（转入后续阶段）**

| 项 | 转入 |
|---|---|
| **前端审批卡片没有 diff 视图** —— 审批单能提交、能落库，但用户看不到「改了哪些字段」 | M6 |
| **前端没有智能体切换入口** —— `doc_curation` 只能靠路由判定命中，用户无法显式指定 | M6 |
| **联网搜索没有离线评测** —— 真实搜索依赖网络，无法进 CI | M6 |
| `web_search` 分组的 `external_api_key` **明文存库**（模型档案的 Key 走 Fernet 加密，搜索 Key 没走） | M6 / 部署期处理 |
| **向量索引仍无内存上限**（RK 登记的老问题） | M6 |
| RAG **检索质量**评测（Recall@5 / MRR）仍未做 | M6（见 §4.2i） |

### 4.2i M2 检索层尾巴：离线评测集（**待评估**）

**为什么单独列**：M2 交付了混合检索，但**没有任何客观指标**证明它比纯关键词检索好。
风险登记 RK2 / RK3（向量效果、切片策略）都指向同一个缺口 ——
**没有标注集，两项决策就只能靠直觉**。

**最小可行方案**（不新建工程，纯 pytest + JSON）：

```text
agent/evals/rag/dataset.json     20~30 条标注（query + 相关文档 id + 期望片段）
agent/evals/rag/test_rag.py       算 Recall@5 / MRR / 命中率
```

**能回答的问题**：

| 问题 | 指标 |
|---|---|
| 向量检索到底有没有用 | 关掉向量后的 Recall@5 差值 |
| 切片粒度合不合适 | 同一 query 在不同 chunk_size 下的 Recall@5 |
| 「零命中排除」是不是太严 | 命中率 vs 误召回率 |

**成本**：约 0.5 天（标注 20 条要人工，但**一次投入长期受益**）。

**为什么现在做有价值**：M4（kb_qa）上线后，检索质量直接决定回答质量；
而**那时再改切片策略要重建全部索引**，成本比现在高一个量级。

**为什么可以缓**：当前 kb_qa 只有一个智能体、文档量小，
**人工抽样判断够用**。等文档量过千、或开始纠结切片策略时再补。

### 4.2j M6 任务清单（前端与评测，3 天）

**目标**：把 M3–M5 造出来的后端能力**真正交付到用户手上**，
并补上客观评测。

**为什么 M6 排在最后**：前面的里程碑都在造「能力」（能检索、能审批、
能联网），M6 是让这些能力**被看见**。没有 M6，M5 的写路径闭环
在用户眼里等于不存在。

| # | 任务 | 文件 / 位置 | 验收标准 | 状态 |
|---|---|---|---|---|
| M6-0 | **补齐 SSE 契约缺口** | `agent/app/middlewares/{write_approval,observability}.py` + `agent/app/graph/streaming.py` | `approval_required` / `usage` / `routing` 三种事件**真的发得出去** | ✅ |
| M6-0b | **补齐中间件的异步实现** | `agent/app/middlewares/*.py` | 四个中间件在 `astream` 里不抛 `NotImplementedError` | ✅ |
| M6-1 | 审批载荷统一构造 | `agent/app/approvals/payload.py` | SSE 事件与列表接口给出**完全一样**的结构 | ✅ |
| M6-2 | 会话列表与历史 | `agent/app/graph/conversations.py` + `agent/app/api/conversations.py` | 列表、历史消息、删除三个接口可用 | ✅ |
| M6-3 | 前端会话面板 | `frontend/src/composables/useAgentConversations.ts` + `AgentConversationPanel.vue` | 列表 / 切换 / 删除 / 新建 | ✅ |
| M6-4 | 前端审批卡片升级 | `frontend/src/components/AgentApprovalCard.vue` | 人话预览、倒计时、破坏性标注 | ✅ |
| M6-5 | 前端引用面板 | `frontend/src/components/AgentCitationPanel.vue` | `citations` 事件渲染成可点击的来源列表 | ✅ |
| M6-6 | 检索质量评测 | `agent/evals/rag/` | Recall@K / MRR 指标可跑 | ✅ |
| M6-7 | 质量门 | 全绿 | ruff / mypy / pytest 双侧 | ✅ |

**M6-0 的三个缺口**（M3–M5 期间**从未被发现**，因为每一段单独看都对）

| 缺口 | 症状 | 根因 |
|---|---|---|
| `approval_required` **从未发出** | 审批单落库了、接口能读到、前端有卡片组件 —— 但**没有推送通路** | 中间件把审批单存了，却没写进 state；翻译层只认 state |
| `routing_reason` **恒为空** | 前端不知道「这轮由谁接的、为什么」 | 路由判定发生在装配期，中间件跑在运行期，两者之间没通路 |
| `usage` **从未采集** | 成本与配额没有依据 | 同上，没有采集点 |

**为什么走 state 而不是 `stream_mode="custom"`**：Python 3.10 的 async 模式下，
LangGraph 用独立 asyncio Task 跑节点，`contextvar` **不跨 Task 传播** ——
自定义事件**实测发不出去**（RK19）。state 回传是**实测可行**的那条路
（引用溯源的 `citations` 走的就是它）。

**M6-1 为什么必须统一构造**：审批卡片出现在**两个地方** ——
对话过程中（`approval_required` 事件）与刷新页面后（`GET /agent/approvals`）。
两处结构若不一致，前端要么写两套渲染逻辑，
要么出现「对话里能显示、刷新后显示不出来」。

**M6-2 的权限模型**：线程标识是 `"{account}:{conversation_id}"` ——
账号是**物理前缀**。列会话就是**按前缀过滤**，
账号隔离是物理保证而非应用层过滤。

**M6 验收证据**

```text
质量  ruff check app tests evals → All checks passed!（双侧）
      mypy app → Success: no issues found in 108 source files（agent）
              → Success: no issues found in 112 source files（backend）
      pytest tests/ → 730 passed（agent，652 → 730，新增 78 条 M6 用例）
      pytest tests/ → 1376 passed（backend，无新增用例 —— 代理层是透传）
      前端 npm run build → ✓ built（vue-tsc 类型检查随构建执行）
      前端 npm run lint → 无告警
      检索评测 python -m evals.rag.runner → 命中率 100%、MRR 1.0
```

**M6-6 的两个关键取舍**

| 取舍 | 决定 | 理由 |
|---|---|---|
| 标注粒度 | **文档级**而非切片级 | 切片是索引策略的产物 —— 改一次切片策略所有切片 id 全变，标注集就废了 |
| 标注集有效性 | **禁止「单库单文档」的平凡用例** | 候选集只剩 1 篇时排序是平凡的，Recall@1 恒为 1、MRR 恒为 1，指标**完全失去意义** |

**第二个坑是实际踩过的**：v1.0 标注集每条用例都带 `space_ids`，
跑出来「Recall@1=95%、MRR=1.0」看起来很美 ——
实际上根本没有竞争。v1.1 把 `space_ids` 全部清空，
所有文档互相竞争，指标才真的在测「排序对不对」。
由 `test_no_trivial_single_document_cases` 守住。

**两种 Recall 都要**：一条查询常标 2 个相关文档（都算对），
但问答场景里模型**只需要一条**就能作答。
只看「全部相关」的 Recall，「捞到 1/2」会被算成 0.5 分 ——
数值上像「一半对」，实际上模型已经够用了。
所以同时给 `recall`（全部相关）与 `any_recall`（命中任一）。

**M6 期间发现并修复的问题**

| 编号 | 问题 | 后果 | 修复 |
|---|---|---|---|
| RK25 | `parse_thread_id` 对**没有冒号**的线程标识用 `partition` 拆分，会把整串当成账号 | 畸形线程标识会被解析成「账号=整串」—— 会话列表可能把**别人的线程**列到当前账号下（越权） | 显式要求「冒号两侧都非空」，否则退回 `("guest", "")`。**教训**：宽松的解析器会把「不认识的输入」误认成「合法的别人的输入」 |
| RK26 | 空消息的 checkpoint 也会生成一条会话记录 | 会话列表里出现点进去是空白的「空壳会话」 | `_build_brief` 里判空消息列表 |
| RK27 | **四个中间件只实现同步版**（`wrap_tool_call`），而基类的 `awrap_tool_call` 默认抛 `NotImplementedError` | **本服务跑的正是 async**（`astream`）—— **每一次工具调用都会崩**；审批功能与引用溯源**完全不可用** | 四个中间件补 `awrap_tool_call`，`ProgressiveSkillsMiddleware` 补 `awrap_model_call`；同步与异步**共用一个判定方法**（`_prepare` / `_check` / `_record`） |

**RK27 为什么 M3–M5 的测试全绿**：那些测试用 `invoke()`（同步），
或只测中间件本身而**不经过图**。单测中间件时同步版是好的；
只有**真的在 async 里跑图**才会暴露。

**教训**：「中间件挂进栈里了」不等于「它在运行时会工作」。
运行时的工作方式（同步 / 异步）必须被测到。

**M6 遗留（转入后续阶段）**

| 项 | 转入 | M7 结果 |
|---|---|---|
| **前端审批卡片没有 diff 视图** —— 能显示人话摘要，但看不到「改了哪些字段」 | M7 | ✅ M7-1 已解决 |
| **前端没有智能体切换入口** —— `doc_curation` 只能靠路由判定命中 | M7 | ✅ M7-2 已解决 |
| **引用面板未做** —— `citations` 事件已就绪但没渲染列表 | M7 | ✅ M6-5 已解决（引用面板在 M6 完成） |
| **向量索引仍无内存上限**（RK 登记的老问题） | M7 | ✅ M7-3 已解决 |
| RAG **检索质量**评测（Recall@5 / MRR）仍未做 | M6（见 §4.2i，M6-6） | ✅ M6-6 已完成 |
| `web_search` 分组的 `external_api_key` **明文存库** | 部署期处理 | ⬜ 转入部署期 |

### 4.2j M7 任务清单（体验收尾与资源护栏，3 天）

**目标**：把 M6 留下的三个「界面上看不出异常」的缺口补上，
并给唯一会无上界增长的内存结构加护栏。

**为什么这三个任务排在最后**：它们都不影响「能不能用」，
但影响「用得对不对」—— 而且三个的故障形态都是**静默**的：

| 任务 | 静默故障 | 用户看到的 |
|---|---|---|
| M7-1 审批 diff | 落库参数 ≠ 用户批准时看到的参数 | 一切正常，只是「批准的和我看到的不一样」 |
| M7-2 智能体切换 | 用户以为在用 A，实际路由到 B | 一切正常，**没有任何提示** |
| M7-3 向量索引上限 | 内存被吃光 → 进程被 OOM Kill | 一切正常，直到机器突然卡死 |

| # | 任务 | 文件 / 位置 | 验收标准 | 状态 |
|---|---|---|---|---|
| M7-1 | **审批卡片 diff 视图** | `agent/app/approvals/diff.py`（新建）+ `payload.py` + 前端 `AgentApprovalDiff.vue` + `utils/agent-diff.ts` | 逐字段 before/after；长文本报体量；编辑中实时预览、批准后权威 diff | ✅ |
| M7-2 | **智能体切换入口** | 前端 `AgentSwitcher.vue`（新建）+ `views/AgentChatView.vue` + `agents/base.py`（能力声明） | 可手动指定智能体；能力徽标（只读/可写/联网）；显式选择与自动路由**不混淆** | ✅ |
| M7-3 | **向量索引内存上限** | `agent/app/retrieval/searcher.py` + `service.py` + `api/index.py` + 配置 `vector_index_max_mb` | 字节上限；超限淘汰最旧；统计可观测；关键词路兜底 | ✅ |
| M7-4 | **测试 + 质量门** | `agent/tests/test_m7_*.py` + `backend/tests/test_m7_*.py` + `frontend/scripts/check-agent-diff.ts` | pytest 双侧全绿；ruff / mypy / vue-tsc / eslint 全绿 | ✅ |
| M7-5 | **文档回填** | 本文件 + `docs/ARCHITECTURE.md` + `docs/modules/AGENT.md` | 三处状态与代码一致 | ✅ |

**M7-1 的三个关键决策**

| 决策 | 决定 | 理由 |
|---|---|---|
| diff 在**哪**算 | **服务端权威 + 前端预览** | diff 是审批记录的一部分（要落库、跨进程一致）；前端算的只活到那一帧，刷新就没了 |
| 字段名怎么显示 | **人话标签**（`document_name` → 文档名称） | 审批卡片是给「不懂参数」的人看的 |
| 长文本怎么对比 | **只报体量**（`+12 行，-3 行`），不逐字 | 逐字对比会让审批卡片变成文本编辑器；审批人要的是「改动有多大」 |

**M7-1 为什么要两处都算**：服务端在审批单落库时存一份**权威** diff
（用户批准的可能不是他看到的东西，必须可追溯）；前端在提交**之前**算一份
**预览** diff（服务端此时还没有 "after" —— 用户正在输入框里改，还没提交）。
两处规则必须**逐条对齐**，否则用户会看到「预览说改了 3 项，提交后说改了 5 项」，
这会让人完全不敢点批准。
由 `agent/tests/test_m7_agent_switch_diff_index.py::TestDiffParityWithFrontend`
与 `frontend/scripts/check-agent-diff.ts` **双端各测一遍**守住。

**跨端一致性靠「同规则 + 双端各测」而不是「共享代码」**：两端不能共享同一份
实现（规则 A1 —— agent 与 backend 不共享包，前端更不可能 import Python），
所以只能靠同规则 + 双端断言来保证。

**M7-2 的关键决策：「显式选择」与「自动路由」必须可区分**

| 场景 | 请求里带不带 `agent` | 语义 |
|---|---|---|
| 用户在切换器里点了某个智能体 | **带** | `source="explicit"` —— 不许路由器改写 |
| 用户没动切换器 | **不带** | `source="rule"` / `"llm"` —— 交给路由器判定 |

**这里踩过一个坑**：切换器初始化时会把第一个智能体的名字填进状态，
于是**每一轮请求都带着 `agent="kb_qa"`** —— 智能路由器**从未被触发过**。
表现为「我怎么问都是同一个智能体在答」，但界面上没有任何异常。
修复方式是引入 `agentExplicit` 标志：只有用户**真的点了**才发 `agent` 参数。

**能力声明从定义推导，不另配字段**：另配 `capabilities` 字段就多一处
可能与实际工具不一致的地方（人改了 `tools` 忘了改 `capability`）。
从 `tools` / `web_search` 推导，**不可能不一致**。

**M7-3 的关键决策：上限按「字节」而不是「条数」**

| 决策 | 决定 | 理由 |
|---|---|---|
| 上限单位 | **字节**（`vector_index_max_mb`） | 不同嵌入模型的维度差异巨大（384/768/1536），按条数算不出真实占用 —— 那才是问题的根源 |
| 淘汰谁 | **最旧的**（FIFO） | 最新写入的向量与当前嵌入模型一致性更高；最旧那批往往对应最早索引的文档，正文可能早就变了 |
| 淘汰的后果 | **召回不全**，不是**检索失败** | 关键词路仍然可用，混合检索照常工作 —— 降级是「静默但可观测」的 |
| 上限过小 | **清空索引** | 连一条都装不下时向量路彻底不通，关键词路兜底 |

**为什么默认 256 MB**：向量以 Python `list[float]` 存内存，
每个 float 是 24 字节对象 + 8 字节指针 ≈ 32 字节，768 维约 24 KB。
256 MB 大约装一万条 ≈ 一千篇文档 —— 够个人文档库用，
又不至于把 8 GB 内存的机器吃垮。

**M7 验收证据**

```text
质量  ruff check app tests → All checks passed!（双侧）
      mypy app → Success: no issues found in 109 source files（agent）
              → Success: no issues found in 112 source files（backend）
      pytest tests/ → 全绿（agent，新增 56 条 M7 用例）
      pytest tests/ → 全绿（backend，新增 13 条 M7 用例）
      前端 vue-tsc --noEmit → 无错误
      前端 eslint . → 无告警
      前端 npm run check:agent-diff → 34 条通过，0 条失败
```

**M7 期间发现并修复的问题**

| 编号 | 问题 | 后果 | 修复 |
|---|---|---|---|
| RK28 | 智能体切换器初始化时把第一个智能体名填进状态 → 每一轮请求都带 `agent` 参数 | **智能路由器从未被触发过** —— 用户问什么都是同一个智能体在答，且界面上无任何异常 | 引入 `agentExplicit` 标志；只有用户**真的点了**才发 `agent` 参数；自动路由的结果显示「自动」徽标 |
| RK29 | 服务端 `_change_kind` 先判「是不是文本」，再判「有无」 | 「新增一个字符串字段」被判成 `text` —— 但它明明是**新增**（没有前值可比）；前后端判据顺序不一致会进一步放大 | 两端统一改为「先判有无、再判文本」；由跨端一致性测试守住 |
| RK30 | Python `splitlines()` 与 JS `split('\n')` 的切行规则不同（前者还吃掉结尾空行） | 同一段文本在前后端算出的「改了 N 行」对不上 —— 用户会看到前后矛盾的 diff | 两端统一用显式的三换行符切分；且按**去空白后**的行做匹配，纯空白差异不再被报成「改了 1 行」 |

**M7 遗留（转入部署期）**

| 项 | 说明 |
|---|---|
| `web_search` 分组的 `external_api_key` **明文存库** | 与 `model_profiles.api_key` 的处理方式对齐（脱敏 + 保留原值），属部署期事项 |
| RK15 市场 Skill 的**信任分级** | 当前只有「技术层校验」；第三方 Skill 与自带 Skill 同权 |
| RK2 / RK3 切片策略与检索效果的**数据驱动选型** | 需要真实标注集，非代码工作 |


### 4.3 环境与命令速查（已实测验证）

> **以下命令均于 2026-12-02 实测通过**，可直接复制使用。

| 用途 | 命令 | 工作目录 |
|---|---|---|
| **agent 解释器** | `.\.venv\Scripts\python.exe` | `per_doc/agent/` |
| **后端解释器** | `.\.venv\Scripts\python.exe` | `per_doc/backend/` |
| **跑 agent 测试** | `.\.venv\Scripts\python.exe -m pytest tests/ -q` | `per_doc/agent/` |
| **跑后端测试** | `.\.venv\Scripts\python.exe -m pytest tests/ -q` | `per_doc/backend/` |
| **agent 服务冒烟** | `.\.venv\Scripts\python.exe -c "from app.main import app; print('OK')"` | `per_doc/agent/` |
| **查残留引用** | `Select-String -Path "agent\app\**\*.py" -Pattern "app\.(agents\|graph\|tools\|llm)"` | `per_doc/` |

**基线状态（2026-12-03 实测）**

```text
【M0 清理前】agent 测试：432 passed ✅   （耗时约 108s）
【M0 清理后】agent 测试：157 passed ✅   （耗时约 15s）
【M1 完成后】agent 测试：190 passed ✅   （新增 33 条 M1 用例）
【M1 完成后】后端测试：全绿 ✅（新增 50 条 M1 用例）
【M2 完成后】agent 测试：300 passed ✅   （新增 110 条 M2 用例，耗时约 27s）
【M2 完成后】后端测试：1339 passed ✅    （新增 52 条 M2 用例，耗时约 134s）
【M4 完成后】agent 测试：594 passed ✅   （新增 97 条 M4 用例）
【M4 完成后】后端测试：1362 passed ✅    （新增 18 条 M4 用例）
【M5 完成后】agent 测试：652 passed ✅   （新增 58 条 M5 用例，耗时约 38s）
【M5 完成后】后端测试：1376 passed ✅    （新增 14 条 M5 用例，耗时约 163s）
【M6 完成后】agent 测试：730 passed ✅   （新增 78 条 M6 用例，耗时约 41s）
【M6 完成后】后端测试：1376 passed ✅    （无新增用例 —— 代理层是透传）
【M7 完成后】agent 测试：786 passed ✅   （新增 56 条 M7 用例）
【M7 完成后】后端测试：1389 passed ✅    （新增 13 条 M7 用例 —— 契约镜像）
ruff check app tests scripts → All checks passed!
mypy app → Success: no issues found
pytest 版本：9.2.0（agent/.venv）　Python：3.12.10
```

> ⚠️ **注意**：后端测试套件跑完约需 2 分钟以上，超过默认命令超时。
> 执行时用 `block_until_ms` 设大一点，或让它在后台跑。
>
> **432 → 157 是预期的**：M0 删掉 16 个测试文件（对应 275 个用例），
> 剩余 157 个必须**全绿** —— 出现任何失败都说明删多了。
> **157 是 M1–M3 的新锚点。**

### 4.4 全阶段任务总览

> 各阶段的详细任务清单在对应阶段开始时，由执行者展开填写。下方是全景索引。

| 阶段 | 核心交付物 | 详细清单位置 |
|---|---|---|
| M0 | 清理 + 归档 + 规则更新 | §4.2（已展开） |
| M1 | `md_agent_settings` + 模型档案 + 内部拉取接口 | §4.2b（已展开） |
| M2 | `md_agent_chunks` / `md_agent_embeddings` + Chunker 插件 + 索引同步 | §4.2c（已展开） |
| M3 | Harness 图 + 中间件栈 + 三层记忆 + 可插拔底座 | §4.2d（已展开） |
| M3.5 | `md_agent_skills` + 安装流水线 + Skills 管理页 | §4.2e（已展开） |
| M4 | `kb_qa` YAML + 引用溯源 | §4.2f（已展开） |
| M5 | `doc_curation` YAML + 联网工具 + 审批闭环 | §4.2h（已展开） |
| M6 | 对话页重做 + 管理页 + 评测集 | §4.2i（**已展开**） |
| M7 | 审批 diff + 智能体切换 + 向量索引上限 | §4.2j（**已展开**） |

**M2 尾巴**：离线评测集（RAG 评测） | §4.2i（**待评估**，0.5 天） |

---

## 5. 执行标准

### 5.1 模块化开发流程（来自 `global.mdc` §13，强制）

```text
1. 明确模块边界 → 先定义接口/类型签名（Protocol 先行）
2. 实现该模块（不夹带其他模块的功能）
3. 自测：核心流程 + 边界场景 + 异常输入
4. 自测通过 → 接入主流程
5. 回填三处文档（见 §7）
6. 进入下一个模块
```

**禁止**：写完多个模块再统一测试；实现 A 模块时顺手写 B 模块。

### 5.2 每个任务的完成定义（DoD）

一个任务算「完成」，必须**同时**满足：

- [ ] 代码写完，无 `TODO` 占位（预留埋点除外，需带 `# TODO(scope): 说明` 注释）
- [ ] **pytest 实际运行通过**（不是「应该能过」）
- [ ] 异常分支已测：服务抛错 / 返回 None / 空结果集
- [ ] 非法入参已测：空字符串 / 超长 / 类型错误 / 缺字段
- [ ] 资源读写失败已测：文件不存在 / 连接中断 / 权限不足
- [ ] **未引入新的违反 A1–A14 的依赖方向**
- [ ] 三处文档已回填（见 §7）
- [ ] git commit 信息规范：`feat(agent): xxx` / `fix(agent): xxx` / `refactor(agent): xxx`

### 5.3 自测方式（来自 `personal.mdc` §10）

| 层 | 方式 | 证据 |
|---|---|---|
| 后端 / agent | `pytest` **实际运行**，贴出通过率 | 命令 + 输出 |
| 前端 | 启动 dev server，**浏览器实际点一遍** | 截图或操作记录 |
| 接口 | `curl` 打真实请求，确认返回符合契约 | 请求 + 响应 |
| 检索 | 跑 `evals/rag/` 离线评测，对比 Recall@5 | 评测表 |

**发现问题当场修，不要留到最后统一修。**

### 5.4 阶段验收门槛（每阶段结束时必须全绿）

```text
✅ 本阶段所有 pytest 通过
✅ 阶段专项验收标准全部满足（见 §4.2 格式）
✅ 本阶段新增表有 Alembic 迁移，且能在空库上跑通
✅ 端到端手工验收清单通过（涉及前后端联动的阶段）
✅ 三处文档已回填，状态与代码一致
✅ 引入的可选依赖不影响默认安装路径
```

### 5.5 提交策略

| 规则 | 说明 |
|---|---|
| **一阶段一提交** | 每个阶段独立提交，便于回滚与评审 |
| **阶段内可多次提交** | 模块粒度的提交，消息写清模块编号 |
| **不提交半成品** | 阶段验收未过不提交 |
| **可选依赖走 extras** | `pip install -e ".[mongodb,docker,langfuse]"`，不进核心依赖 |

---

## 6. 风险登记

| # | 风险 | 影响 | 对策 | 状态 |
|---|---|---|---|---|
| RK1 | MongoDB / Docker / Langfuse 做成强依赖导致 Windows 装不起来 | 高 | **接口照 ERP 设计，实现可插拔，默认轻量**（方案 §2.3） | ✅ 已定策 |
| RK2 | 向量检索效果不佳，白做 M2 | 中 | 先做离线评测集（20 条标注），**用 Recall@5 数据决定是否继续** | ⬜ 待评估（见 §4.2f） |
| RK3 | 切片策略选错，重建索引成本高 | 中 | 4 种策略在同一标注集上对比，用数据决定默认 | ⬜ 待评估（见 §4.2f） |
| RK4 | 市场 skill 存在供应链风险 | 高 | AST 扫描 + 路径穿越防护 + zip bomb 防护 + 禁网沙箱（方案 §3.6.4） | ✅ 已实现（M3.5-2） |
| RK5 | 联网搜索幻觉（模型不用搜索就答） | 高 | `tool_choice` 强制调用 + 强制带 URL 来源 | ✅ 已定策 |
| RK6 | 审批链路状态机复杂，容易出死锁 | 中 | `approval_id` 幂等 + TTL 自动拒绝 + 深 diff | ✅ 已实现（M3-8） |
| RK7 | 长会话上下文爆炸 | 中 | 三层渐进披露 + token 预算护栏 | ✅ 已实现（M3-5/M3-6） |
| RK8 | 前后端契约不一致 | 中 | 每阶段跑 `curl` 契约核对；契约写入 `modules/CONTRACT.md` | ⬜ 全程 |
| RK9 | 内部检索通道不做逐用户过滤，导致越权检索 | **高** | agent 侧先算**可见库白名单**再传给检索层；拿不到可见集合 → 返回空集（白名单语义，M3-10） | ✅ 已修复 |
| RK10 | 工具实例绑定请求级 Cookie，被下一请求复用 → 身份串号 | **高** | Cookie **按调用传入**而非绑在客户端实例上；工具实例按请求装配 | ✅ 已修复 |
| RK11 | per_doc 代理层不透传调用者 Cookie → agent 侧白名单恒空，检索永远无结果 | **高** | `AgentClient.stream_chat` 透传 `Cookie` 头（过滤非法字符防注入）；API 层从 `request.cookies` 取值 | ✅ 已修复 |
| RK12 | SQLite 的 `UNIQUE(account, ...)` 拦不住 `account IS NULL` 的同名记录 | 中 | 两条**部分唯一索引**（`sqlite_where`）分别约束公共与用户记录（M3.5-1） | ✅ 已修复 |
| RK13 | 安装流水线的「归档根目录」判定不可靠 → GitHub 仓库装不上 | 中 | 以 **frontmatter 的 name** 为准；落盘目录用 name（M3.5-2） | ✅ 已修复 |
| RK14 | 用户 Skill 进进程级注册表 → A 用户的 Skill 出现在 B 用户会话里 | **高** | 用户 Skill 走 `SkillCatalog(overlays=...)` 的**按请求叠加**（M3.5-3） | ✅ 已修复 |
| RK15 | 市场 Skill 的来源信任未分级 —— 第三方 Skill 与自带 Skill 同权 | 中 | 当前只有「技术层校验」（AST / 路径 / 体积）；**信任分级**待做 | ⬜ 转入 M6 |
| RK16 | 后台索引通知的**守护线程**在测试会话结束后才结束 → 日志流已关闭 → `ValueError: I/O operation on closed file` 被 pytest 记为**随机用例**失败 | 中 | 通知线程里的日志改为 `contextlib.suppress` 兜住；测试夹具把通知**打桩**（通知不产出可观测状态，打桩零影响） | ✅ 已修复 |
| RK17 | `get_settings` 用 `lru_cache` 装饰，「构造 → 写入缓存」**非原子** → 守护线程把旧配置写回缓存 → 配置缓存被污染 | 中 | 改为**手写缓存 + `RLock`**（backend 与 agent 双侧）；保留 `cache_clear()` 兼容调用点 | ✅ 已修复 |

---

## 7. 文档回填清单（每完成一个阶段必做）

> 来自 `global.mdc` §14 与 `personal.mdc` §12 的强制要求。

| # | 文件 | 改什么 | 位置 |
|---|---|---|---|
| 1 | `docs/ARCHITECTURE.md` | §5.3 智能体模块进度总表：状态 / 完成日期 / 依赖 / 备注 | §5.3 表格 |
| 2 | `docs/modules/AGENT.md` | 新增 v2 重构章节：设计要点 / 关键决策 / 实现与设计的偏差 / 遗留待办 | 模块档案 |
| 3 | **本文件** | §4 当前进度 → 下一阶段；对应阶段任务清单状态更新 | §4 |
| 4 | `docs/README.md` | 若新增文档则补索引 | 索引表 |
| 5 | `docs/modules/CONTRACT.md` | 若接口契约变化则更新 | 契约表 |

> **文档状态必须与代码实际进度一致，不允许文档与代码脱节。**

---

## 8. 关键设计速查（实现时对照）

> 详细论证在 `history/AGENT_REBUILD_PLAN-v2.md`，此处只列实现时最容易忘的硬性细节。

### 8.1 可插拔后端的四个配置项

```yaml
store:
  backend: sqlite        # sqlite | mongodb
sandbox:
  backend: subprocess    # subprocess | docker
observability:
  backend: local         # local | langfuse
checkpointer:
  backend: sqlite        # sqlite | mongodb
```

**业务代码不得出现 `if backend == "mongo"` 这类分支。**

### 8.2 Skills 三层渐进披露

| 层 | 内容 | 常驻上下文 |
|---|---|---|
| L1 目录 | `name` + `description` | ✅ |
| L2 正文 | `SKILL.md` 的 Markdown | ❌ 命中后加载 |
| L3 资源 | `scripts/` / `references/` / `assets/` | ❌ 调用时加载 |

**运行时三个工具**：`list_skills(query, offset, limit)` / `read_skill(skill_id)` / `read_skill_resource(skill_id, path, offset, max_chars)`

**新装的 skill 无需重启即可用** —— 这是 M3.5 的核心验收点。

### 8.3 切片策略四种内置

```yaml
chunking:
  strategy: structure    # structure | fixed | separator | heading
  chunk_size: 600
  chunk_overlap: 100
  separators: ["\n## ", "\n\n"]    # strategy=separator 时生效
```

**外部脚本契约**：

```text
stdin  ← {"markdown": "<全文>", "document_id": 123, "space_id": 1}
stdout → [{"content": "...", "heading_path": "...", "token_count": 123}, ...]
exit code 0 = 成功；非 0 = 失败（降级到默认切分器）
```

### 8.4 索引同步链路

```text
文档保存 → 事务提交 → FTS5 索引更新(现有, ~5ms) → 异步通知 agent → 切分+嵌入(后台)
```

**一致性用内容哈希**，不用时间戳：

```text
source_hash(chunk) vs sha256(md_documents.markdown)
  相等   → 索引新鲜
  不相等 → 索引过期 → 降级关键词路 + 触发异步重建
```

### 8.5 联网搜索的两个后端

```yaml
web_search:
  provider: builtin      # builtin | external
  model: deepseek-chat    # builtin 时：用哪个模型的搜索能力
  # builtin 不需要额外 Key —— 复用模型档案的 Key
```

**`tool_choice` 必须强制指定**，否则模型会凭记忆瞎答。

### 8.6 记忆三层

| 层 | 内容 | 存储 | 进上下文时机 |
|---|---|---|---|
| HOT | 当前会话活跃事实 | `md_agent_memories` | 本轮即用 |
| WARM | 跨会话偏好/事实 | `md_agent_memories` | 检索命中时 |
| COLD | 归档的历史 | `md_agent_memories` | 不进上下文 |

---

## 9. 变更记录

| 日期 | 阶段 | 变更 | 提交 |
|---|---|---|---|
| 2026-12-02 | - | v2 方案定稿（后归档为 `docs/history/AGENT_REBUILD_PLAN-v2.md`） | - |
| 2026-12-02 | M0 | 建立执行台账 + 接入文档导航 + 归档 v2 方案 + 新增 A12–A14/B1–B10 规则 + 架构总纲登记 AG14–AG22 + 模块档案建 v2 章节 | - |
| 2026-12-02 | M0 | **删除** `app/{agents,graph,tools,llm}` 四包 + 16 个测试文件 + 2 个脚本；**改写** `main.py` / `api/chat.py` / `api/schemas.py` 为占位实现；**更新** README / requirements / pyproject / .env.example；**保留**三处资产一字未改 | ⏸ 待统一提交 |
| 2026-12-04 | M7 | **审批卡片 diff 视图**：新增 `agent/app/approvals/diff.py`（服务端权威 diff）+ 前端 `AgentApprovalDiff.vue` / `utils/agent-diff.ts`（编辑中实时预览）；审批载荷新增 `diff` / `decided_args` / `decision` 三字段（agent + backend 双侧镜像）；**智能体切换入口**：新增 `AgentSwitcher.vue`，智能体清单新增 `capabilities` / `write_mode`；**向量索引内存上限**：`VectorIndex` 加字节上限与 FIFO 淘汰，新增配置 `vector_index_max_mb`（默认 256 MB），`GET /agent/index/stats` 暴露 `vector_bytes` / `vector_max_bytes` / `vector_dropped` / `vector_truncated`；修复 RK28（路由器从未被触发）/ RK29（改动性质判据顺序）/ RK30（前后端切行规则不一致） | ⏸ 待统一提交 |

---

*本台账与 `history/AGENT_REBUILD_PLAN-v2.md` 配套使用：方案回答「为什么这么设计」，本文件回答「现在做到哪、下一步做什么」。*
