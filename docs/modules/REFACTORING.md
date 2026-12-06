# per_doc 工程可靠性档案

> 本档案收录 per_doc 的工程可靠性改造记录（R 系列）：白屏修复、启动脚本清理、
> 输入回滚与卡顿、会话实例化、文档库与文档管理菜单等。
> 统计口径：`python -m scripts.count_legacy_todos`。

### R1 全量梳理与修复（2026-11-29）

**状态**：✅ 已完成（2026-11-29）　**依赖**：见进度总表

#### 背景

前后端模块开发完毕（B1–B15 / F1–F17）后，做一次整体梳理：框架逻辑成文、启动前后端实测、清理中间产物。
本轮定位并修复了 **2 个会导致前端完全不可用的问题**。

#### R1.1 白屏修复：模块顶层取 store（Pinia 未安装）

#### 现象

前端 dev server 正常启动、页面能返回 HTML，但浏览器里 `#app` 恒为空 —— **整站白屏**。

#### 根因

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

#### 修复

把「站点名异步到达后重刷标题」的监听改为**由 main.ts 在 Pinia 安装后显式安装**：

| 文件 | 改动 |
|---|---|
| `frontend/src/router/index.ts` | 移除顶层 `useAppStore()`；新增导出函数 `installSiteNameWatcher()` |
| `frontend/src/main.ts` | 在 `app.use(pinia)` 之后调用 `installSiteNameWatcher()` |

**影响面排查**：全仓扫描 `useXxxStore()` 的顶层调用，只有 `router/index.ts` 一处越界。
其余均在组件 `<script setup>`（组件实例化时 Pinia 必然已安装）或函数体内。

#### R1.2 编辑页构建失败：`EditorAttachmentDrawer.vue` 丢失 `<script setup>` 开标签

#### 现象

`npm run build` 失败：

```text
[vite:vue] src/components/EditorAttachmentDrawer.vue (30:39): Element is missing end tag.
```

#### 根因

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

**状态**：✅ 已完成（2026-11-30）　**依赖**：见进度总表

#### 背景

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

**状态**：✅ 已完成（2026-11-30）　**依赖**：见进度总表

#### 背景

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

#### 遗留待办

- `start.sh` 的 Linux / macOS 分支（`pid_on_port` 走 `ss` / `lsof`）**未实机验证** → **保留**（Windows 为主用平台；如需 Linux 支持，后续在 Linux 环境补一次端到端验证）。
- `ss -ltnp` 的输出解析依赖 `pid=` 字段格式，在部分发行版上 `ss` 需要 root 才能看到 `pid=` → 非 root 时反查会失败并静默跳过（端口校验会报出残留 PID，不会误判为已释放）→ **保留**。

---

### R4 启动必重新登录 + 内容全站登录可见（2026-11-30）

**状态**：✅ 已完成（2026-11-30）　**依赖**：见进度总表

#### 背景

用户反馈：通过 `start.sh` 启动后，因为浏览器里存着上次的会话 Cookie，
**直接就进站了**，没有登录界面。要求「每次启动后必须显示登录界面」。

进一步确认需求为**方案 B**：
「每次重启服务后必须重新登录，且首页也必须登录才能进（游客完全不能浏览公开库）」。

#### 问题定位

「重启后仍登录」的根因是**会话 Cookie 的有效期（7 天）远长于服务进程的生命周期**。
Cookie 本身签名有效，浏览器每次都自动带上，服务端自然认得出「这是上次那个登录用户」。

单纯「把有效期调短」不可行 —— 有效期还承担着「记住我」的语义，
调短会连带破坏正常使用的免登录体验。

#### 解决思路：把「进程实例」引入会话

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

#### 遗留待办

- 强制登录下的多用户隔离尚未实现 —— 当前所有登录用户看到**同一套**文档库与内容，
  仅管理员/普通用户在**后台管理入口**上有区别 → **保留**（属需求明确暂不优化的范围；
  若后续要做数据隔离，建议独立立项为「空间成员 / 可见性矩阵」模块，不在 B 系列内塞）
- `PER_DOC_SESSION_INSTANCE_ID` 在多实例部署下的推荐配置（所有实例用同一个值）
  尚未写进部署文档 → **保留**（部署阶段统一补）

---

### R5 文档库编辑与文档改名（2026-11-30）

**状态**：✅ 已完成（2026-11-30）　**依赖**：见进度总表

#### 背景

per_doc 的内容管理能力此前缺两块闭环：

1. **文档库建好后改不了** —— `space_service.update_space` 要求「必须是创建者本人」，
   而后台删除走 `require_owner=False`（管理员可删任意库）。
   两者口径不一致，导致管理员能删掉别人的库，却改不了它的名字。
2. **文档树上的节点改不了名** —— 改名只能走 `PUT /documents/{id}`，
   而该接口带乐观锁，必须携带 `version`。
   改名入口在文档树上，树上的 `version` 可能已过期（例如该文档正被另一个会话编辑），
   用户会遇到「明明只是想改个名字，却被 409 拒绝」。

#### 设计要点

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

#### 关键决策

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

#### 验证结果

| 项 | 结果 |
|---|---|
| 后端全量测试 | ✅ 1103 条通过（含新增 11 条） |
| 后端 `ruff check app tests` | ✅ 通过 |
| 前端 `type-check` / `lint` | ✅ 通过 |

#### 实现与设计的偏差

1. **删除接口仍要求「创建者本人」**（`space_service.delete_space` 默认 `require_owner=True`），
   后台删除走 `require_owner=False`。
   本次只统一了「编辑」侧 —— 删除的口径是「谁建的谁删，后台可删任意」，
   属于有意保留的分层，未纳入本次改动范围。
2. **`SpaceEditDialog` 未提供「删除」按钮**：删除放在卡片菜单与后台表格里，
   对话框只管编辑 —— 把「改」和「删」放一起容易误触删除。

#### 遗留待办

- 文档库删除的口径是否也要统一为「管理员可删任意库」→ **保留**（当前后台路径已覆盖该场景）
- 「导出整库」在后台文档库 Tab 里没有入口（仅首页卡片有）→ **保留**（后台面向管理操作，不面向内容消费）

---

### R6 文档库 / 文档管理菜单（2026-12-01）

**状态**：✅ 已完成（2026-12-01）　**依赖**：见进度总表

#### 背景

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

#### 设计要点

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

#### 关键决策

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

#### 验证结果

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

#### 实现与设计的偏差

1. **「重命名」仍用行内编辑而非弹窗**：与 R5 决策一致（新建与删除都用弹窗时用户分不清改哪篇）。
2. **文档库「重命名」未做独立的行内编辑**：文档库改名走 `SpaceEditDialog` 弹窗 ——
   文档库是页面级对象，弹窗里能同时改描述 / 分组 / 封面 / 可见性，行内编辑表达不了。

#### 遗留待办

- 文档库的「快速重命名」（只改名字不动其他）→ **保留**（`SpaceEditDialog` 已覆盖，单独加一行内编辑收益有限）
- 移动端长按菜单 → **不需要**（改成常驻的 `⋯` 按钮后，触屏直接点即可）
- 后台文档库 Tab 补「导出整库」→ **保留**（后台面向管理操作）

---
