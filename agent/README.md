# per_doc Agent Service

> per_doc 的**独立智能体服务**：检索增强问答、工具调用、Skills 执行。
>
> 与 per_doc 后端是两个**独立进程、独立依赖、独立端口**的 FastAPI 应用。
> 设计决策见 `../docs/modules/AGENT.md`，v2 方案见 `../docs/history/AGENT_REBUILD_PLAN-v2.md`。

> ✅ **当前状态：v2 重构 M0–M7 全部收官 —— 服务功能完整可用。**
>
> 两个智能体均已上线并通过端到端验收：
>
> | 智能体 | 能力 | 状态 |
> |---|---|---|
> | `kb_qa` | 只读问答（检索 + 引用溯源 + 邻读） | ✅ 可用 |
> | `doc_curation` | 写操作（六个写工具 + 审批闭环 + 联网） | ✅ 可用 |
>
> 配套能力：YAML 智能体注册表、七层中间件栈、三层记忆、切片级混合检索
> （BM25 + 向量 + RRF）、索引自愈、SSE 事件契约（`token` / `citations` /
> `tool_call` / `approval_required` / `usage` / `done`）。
>
> 进度与下一步见 **`../docs/AGENT_EXECUTION_PLAN.md`**。

---

## 为什么是独立服务

| 收益 | 说明 |
|---|---|
| 依赖隔离 | langchain / langgraph 只进本服务，**不进 per_doc 镜像**（规则 A2） |
| 故障隔离 | 智能体崩溃不影响文档服务照常工作 |
| 独立演进 | 可单独部署 / 扩缩容 / 换模型，不牵动文档系统 |
| 权限单源 | agent **不直连** per_doc 数据库，一律走 HTTP API 并**透传调用者身份**（规则 A3 / A4） |

**硬约束**：本服务不 import per_doc 的任何 Python 包；per_doc 后端也不 import 本服务。

---

## 快速开始

### 环境准备

```bash
cd per_doc/agent

# 1. 创建虚拟环境
python -m venv .venv
source .venv/Scripts/activate   # Windows Git Bash
# source .venv/bin/activate      # Linux / macOS

# 2. 安装依赖
pip install -r requirements.txt 2>/dev/null || pip install -e ".[dev]"

# 3. 准备配置
cp .env.example .env
```

### 必填配置

| 变量 | 说明 |
|---|---|
| `AGENT_SERVICE_TOKEN` | **必填**。服务间共享密钥，per_doc 侧的 `PER_DOC_AGENT_SERVICE_TOKEN` 必须一致 |

> 未配置 `AGENT_SERVICE_TOKEN` 时，服务会**拒绝一切业务请求**（fail-closed）。
> 「忘了配密钥」不应等于「放行所有人」。
>
> ⚠️ **模型配置不在这里配**（规则 A12）：`base_url` / `api_key` / `model`
> 的唯一权威源是 **per_doc 数据库**（M1 起生效，由后台管理页维护），
> agent 服务通过内部接口拉取，不再读环境变量。

### 启动

```bash
# 开发模式（热重载）
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8382 --reload

# 生产模式
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8382
```

> ⚠️ **端口**：agent 服务默认 **8382**，与 per_doc 后端的 **8281** 隔离。
> 之所以不是 8282：仓库根的 `start.sh` 在 8281 被占用时会自动顺延
> （8281–8330），后端可能落到 8282 与 agent 撞车 —— 8382 在该区间之外。
> 端口是配置项，`AGENT_SERVICE_PORT` 可覆盖。

### 验证

```bash
# 健康检查（公开端点，无需密钥）
curl http://127.0.0.1:8382/health
# → {"status":"ok","app":"per_doc-agent"}

# 受保护路由（需密钥）
curl -H "X-Agent-Token: <你的密钥>" http://127.0.0.1:8382/agent/auth-probe
# → {"status":"ok","app":"per_doc-agent"}

# 无密钥应返回 401
curl -i http://127.0.0.1:8382/agent/auth-probe
# → {"code":4010,"message":"服务间鉴权失败：共享密钥无效","detail":null}
```

---

## 目录结构

> 下方为 **M0 清理后**的实际结构。带 ★ 的是 **M3 起重建**的目录。

```text
agent/
├── pyproject.toml            # 独立依赖配置（ruff / mypy / pytest）
├── .env.example              # 配置模板
├── README.md                 # 本文件
├── app/
│   ├── main.py               # 应用入口：异常收敛 + 路由挂载 + 健康检查
│   ├── api/
│   │   ├── router.py         # 路由统一挂载点
│   │   ├── chat.py           # 业务路由（★ M3 重建：对话 / 审批）
│   │   └── schemas.py        # 接口契约（★ M3 重建）
│   ├── core/
│   │   ├── config.py         # 配置（AGENT_ 前缀）
│   │   ├── exceptions.py     # 业务异常基类
│   │   ├── auth.py           # 服务间鉴权（共享密钥）
│   │   └── logging.py        # 日志
│   ├── skills/               # AG6：SKILL.md 解析 + 渐进式加载 + 沙箱脚本执行
│   │   ├── base.py           # SkillManifest / ParsedSkill
│   │   ├── parser.py         # frontmatter 解析 + 校验
│   │   ├── loader.py         # 目录扫描 + 正文加载 + 脚本定位
│   │   ├── registry.py       # 运行时注册表 + allowed-tools 映射
│   │   ├── script_runner.py  # 脚本执行（交沙箱）
│   │   └── bootstrap.py      # 启动装配（严格模式）
│   ├── sandbox/              # AG5：本地子进程沙箱
│   │   ├── base.py           # SandboxBackend Protocol + 结果结构
│   │   ├── ast_guard.py      # ★ 保留资产：AST 白名单（纯函数）
│   │   ├── limits.py         # ★ 保留资产：资源上限（纯函数）
│   │   ├── policy.py         # 沙箱策略（★ M1：配置源改数据库）
│   │   └── subprocess_backend.py
│   ├── integrations/         # AG3：per_doc HTTP 客户端 + token 用量上报
│   └── retrieval/            # ★ M2：切片 + 向量 + RRF 混合检索
├── skills/                   # 自带 Skills 目录（本地，可直接编辑）
├── scripts/                  # 自检脚本
├── tests/
└── data/                     # 会话库（SQLite，独立于 per_doc 数据库）
```

**★ M3 起新增的目录**（v2 方案 §2.4）：

```text
app/agents/          智能体契约 + YAML 注册表
app/graph/           LangGraph 编排（Harness 四阶段）
app/llm/             档案驱动的模型工厂（不读环境变量）
app/tools/           工具契约 + 注册表（含 web / write）
app/memory/          三层记忆（HOT / WARM / COLD）
app/store/           可插拔持久化（SQLite / MongoDB）
app/observability/   可插拔追踪（本地日志 / Langfuse）
app/sandbox/         可插拔沙箱（子进程 / Docker）
```

---

## 与 per_doc 的交互

```text
前端 ──▶ per_doc 后端 :8281 ──▶ agent 服务 :8382
          （薄代理 + SSE 透传）      │
                                    ├─ 工具调用 ─▶ per_doc HTTP API
                                    │              （透传调用者 session Cookie）
                                    └─ 用量回写 ─▶ per_doc 内部通道
                                                   （写 md_logs）
```

| 方向 | 用途 | 鉴权 |
|---|---|---|
| per_doc → agent | 智能体清单 / 对话 SSE / 提交审批 | `X-Agent-Token` 共享密钥 |
| agent → per_doc（工具） | 检索文档、读取正文 | **透传调用者 session Cookie** |
| agent → per_doc（回写） | token 用量上报 | `X-Agent-Token`（内部通道密钥） |

---

## Skills

Skills 目录：`agent/skills/<skill-name>/SKILL.md`，遵循 [Agent Skills 规范](https://agentskills.io/specification)。

```text
agent/skills/kb-answer/
├── SKILL.md          # 必需：YAML frontmatter + Markdown 指令正文
├── scripts/          # 可选：Python 脚本（一律经沙箱执行）
├── references/       # 可选：参考资料
└── assets/           # 可选：模板、资源
```

`SKILL.md` frontmatter：

```yaml
---
name: kb-answer                  # 必填，≤64 字符，小写字母/数字/连字符，须与目录同名
description: 回答关于文档库内容的问题。  # 必填，≤1024 字符
allowed-tools: search_documents, get_document   # 可选，不写则不收窄工具
---
```

### 渐进式加载

| 层 | 内容 | 何时进入上下文 |
|---|---|---|
| 第一层 | `name` + `description` | **常驻** —— skill 再多也不涨上下文 |
| 第二层 | Markdown 正文 | 命中后才加载 |

> **v2 目标（M3.5）**：扩展为**三层**（目录 → 正文 → 资源），并提供运行时工具
> `list_skills` / `read_skill` / `read_skill_resource` —— 新装的 skill 无需重启即可用。

### 自检

```bash
.venv/Scripts/python -m scripts.check_skills   # skill 本身是否合规
.venv/Scripts/python -m scripts.check_per_doc   # per_doc 侧连通性
```

> `check_agents` 已随 M0 删除（它依赖已删除的 `app.agents` / `app.tools`），
> M3 重建内核后恢复。

### 脚本执行

`scripts/*.py` **一律经沙箱执行**（规则 A9），不在 agent 进程内 `exec`：

- AST 白名单校验 → 子进程隔离 → 资源上限（超时/内存/输出/进程数）
- 脚本名只接受纯文件名，且必须位于该 skill 的 `scripts/` 目录内
- 脚本用 `RESULT` 变量返回值，用 `INPUT` 变量读入参

---

## 测试

```bash
cd per_doc/agent
.venv/Scripts/python -m pytest tests -q
.venv/Scripts/python -m ruff check app tests
.venv/Scripts/python -m mypy app
```

---

## 模块进度

| # | 模块 | 状态 |
|---|---|---|
| AG0–AG13 | 原 MVP 全链路（服务骨架 / LLM 工厂 / 检索工具 / 沙箱 / Skills / 图 / kb_qa / 审批 / 代理层 / 前端页） | ❌ 已在 v2 M0 删除（设计依据留在 `../docs/modules/AGENT.md`） |
| AG14 | 清理与冻结 | ✅ M0 |
| AG15 | 模型配置中枢 | ✅ M1 |
| AG16 | 检索层（切片 + 向量 + RRF） | ✅ M2 |
| AG17 | 智能体内核（Harness + 中间件 + 记忆） | ✅ M3 |
| AG18 | Skills 管理 + 市场安装 | ✅ M3.5 |
| AG19 | `kb_qa` 智能体 | ✅ M4 |
| AG20 | `doc_curation` 智能体 | ✅ M5 |
| AG21–AG22 | 前端管理页 + 评测集 | ✅ M6 |
| AG23–AG25 | 体验收尾与资源护栏 | ✅ M7 |

进度表见 `../docs/ARCHITECTURE.md` §5.3；执行台账见 `../docs/AGENT_EXECUTION_PLAN.md`。
