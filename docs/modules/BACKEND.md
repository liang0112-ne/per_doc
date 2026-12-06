# per_doc 后端模块档案

> 本档案收录 per_doc 后端各模块（B 系列）的完成记录、关键决策与遗留条目。
> 当前系统状态见 `docs/ARCHITECTURE.md`；查历史决策请同时参考 `docs/history/ARCHITECTURE-2026-12.md`。
> 统计口径：`python -m scripts.count_legacy_todos`。

### B1 基础设施（2026-11-24）

**状态**：✅ 已完成（2026-11-24）　**依赖**：无

#### 设计要点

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

#### 实现与设计的偏差

1. **存量密码算法与初始设计描述不符**：实际存量哈希并非 MD5，而是自定义的 SHA-512/SHA-256/SHA-224 三段拉伸方案，格式为 `salt_secret$interation$hash$salt`。已按真实实现移植到 `app/core/legacy_password.py`，供 B4 首登升级 Argon2id 使用；MD5 兼容代码已删除。
2. **`app/db/fts.py` 未创建**：目录设计含 `db/fts.py`，但 FTS5 同步触发器依赖 `md_documents` 表结构（属 B2），按「不夹带其他模块功能」原则推迟到 B10。
3. **Python 版本**：本机可用解释器为 3.10.9（未装 3.12），代码按 3.12 语法规范编写并兼容 3.10 运行；`pyproject.toml` 仍声明 `requires-python = ">=3.12"`。
4. **`current_user` 依赖未实现**：`app/core/deps.py` 仅预留装配位置，`current_user` / `current_user_optional` 依赖 `app.models.Member`，属 B4 产物。

#### 遗留待办

- B2：`models/` 7 张表 + Alembic 初始迁移，`create_all` 需替换为 `alembic upgrade head` → **已在 B2 完成**（`scripts/init_db.py` 走 `alembic upgrade head`）
- B4：登录失败锁定器接入 `auth_service`，存量密码首登升级 Argon2id → **已在 B4 完成**（`LoginAttemptLimiter` 已接入登录流程，`core/legacy_password.py` 处理存量哈希并在首登时升级为 Argon2id）
- B4：`current_user` / `current_user_optional` 依赖实现 → **已在 B4 完成**
- 部署：`PER_DOC_SECRET_KEY` 必须替换为随机长字符串 → **已加代码兜底**（2026-11-29 §5.4 C-1：`app/core/config.py` 的 `warn_insecure_defaults()` 在启动时检测占位值并打告警日志；部署方仍须替换，代码只能提醒不能代劳）

### B2 数据层（2026-11-24）

**状态**：✅ 已完成（2026-11-24）　**依赖**：B1

#### 设计要点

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

#### 关键决策

1. **表名走 `table_name()` 工厂**：模型层不写死 `md_` 字面量，改 `db_prefix` 即整体切换，测试中已加断言守护。
2. **所有列带 `server_default`**：裸 SQL 插入也能落默认值，不依赖 ORM 层 Python 侧 `default=`。
3. **外键级联策略**：`md_document_history.document_id` 与 `md_attachments.document_id` 用 `ondelete="CASCADE"`；`md_documents.space_id` 不级联（避免误删整库文档），删除逻辑由 B7 service 显式控制。
4. **`md_spaces` 不设 `doc_count` 缓存字段**：改为实时统计，避免缓存与实际不一致。
5. **`md_options` 用 `option_key/option_value`**：原 `option_name/option_value/option_title/remark` 精简为 KV 形态。

#### 实现与设计的偏差

1. **表名与初始设计不一致**：初版沿用存量系统的 `md_books` / `md_attachment` 表名，per_doc 采用语义化新名 `md_spaces` / `md_attachments`，存量迁移时在 B14 做字段映射。
2. **迁移目录位置**：初版写 `backend/migrations/`，本文档 §7 写 `backend/app/migrations/`。按 ARCHITECTURE §7（唯一事实来源）落在 `app/migrations/`，`alembic.ini` 的 `script_location` 已同步。
3. **`alembic.ini` 内容精简**：连接串不再硬编码，改由 `app/migrations/env.py` 从 `settings` 注入；同时因 Windows 默认 GBK 编码无法解析中文注释，`alembic.ini` 注释改为英文。
4. **配置与 engine 改为惰性解析**（B1 遗留项一并修复）：`settings` 改为 `_SettingsProxy` 惰性代理，`engine` / `SessionLocal` 改为惰性构建。原因是模块导入期固定配置导致测试改环境变量不生效，测试曾误写开发库。现已用 `conftest.py` 的 autouse 夹具隔离，验证测试运行后不再产生 `data/` 目录。
5. **`db/fts.py` 仍未创建**：等 B10。
6. **`md_options` 未建索引**：`option_key` 已 unique，查询走唯一索引，无需额外索引。

#### 遗留待办

- B3：`plugins/base.py` + `plugins/registry.py` 骨架 → **已在 B3 完成**
- B7：文档删除时需在 service 层显式递归清理子节点与历史版本（当前依赖数据库级联仅覆盖直接子表） → **已在 B7 完成**（`tree_service.collect_descendant_ids` 递归收集并统一删除）
- B10：FTS5 虚表与同步触发器（`db/fts.py`） → **已在 B10 完成**
- ~~B14：存量迁移脚本需做 `md_books` → `md_spaces`、`md_attachment` → `md_attachments` 的表名与字段映射~~ → **已在 B14 完成**
- 部署：生产环境应执行 `alembic upgrade head`，禁止使用 `create_all()` → **已在代码层收口**（2026-11-29 §5.4 C-2：删除 `app/db/session.py` 里作用于生产 engine 的 `create_all()` / `drop_all()`，改为 `create_all_for_test(engine)`；传入配置指向的 engine 时直接抛 `RuntimeError`，误用不再静默生效）

### B3 插件骨架（2026-11-24）

**状态**：✅ 已完成（2026-11-24）　**依赖**：B1

#### 设计要点

| 文件 | 职责 |
|---|---|
| `app/plugins/base.py` | 7 个 Protocol + `PluginMeta`，唯一契约来源 |
| `app/plugins/registry.py` | 7 个插槽的注册/查询函数，`registry_snapshot()` 自检视图 |
| `app/plugins/__init__.py` | `register_all()` 唯一注册入口 |
| `app/plugins/{parser,indexer,agent,tool,renderer,exporter,storage}/__init__.py` | 7 个插槽目录，声明实现约定 |
| `app/main.py` | 启动时调用 `register_all()`；新增 `GET /api/plugins` |
| `tests/test_plugins.py` | 53 条：Protocol 契约、鸭子类型、注册表读写、无空壳、无反向 import |

#### Protocol 契约

| Protocol | 必须实现的方法 |
|---|---|
| `DocumentParser` | `meta` / `supported_extensions()` / `parse()` |
| `VectorIndexer` | `meta` / `index()` / `remove()` / `search()` |
| `DocumentAgent` | `meta` / `chat()` |
| `AgentTool` | `meta` / `name()` / `parameters()` / `execute()` |
| `MarkdownRenderer` | `meta` / `render()` |
| `DocumentExporter` | `meta` / `supported_formats()` / `export()` |
| `StorageBackend` | `meta` / `save()` / `read()` / `delete()` / `exists()` |

#### 关键决策

1. **严格按规则 §13.6 只留接口**：未实现的插槽不写任何空壳类，`base.py` 内除 7 个 Protocol 与 `PluginMeta` 外无具体类（测试用例 `test_no_builtin_plugin_classes` 守护）。
2. **注册表提供按能力查询的便捷函数**：`get_parser_by_extension()` / `get_exporter_by_format()` / `get_default_renderer()` / `get_default_storage()`，让 service 侧不必知道插件名约定。
3. **实例化失败不冒泡**：`_instantiate()` 捕获构造异常并记日志返回 `None`，避免坏插件导致整个应用启动失败。
4. **`PluginMeta` 用 frozen dataclass**：插件元信息不可变，防止运行时被篡改影响调度。
5. **`register_all()` 目前是空实现**：这是**唯一注册入口**，各插件实现落位后在此逐个注册，保证「新增插件时主流程零改动」。

#### 实现与设计的偏差

1. **§4.1 插槽状态表修正**：原表把渲染器 / 导出器 / 存储后端标为「✅ 基础实现」，但代码中并不存在这些实现。已按实际进度改为「⬜ 仅接口」并标注落位模块（B8 / B12 / B11）。
2. **`PluginMeta` 增加 `capabilities` 字段**：原设计只有 name / version / description，扩展一个能力标签元组，便于后续按能力筛选插件（如「支持 OCR 的解析器」）。
3. **新增 `GET /api/plugins` 接口**：设计文档未提及，但后台管理页（B13）需要展示插件状态；该接口只读，不影响核心流程。

#### 遗留待办

- B8：实现 `MarkdownRenderer`（markdown-it-py），在 `register_all()` 注册 → **已在 B8 完成**
- ~~B11：实现 `StorageBackend`（本地文件系统），文件名随机化防路径穿越~~ → **已在 B11 完成**
- B12：实现 `DocumentExporter`（PDF） → **已在 B12 完成**
- B3 后续：解析器 / 索引器 / 智能体 / 工具按需实现，每个实现单独成模块并配单测 → **保留**：这三类插槽目前无实际使用方，属「按需扩展」的设计预留，非遗留缺口

### B4 认证模块（2026-11-24）

**状态**：✅ 已完成（2026-11-24）　**依赖**：B1,B2

#### 设计要点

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

#### 接口清单

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| POST | `/api/auth/login` | 登录，写入会话 Cookie，返回用户与 CSRF Token | 公开 |
| POST | `/api/auth/logout` | 登出，清除会话 Cookie | 会话有效时需 CSRF |
| GET | `/api/auth/me` | 当前登录用户信息 | 登录 |
| POST | `/api/auth/register` | 注册（受 `allow_register` 控制） | CSRF |
| PUT | `/api/auth/password` | 修改当前用户密码 | 登录 + CSRF |
| GET | `/api/auth/csrf` | 下发 CSRF Token | 公开 |

#### 关键决策

1. **会话负载自带 CSRF Token**：`{"member_id", "csrf_token", "login_at"}` 一并签名进 Cookie，写操作只需回传请求头中的 Token，比服务端存储更简单且天然随会话失效。
2. **CSRF Token 存会话而非独立 Cookie**：避免「双提交 Cookie」需要前端额外维护第二个 Cookie 的复杂度；前端从 `/api/auth/csrf` 取一次并缓存即可。
3. **`require_csrf` 与 `require_csrf_if_present` 分离**：登出必须幂等（会话已失效也应放行），但会话有效时仍要校验 CSRF，防止被跨站请求强制登出。
4. **账号不存在与密码错误返回同一提示**：不暴露账号是否注册，降低账号枚举风险。
5. **存量密码升级在「校验通过的那一刻」完成**：哈希不可逆，明文只在认证成功的那一次调用中可得，由 `authenticate` 透传给 `_upgrade_password_hash`，不落库、不入日志。
6. **账号格式在 Pydantic 层就拒绝**：`LoginRequest` / `RegisterRequest` 的 `field_validator` 直接拦下非法账号，避免无谓的数据库查询。
7. **`core/identity.py` 独立成文件**：账号 / 邮箱 / 密码规则被 schema 与 service 同时使用，抽出来避免正则散落（规则：公共逻辑只维护一份）。
8. **时间戳统一由数据库 `func.now()` 产生**：`last_login_time` 用 `update().values(func.now())` 而非 Python 侧 `datetime.now()`，避免与 `create_time` 的时区口径不一致。

#### 实现与设计的偏差

1. **接口路径去掉了「找回密码」**：初版接口清单列了 `POST /api/auth/password/reset` 与 `/reset/confirm`，但项目边界未包含邮件找回，且规则禁止引入 SMTP 相关功能。本模块未实现，B4 状态标 ✅ 时在此显式声明为「有意不做」，后续如需支持应作为独立模块立项。
2. **注册要求 CSRF Token**：方案未明确注册接口的 CSRF 要求。本实现要求前端先调 `/api/auth/csrf` 取 Token，理由是注册会创建账号，属于写操作，不应可被跨站触发。
3. **登出接口在会话有效时也要求 CSRF**：方案未细化。此举是为了防止「跨站强制登出」，代价是前端登出前必须确保已缓存 Token。
4. **`session_max_age` 与 `remember` 的关系**：方案只说 7 天有效期，未提「记住我」。本实现中 `remember=False` 写会话 Cookie（浏览器关闭即失效），`remember=True` 写持久化 Cookie（7 天）。
5. **`/api/auth/me` 返回 `MemberOut` 而非包裹对象**：方案登录接口写的是 `{ user: {...} }`，故登录响应沿用 `LoginResponse` 包裹；`/me` 单资源直接返回对象，与「成功直接返回数据对象」的通用约定一致。

#### 遗留待办

- B5：`/api/spaces` 列表需区分「登录用户全部 + 公开库」，可直接复用 `current_user_optional` → **已在 B5 完成**
- B7：文档删除时需在 service 层显式递归清理子节点与历史版本 → **已在 B7 完成**
- B13：后台管理页需要用户列表、启用/禁用、重置密码接口，届时在 `api/admin.py` 复用 `auth_service` 的密码哈希能力 → **已在 B13 完成**
- 部署：`PER_DOC_SECRET_KEY` 必须替换为随机长字符串（→ **已加代码兜底**，见 §5.4 C-1）；`PER_DOC_SESSION_COOKIE_SECURE=true` 仅在 HTTPS 下开启
- 部署：`PER_DOC_ALLOW_REGISTER=false` 可关闭公开注册

### B5 文档库模块（2026-11-24）

**状态**：✅ 已完成（2026-11-24）　**依赖**：B2,B4

#### 设计要点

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

#### 接口清单

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| GET | `/api/spaces` | 文档库列表（支持 `group_name` / `keyword` 过滤） | 公开（按可见性过滤） |
| POST | `/api/spaces` | 创建文档库 | 登录 + CSRF |
| GET | `/api/spaces/{key}` | 文档库详情 | 公开（私有库需授权） |
| PUT | `/api/spaces/{key}` | 更新文档库 | 创建者 + CSRF |
| DELETE | `/api/spaces/{key}` | 删除文档库（含全部文档） | 创建者 + CSRF |
| GET | `/api/spaces/{key}/access` | 查询访问授权状态 | 公开 |
| POST | `/api/spaces/{key}/access` | 提交访问密码 | 公开 |

#### 关键决策

1. **建库时自动创建根节点 + 空白文档**：建库时插入一篇名为「空白文档」的根节点，后续文档挂在根节点下，保证每个库一上来就有可编辑的入口。
2. **`identify` 未填时从名称自动推导**：`suggest_identify()` 把名称转成小写短横线形式；纯中文名无法转出 ASCII 前缀，退化为「前缀 + 随机后缀」保证唯一。
3. **访问密码用独立 Cookie + 独立 salt**：私有库的授权写在 `per_doc_access` Cookie 里，用 `per_doc.access` salt 签名，与会话令牌（`per_doc.session` salt）互不可冒用；一个 Cookie 记录已授权的多个库 id，避免每个库各发一个 Cookie。
4. **私有库切换状态时的密码策略**：公开 → 私有必须提供密码；私有 → 公开会**清除**已存的密码哈希，避免残留凭据。
5. **公开库忽略访问密码**：创建公开库时即使传了 `access_password` 也不落库，避免留下「公开库其实有密码」的困惑状态。
6. **登录态校验前置到查库之前**：`PUT` / `DELETE` 先校验登录再查文档库，否则未登录者可通过 404 / 403 的差异探测文档库是否存在。
7. **`doc_count` 实时统计**：按 B2 决策不设缓存字段，列表每次实时 `count`，保证与实际一致。
8. **删除时显式清理文档**：`md_documents.space_id` 按 B2 决策不级联，`delete_space` 显式 `DELETE` 文档；历史版本与附件在表上已配 `ondelete="CASCADE"`，随文档一并清理。

#### 实现与设计的偏差

1. **`GET /api/spaces/{key}/tree` 未在本模块实现**：该接口属于 B6 文档树模块，按「不夹带其他模块功能」原则推迟。B5 只负责库本身的 CRUD。
2. **未实现「复制文档库」**：递归复制文档与附件的能力初版未列入接口清单，故本模块不做。
3. **未实现「导入 zip / docx 文档库」**：涉及 zip / docx 解析依赖，初版未列入接口清单，留待后续按需立项。
4. **删除权限收紧为「仅创建者」**：初版只写「登录用户可读写全部文档库」，未区分创建者。本实现收紧为仅创建者可改删，理由是 per_doc 没有团队协作，删除是不可逆操作，应保守。若需放开为「任意登录用户可删」，改 `space_service._require_owner` 一处即可。
5. **列表接口新增 `group_name` / `keyword` 查询参数**：方案只写了「文档库列表（登录用户全部 + 公开库）」，未定义过滤参数。原型页有「分类分组」区块，故补上这两个过滤维度。
6. **`SpaceOut` 新增 `is_owner` 字段**：前端需要区分「我的库」与「他人公开库」以决定是否显示编辑入口，该字段由后端计算而非前端比对。

#### 遗留待办

- B6：实现 `GET /api/spaces/{key}/tree`，复用 B5 的 `require_space` 与可见性判定 → **已在 B6 完成**
- B7：文档删除时需在 service 层显式递归清理子节点与历史版本 → **已在 B7 完成**
- B11：附件存储目录按 `space.identify` 分目录（`uploads/{identify}` 约定），B11 实现 `StorageBackend` 时对齐 → **已在 B11 完成**（落盘路径为 `uploads/{identify}/{随机名}.{ext}`）
- B13：后台管理页的文档库列表与删除操作可复用本模块的 service → **已在 B13 完成**（`api/admin.py` 复用 `space_service`）
- 部署：`PER_DOC_ACCESS_COOKIE_NAME` 可自定义访问凭据 Cookie 名（默认 `per_doc_access`）

### B6 文档树模块（2026-11-24）

**状态**：✅ 已完成（2026-11-24）　**依赖**：B5

#### 设计要点

| 文件 | 职责 |
|---|---|
| `app/services/tree_service.py` | 树构建、排序值分配、同级重排、节点移动与环校验 |
| `app/schemas/tree.py` | `TreeNodeOut` / `TreeSpaceOut` / `SpaceTreeOut` 数据契约 |
| `app/api/tree.py` | `GET /api/spaces/{key}/tree` 接口 |
| `app/api/router.py` | 挂载 `tree.router` |
| `tests/test_tree_service.py` | 25 条：树构建、排序分配、节点移动 |
| `tests/test_tree_api.py` | 7 条：接口契约与权限 |

#### 接口清单

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| GET | `/api/spaces/{key}/tree` | 读取文档树（递归结构） | 公开（私有库需授权） |

#### 关键决策

1. **服务端拼树，不返回扁平列表**：常见做法是返回扁平节点列表交给前端树组件自行拼装，per_doc 直接在 `build_tree` 中按 `parent_id` 递归嵌套，前端只负责渲染与拖拽，减少前端拼树逻辑与不一致风险。
2. **一次查询拉全量节点**：先 `list_documents` 拉取该库全部节点并建立 `document_id → 节点` 索引，再统一挂载父子关系，避免 N+1 查询。
3. **脏数据降级而非丢弃**：父节点不存在的节点降级为顶层节点，保证「孤儿节点」不会连带丢失其子树之外的同级数据；`is_dir` 由是否有子节点推导，不依赖 `is_open`。
4. **排序值取同级最大值 + 1**：初版取「同级已有节点数 + 1」，在同级 `order_sort` 被外部批量改写后可能产生重复值；本模块改为取 `max(order_sort) + 1`，保证唯一。
5. **移动时先重排旧父级再改父级**：必须先按旧父级重排（排除正在移动的节点）再修改 `parent_id`，否则同一 Session 内查询条件会因父级已变更而漏掉旧父级下的其它节点，导致排序值错乱（已在自测中捕获并修复）。
6. **环校验沿 `parent_id` 向上回溯**：禁止把节点挂到自身、自身子节点或更深后代之下，并带环检测防止脏数据导致的死循环。
7. **service 层返回内部 dataclass 而非 Pydantic schema**：service 不产出响应契约，`TreeNode` → `TreeNodeOut` 的转换在 api 层完成，保持「api 组装响应」的分层约定。

#### 实现与设计的偏差

1. **节点移动的 HTTP 接口推迟到 B7**：初版把 `POST /api/spaces/{key}/documents/{id}/move` 列在文档路由下，属 B7 范围。本模块只交付 `GET .../tree`，但把移动与排序维护的完整逻辑（`move_document` / `reorder_siblings` / `validate_move`）实现在 `tree_service` 中并配齐单测，B7 直接调用即可，不重复实现。
2. **未实现 `is_open` 的语义改写**：`is_open` 取 0 收起 / 1 展开 / 2 空目录。本模块按原值透传给前端，不在读取路径上推断展开状态——展开状态是用户偏好，应由显式写操作（B7）变更，读路径隐式改写会导致「读一次就展开」的意外行为。
3. **未实现 `DocumentTree` 的 `state` / `a_attr` 字段**：这两个字段服务于前端树组件的选中态与展开态，per_doc 前端用 Vue 组件自行管理选中态，无需服务端下发。
4. **`total` 字段为新增**：初版接口示例没有总数，但前端分页与空状态判断需要文档总数，故在响应中补上（实时统计，与 B5 的 `doc_count` 口径一致）。

#### 遗留待办

- ~~B7：`POST /api/spaces/{key}/documents/{id}/move` 接口需调用 `tree_service.move_document`，写操作要加 CSRF 校验~~ → **已在 B7 完成**
- ~~B7：新建文档时用 `tree_service.next_order_sort` 分配 `order_sort`，不要另写一套计数逻辑~~ → **已在 B7 完成**
- ~~B7：文档删除时需在 service 层显式递归清理子节点与历史版本，并调用 `reorder_siblings` 消除旧父级下的排序空洞~~ → **已在 B7 完成**
- ~~B7：`is_open` 的展开/收起需要独立的写接口（当前无入口）~~ → **已在 B7 完成（`POST .../open`）**
- B8：渲染模块落地后，`Document.content` 的 HTML 内容不影响树结构，本模块无需改动 → **已在 B8 完成**（内容不参与树结构计算）

### B7 文档模块（2026-11-24）

**状态**：✅ 已完成（2026-11-24）　**依赖**：B6,B3

#### 设计要点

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

#### 接口清单

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| POST | `/api/spaces/{key}/documents` | 新建文档节点 | 登录 + CSRF |
| GET | `/api/spaces/{key}/documents` | 文档列表（可按 `parent_id` 过滤） | 公开（私有库需授权） |
| GET | `/api/spaces/{key}/documents/{id}` | 文档详情（含 Markdown 源码） | 公开（私有库需授权） |
| PUT | `/api/spaces/{key}/documents/{id}` | 更新文档内容/名称（乐观锁） | 登录 + CSRF |
| DELETE | `/api/spaces/{key}/documents/{id}` | 删除文档（含全部子节点） | 登录 + CSRF |
| POST | `/api/spaces/{key}/documents/{id}/move` | 移动 / 调整排序 | 登录 + CSRF |
| POST | `/api/spaces/{key}/documents/{id}/open` | 设置展开状态（0/1/2） | 登录 + CSRF |

#### 关键决策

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

#### 实现与设计的偏差

1. **顶层文档默认挂在「库根节点之下」而非 `parent_id = 0`**：B5 建库时会自动创建一个 `identify = "root"` 的顶层节点作为挂载点，方案示例中 `POST .../documents` 的 `parent_id` 为 `1`（即根节点 id）。若把 `parent_id = 0` 直接落库，新文档会与根节点成为兄弟，导致树结构出现两个顶层。本模块因此把 `parent_id = 0` 解释为「挂到库根节点之下」，与方案示例的实际语义一致。移动接口的 `parent_id = 0` 同理。
2. **未实现 `POST .../publish`（重新渲染并发布）**：该接口依赖 Markdown → HTML 渲染能力，属 B8 渲染模块范围，按「不夹带其他模块功能」原则推迟。
3. **未实现历史版本相关接口**（`/history`、`/history/{hid}`、`/restore`、`/compare`）：属 B9 历史版本模块。本模块只在删除文档时随 `ondelete="CASCADE"` 清理历史记录，不提供版本读写接口。
4. **`DELETE` 返回对象而非纯布尔**：初版接口清单只写「删除文档」。本实现返回 `{"success": true, "removed": N}`，`removed` 为本次删除的节点总数（含后代），便于前端提示「已删除 N 个节点」。
5. **`PUT` 的 `version` 为必填而非可选**：方案示例中 `version` 出现在请求体，但未明确必填性。本实现强制必填（`ge=1`），缺失直接 422。这是乐观锁生效的前提，若允许省略则退化为「后写覆盖先写」。
6. **新增 `POST .../open` 接口**：初版接口清单没有展开/收起的入口，B6 的遗留待办中已标注「需要独立的写接口」。本模块补上，取值限定 0/1/2。
7. **新增 `GET .../documents` 列表接口**：初版只列了单文档的 CRUD，没有列表接口。树接口虽能返回全部节点，但那是递归结构；编辑器的「同级列表」「最近文档」等场景需要扁平列表，故补上，并支持 `parent_id` 过滤。
8. **标识冲突提示为 409 而非 400**：文档标识在同一库内重复属资源冲突，按 `ConflictError` 的语义返回 409。

#### 遗留待办

- ~~B8：渲染模块落地后，`update_document` 中清空 `content` 的逻辑需改为「调用 registry 取得渲染器并重新渲染」，`POST .../publish` 接口在此基础上实现~~ → **已在 B8 完成**
- ~~B9：历史版本写入（每次保存快照）尚未实现，本模块的 `update_document` 尚未写 `md_document_history`，接入 B9 时需在此处补写快照~~ → **已在 B9 完成**
- ~~B9：`space.history_count`（每文档保留的历史版本数）需在 B9 落库时做裁剪~~ → **已在 B9 完成**
- B10：搜索模块的 FTS 同步触发器依赖 `md_documents.markdown`，本模块只维护 `markdown` 字段本身，无需改动 → **已在 B10 完成**
- B11：附件挂到文档下时用 `md_attachments.document_id` 外键级联，删除文档时附件随之清理 → **已在 B11 完成**（B11 额外处理了物理文件清理与库级附件的显式删除）
- 前端：编辑页保存需提交 `version`，收到 409 时弹「内容已被其他会话修改」提示框（F12） → **已在 F12 完成**
- 前端：拖拽排序需调用 `POST .../move` 接口（F8） → **已在 F8 完成**

### B8 渲染模块（2026-11-25）

**状态**：✅ 已完成（2026-11-25）　**依赖**：B3

#### 设计要点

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

#### 接口清单

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| POST | `/api/render/preview` | Markdown 预览渲染，返回 HTML 与目录 | 公开（纯计算，不落库） |
| POST | `/api/spaces/{key}/documents/{id}/publish` | 重新渲染并发布文档 | 登录 + CSRF |

#### 关键决策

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

#### 实现与设计的偏差

1. **未引入 `mdit-py-plugins` 的 `toc` 插件**：方案未指定具体插件，且 `markdown-it-py` 的 `plugins.toc` 在部分版本中不随包分发。目录改由 `anchors_plugin` 生成的 token `id` 自行推导，规则与正文锚点严格一致，且不引入额外依赖。
2. **未做「原项目 20 篇文档 golden test」**：方案 §风险表要求用存量导出的 20 篇文档做一致性比对，但存量数据尚未迁出（B14 迁移脚本未启动），当前以 2 篇自建样例（接口文档 / 常用命令）建立基准。B14 迁移后需补齐 20 篇真实文档的基准文件 → **待办已转入 B14 遗留待办**（迁移已完成，基准文件待补）
3. **渲染结果与原项目（blackfriday）不保证逐字节一致**：原项目用 blackfriday，per_doc 用 markdown-it，HTML 结构、标题 id 生成规则、任务列表样式均有差异。这是刻意选择 —— markdown-it 的 CommonMark 兼容性与插件生态更好；阅读页的样式由前端统一，不依赖具体 HTML 结构。
4. **新增 `POST /api/render/preview` 接口**：方案接口清单只有 `POST .../publish`。编辑页「实时预览」需要服务端渲染以保证与阅读页样式一致（方案 §7.6 要求「预览栏实时渲染，与阅读页样式完全一致」），故补一个不落库的预览接口。
5. **`publish` 接口挂在文档路由而非独立渲染路由**：方案接口清单把它列在 `/api/spaces/{key}/documents/{id}/publish` 下，本实现遵循该路径；预览接口因不属文档域，单列 `/api/render/preview`。
6. **`content` 字段的写入时机提前到创建时**：B7 时 `create_document` 把 `content` 置空、依赖后续发布；B8 落地后创建即渲染，读者打开文档无需等待发布。

#### 遗留待办

- ~~B9：`update_document` 仍未写 `md_document_history` 快照，接入 B9 时需在此处补写；快照中的 `content` 可直接复用本次渲染结果~~ → **已在 B9 完成**
- B10：搜索模块的 FTS 触发器依赖 `md_documents.markdown`，渲染不影响该字段，无需改动 → **已在 B10 完成**
- B12：导出模块（PDF）可复用本模块的渲染器插件产出 HTML 作为中间产物，避免重复实现一套 Markdown → HTML → **已在 B12 完成**（`export_service` 复用 registry 中的渲染器插件）
- ~~B14：存量迁移后补齐 20 篇真实文档的 golden 基准文件~~ → **待办已转入 B14 遗留待办**（迁移已完成，基准文件待补）→ **已在 §5.4 A-8 完成**（`scripts/generate_golden.py` 从存量库导出 60 篇真实文档生成 golden 基准，`tests/test_legacy_golden.py` / `tests/test_legacy_retrieval.py` 做回归）
- 前端（F9）：`MarkdownViewer.vue` 直接渲染 `content` 字段的 HTML；`.math.inline` / `.math.block` 需接 KaTeX 自动渲染；`.per-doc-code` 需套用高亮主题样式 → **已在 F9 落地，但方案不同**（前端从 `markdown` 源码自行渲染，不复用后端 `content`，理由见 F9 完成记录）
- 前端（F10）：阅读页右侧目录用 `render_toc` 的结果渲染，滚动定位依赖正文标题的 `id` → **已在 F10 落地，但方案不同**（目录由前端渲染过程顺带收集，与正文 `id` 天然一致；后端 `render_toc` 仅供 PDF 导出使用）
- 部署：`markdown-it-py` / `mdit-py-plugins` / `pygments` 为新增生产依赖，已写入 `requirements.txt`

### B9 历史版本模块（2026-11-25）

**状态**：✅ 已完成（2026-11-25）　**依赖**：B7

#### 设计要点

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

#### 接口清单

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| GET | `/api/spaces/{key}/documents/{id}/history` | 历史版本列表（分页） | 公开（私有库需授权） |
| GET | `/api/spaces/{key}/documents/{id}/history/{hid}` | 历史版本详情 | 公开（私有库需授权） |
| POST | `/api/spaces/{key}/documents/{id}/history/{hid}/restore` | 恢复历史版本 | 登录 + CSRF |
| DELETE | `/api/spaces/{key}/documents/{id}/history/{hid}` | 删除历史版本 | 登录 + CSRF |
| GET | `/api/spaces/{key}/documents/{id}/compare/{hid}` | 版本对比（diff） | 公开（私有库需授权） |

#### 关键决策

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

#### 实现与设计的偏差

1. **接口路径与方案清单完全一致**：方案的 5 个路径（`.../history`、`.../history/{hid}`、`.../history/{hid}/restore`、`DELETE .../history/{hid}`、`.../compare/{hid}`）逐字落地，未做改写；`compare` 未挂在 `history/` 子路径下，与原方案保持一致。
2. **未实现「文档版本历史」开关**：存量实现用 `ENABLE_DOCUMENT_HISTORY` 选项全局控制是否记录历史，本实现默认始终记录。理由是 per_doc 的 `md_spaces.history_count = 0` 已能表达「不限条数」，再叠一个全局开关只会增加配置复杂度；若需要「完全关闭记录」，可在 `history_service.write_snapshot` 开头加一个配置判断。
3. **未实现历史分页的前端排序开关**：固定按 `history_id` 倒序（最新在前），不支持按修改人 / 时间排序。
4. **对比接口固定「历史版本 vs 当前内容」**：不支持任意两个历史版本互相比。存量实现也不支持，方案未要求。
5. **恢复时一并恢复 `document_name` 与 `is_open`**：存量实现只恢复 `markdown` / `content` / `is_open`，不恢复名称；本实现把名称也纳入恢复范围，因为快照里存了名称，且「恢复到某个版本」在用户认知上应包含标题。
6. **`restore` 接口返回 `DocumentOut` 而非 `HistoryOut`**：恢复动作的产出是「恢复后的文档」，前端需要新的 `version` 继续编辑，返回文档对象比返回快照更直接。
7. **历史版本详情返回快照的 `content`（渲染 HTML）**：快照创建时文档已有渲染结果，直接落库复用，无需恢复时重新渲染。若渲染规则升级，历史快照的 HTML 仍是旧样式，属已知取舍（存量实现同样如此）。
8. **恢复时重新渲染而非复用快照的 HTML**：文档的 `content` 在恢复后走一遍当前渲染规则，保证阅读页的 HTML 与现行样式一致。代价是恢复会触发一次渲染开销（毫秒级），换来的是不会出现「旧样式正文」。

#### 遗留待办

- B10：搜索模块的 FTS 触发器依赖 `md_documents.markdown`，历史模块不写 `md_documents`，无需改动 → **已在 B10 完成**
- B11：附件模块与历史版本无耦合，附件随文档级联清理 → **已在 B11 完成**
- B12：导出模块可复用渲染器插件，与历史模块无耦合 → **已在 B12 完成**
- B13：后台管理页可展示「历史版本总量」，复用 `history_service.list_histories` 的计数逻辑 → **已在 B13 完成**（`AdminStatsOut.history_count`）
- ~~B14：存量 `md_document_history` 迁移时，`version` 字段存的是 Unix 时间戳，与 per_doc 的递增版本号口径不同，迁移脚本需做换算或置 0~~ → **已在 B14 完成**（按时间顺序重编号为 1, 2, 3…）
- 前端（F13）：`HistoryDrawer.vue` 消费本模块 5 个接口；`DiffViewer.vue` 消费 `DiffOut.lines`（`kind` 为 `equal` / `delete` / `insert`） → **已在 F13 完成**（F17 后接口扩为 6 个，新增任意两版本互比）
- 前端（F12）：编辑页保存返回的新 `version` 需同步更新到状态，收到 409 时提示「内容已被其他会话修改，是否加载最新版本？」 → **已在 F12 完成**
- 部署：历史版本会随文档保存持续增长，生产环境建议为文档库设置 `history_count` 上限

### B10 搜索模块（2026-11-25）

**状态**：✅ 已完成（2026-11-25）　**依赖**：B2,B7

#### 设计要点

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

#### 接口清单

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| GET | `/api/search?q=&space=&page=&page_size=` | 全局搜索（`space` 可限定库范围） | 公开（按可见性过滤） |

#### 关键决策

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

#### 实现与设计的偏差

1. **未实现 `scope=all` 与 `scope=space` 两个独立接口**：方案 §接口清单列了 `GET /api/search?q=&scope=all` 与 `GET /api/search?q=&space={key}` 两条路径。本实现合并为**一个**接口，用 `space` 参数是否传值来区分范围（传 `space` 为库内搜索，不传为全局搜索），响应体的 `scope` 字段回显实际范围。原因：两条路径的检索逻辑完全相同，拆开只是重复代码；前端也只需一个调用点。
2. **未实现「限定可见性」的 `scope` 枚举值 `all`**：响应体中 `scope` 取值为 `all` / `space`，语义与方案一致，但方案里的 `scope=all` 参数在实现中体现为「不传 `space`」，未保留同名查询参数。
3. **FTS5 索引表由 Alembic 迁移创建，而非 ORM 模型**：FTS5 是虚拟表，无法用 SQLAlchemy 的 `Table` 映射，因此 `app/models/` 下**没有**对应的模型类。迁移脚本 `0002` 用原生 SQL 建表，表名跟随 `settings.db_prefix`。
4. **未实现「搜索历史」「搜索建议」「拼写纠错」**：方案未要求，存量实现也没有。这些属于搜索增强能力，需独立立项。
5. **未实现文档库级别的搜索范围隔离配置**：当前全局搜索覆盖「当前请求者可见的全部文档库」，与存量实现的「按成员过滤」口径不同 —— per_doc 没有团队隔离概念，可见性判定已由 `space_service` 统一承担，不重复实现。
6. **分页参数命名为 `page` / `page_size`**（存量实现用的是 `pageIndex` / `pageSize`）：per_doc 的其余接口（B9 历史列表）已统一使用 `page` / `page_size`，此处保持一致。
7. **`jieba` 为新增生产依赖**：已写入 `requirements.txt`。`jieba` 缺失时自动降级为规则切分（中文双字、英文整词），功能不中断但召回质量下降。
8. **未做「100 条真实查询的检索效果评测」**：方案 §风险表要求「准备 100 条真实查询做对比评测」。存量数据尚未迁出（B14 未启动），当前以单测 + 冒烟脚本覆盖检索行为，评测需等 B14 完成后补齐 → **已在 B14 完成**（`scripts/evaluate_search.py`，召回率 99.65%）

#### 遗留待办

- ~~B14：存量数据迁移后需执行 `scripts/rebuild_search_index.py` 建立索引（迁移脚本也可直接调用 `search_service.rebuild_index`）~~ → **已在 B14 完成**（迁移脚本默认自动重建，失败时报告给出警告）
- B13：后台管理页可展示「索引条目数 / 索引重建」入口，复用 `search_service.rebuild_index` → **已在 B13 完成**（`POST /api/admin/search-index/rebuild`）
- ~~B14：存量 `md_documents` 迁移时需把 `release` 字段的内容并入 `markdown`，否则这部分内容不会被索引（存量实现用 `release` 单独存 HTML 内容，per_doc 统一为 `markdown` + `content` 两列）~~ → **已在 B14 完成**（`release` 降级为纯文本并入 `markdown`，再由渲染器重建 `content`）
- 前端（F7 / F10）：顶栏搜索框回车跳转 `/search?q=`，搜索结果页消费 `SearchResultOut` → **已解决**（2026-11-29 复核：`SiteHeader.vue` 回车跳 `home` + `?q=`，本项目无 `/search` 路由，搜索结果由 `HomeView.vue` 就地切换为搜索模式并消费 `SearchResultOut`）
- 前端（F9）：搜索结果项需展示 `snippet`（摘要）与所属文档库名 `space_name` → **已在 F7 实现**
- 前端（F9）：阅读页渲染附件链接时需用 `http_path`（指向下载接口），不能直接指向物理路径 → **已在 F10 处理**：Markdown 中的附件链接由用户自行填写的相对路径渲染，不做重写；若要支持「附件列表内联渲染」需在 F11/F12 的上传流程中把 `http_path` 直接写入 Markdown 源码（源头正确，无需前端重写）
- 前端：分页展示需消费 `total` / `page` / `page_size`，并处理 `engine` 为 `like` 时的降级提示 → **已在 F7 实现**（`SearchResultList.vue`）
- 部署：`jieba` 首次加载会构建词典缓存（数秒），生产环境建议在镜像构建期预热或挂载缓存目录

### B11 附件模块（2026-11-26）

**状态**：✅ 已完成（2026-11-26）　**依赖**：B3,B7

#### 设计要点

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

#### 接口清单

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| POST | `/api/attachments` | 上传附件（multipart，字段 `file` / `space` / `document_id`） | 登录 + CSRF |
| GET | `/api/attachments/{id}` | 附件元信息 | 公开（私有库需授权） |
| GET | `/api/attachments/{id}/download` | 下载附件内容 | 公开（私有库需授权） |
| DELETE | `/api/attachments/{id}` | 删除附件及物理文件 | 登录 + CSRF |
| GET | `/api/spaces/{key}/attachments` | 列出文档库 / 文档下的附件 | 公开（私有库需授权） |

#### 关键决策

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

#### 实现与设计的偏差

1. **接口路径改为全局 `/api/attachments`，不挂在文档库下**：方案 §6.2 的接口清单列的是 `POST /api/attachments`（全局路径），本实现遵循该路径；但为了满足「列出某库 / 某文档的附件」这一前端刚需，额外补了 `GET /api/spaces/{key}/attachments`。理由是附件是二级资源，若全部挂到 `/api/spaces/{key}/attachments` 下会与方案清单冲突。
2. **上传接口用 `Form` 传 `space` 与 `document_id`，而非 JSON 体**：`multipart/form-data` 请求体中业务字段只能以表单形式携带（JSON 部分不被标准 multipart 解析器支持）。这是 `multipart` 协议的固有限制，非设计取舍。
3. **未实现「附件重命名」接口**：方案接口清单未列出，存量实现也没有。改名只改数据库字段、不动物理文件，可由后续模块按需补充。
4. **未实现「按附件类型（图片 / 视频 / 文件）分类存储」**：存量实现用 `filetil.FileTypeStrategy` 把图片与文件分目录存放（`/uploads/{identify}/images/` 与 `/uploads/{identify}/files/`）。per_doc 统一存放在 `uploads/{identify}/` 下，用随机文件名天然避免了「按名猜类型」的路径歧义；若前端需要按类型分组展示，可在响应中按 `file_ext` 自行归类，无需改存储布局。
5. **未实现「附件资源类型字段」**：存量实现有 `ResourceType`（image / video / file）但不入库。本实现未加该列，避免为一个可由扩展名推导的字段增加表结构。
6. **下载响应体统一用 `Response` 而非 `FileResponse`**：`FileResponse` 只接受文件路径，不接受内存中的字节流；而附件内容需要先经权限判定再从插件读取，故用 `Response` 直接回传字节。代价是无法自动流式传输，对 100MB 以内的附件可接受。
7. **中文文件名用 RFC 5987 的 `filename*=UTF-8''` 编码**：只写 `filename=` 时部分浏览器会按 ISO-8859-1 解析导致中文乱码。
8. **未做「上传进度」与「断点续传」**：属前端范畴（F12 编辑页），后端接口本身是标准 multipart，前端用 `XMLHttpRequest` 的 `upload.onprogress` 即可，无需后端改造。

#### 遗留待办

- B12：导出模块已按「导出物只在内存中流转」实现（未复用本模块的存储后端落盘）。若后续改为「导出物落盘 + 异步下载」，需在此复用 `plugins.storage` 的存储后端 → **保留**（2026-11-29 复核：属未来演进项，见 §5.4 的 D-4）
- B13：后台管理页可展示「附件总数 / 存储占用」，复用 `attachment_service.count_attachments` 与 `settings.upload_path` → **已在 B13 完成**
- B14：存量 `md_attachment` 迁移时需把 `file_path` 里的旧目录前缀剥掉（存量用 `uploads/{identify}/images|m_xxx` 结构，per_doc 用 `uploads/{identify}/{随机名}.{ext}`），迁移脚本需做路径重写并把物理文件拷到新目录 → **已在 B14 完成**
- 前端（F11 / F12）：编辑器工具栏的「上传图片 / 附件」按钮走 `POST /api/attachments`，成功后把 `http_path` 插入 Markdown → **已在 F11 完成**（`useAttachmentUpload.ts`）
- 前端（F11）：附件列表组件消费 `GET /api/spaces/{key}/attachments`，删除走 `DELETE /api/attachments/{id}` → **已在 F11 完成**
- 前端（F9）：阅读页渲染附件链接时需用 `http_path`（指向下载接口），不能直接指向物理路径 → **已在 F10 处理**（Markdown 中的附件链接由用户自行填写的相对路径渲染，不做重写）
- 部署：`PER_DOC_UPLOAD_DIR` 需指向有写权限的目录；生产环境建议反向代理层禁止直接访问该目录
- 部署：`PER_DOC_MAX_UPLOAD_SIZE` 与 `PER_DOC_UPLOAD_EXTENSIONS` 影响上传策略，调整后需通知前端提示文案

### B12 导出模块（2026-11-26）

**状态**：✅ 已完成（2026-11-26）　**依赖**：B3,B8

#### 设计要点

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

#### 接口清单

| 方法 | 路径 | 说明 | 鉴权 |
|---|---|---|---|
| GET | `/api/export/formats` | 查询可用导出格式 | 公开 |
| GET | `/api/spaces/{key}/export` | 导出整个文档库为 PDF | 公开（私有库需授权） |
| GET | `/api/spaces/{key}/documents/{id}/export` | 导出单个文档为 PDF | 公开（私有库需授权） |

#### 关键决策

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

#### 实现与设计的偏差

1. **PDF 生成引擎由「WeasyPrint」改为「xhtml2pdf」**：重构方案 §8.1 列了 `PER_DOC_WEASYPRINT_BIN` 配置项，隐含以 WeasyPrint 为导出引擎。实测 WeasyPrint 在 Windows 上需要 Pango / GObject 等系统级动态库，pip 包装不上，部署成本高。改用 `xhtml2pdf`（纯 Python + ReportLab），无外部二进制依赖，`pip install` 即可用。`PER_DOC_WEASYPRINT_BIN` 配置项保留未删（未使用），后续若改用 WeasyPrint 可平滑切换。
2. **导出接口路径与方案一致，但文档级导出为新增**：方案 §接口清单只列了 `GET /api/spaces/{key}/export`（整库导出）。本实现额外补了 `GET /api/spaces/{key}/documents/{id}/export`（单文档导出），理由是阅读页的「导出 PDF」按钮通常是导出当前文档，而不是整库。方案中未提及文档级导出，但原型页 `03-reader.html` 的「导出 PDF」按钮位于阅读页顶栏。
3. **未实现 EPUB / MOBI / DOCX 导出**：方案 §2.1 已明确「导出 PDF/EPUB/MOBI → **降级**：仅保留 PDF」，本模块只做 PDF。`DocumentExporter` 插槽本身支持多格式（`supported_formats()` 返回列表），后续新增格式只需注册新插件。
4. **未实现「导出封面图」**：存量实现在 EPUB 里内嵌封面页（`generateTitlePage`）。per_doc 的文档库有 `cover` 字段，但当前只存 URL / 路径，不做图片内嵌；导出封面页为纯文字版（库名 + 描述 + 统计信息）。
5. **未实现「后台异步导出 + 任务轮询」**：存量实现（`models.BackgroundConvert`）是后台转换 + 轮询下载文件的模式，因为 Calibre 转换耗时长。per_doc 的 PDF 生成是秒级，同步返回即可，无需引入任务队列。整库导出文档数很多时会变慢，属于已知取舍。
6. **未实现「导出内容的密码保护 / 水印」**：存量实现有 `utils/watermark.go` 与 PDF 页眉页脚模板（`--pdf-header-template`）。per_doc 未实现。
7. **整库导出不生成 PDF 书签（outline）**：xhtml2pdf 支持 PDF outline，但本实现只生成「可见的目录页」，未生成 PDF 导航书签。目录锚点与 PDF 书签是两回事，导航体验弱于原实现。
8. **`xhtml2pdf` 只支持 CSS 子集**：本模块的样式表刻意只写 xhtml2pdf 真正支持的属性（如 `border-collapse` 不支持，代码块用 `pre` 的背景色而非 `border`）。阅读页的前端样式与导出样式是两套，不共用。
9. **`xhtml2pdf` 与 `reportlab` 为新增生产依赖**：已写入 `requirements.txt`。`pypdf` 是 `xhtml2pdf` 的传递依赖，测试中用它提取 PDF 文本以断言中文字形正确。

#### 遗留待办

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

**状态**：✅ 已完成（2026-11-26）　**依赖**：B4,B5

#### 设计要点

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

#### 接口清单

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

#### 关键决策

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

#### 实现与设计的偏差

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

#### 遗留待办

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

**状态**：✅ 已完成（2026-11-26）　**依赖**：B2

#### 设计要点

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

#### 字段映射总表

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

#### 不迁移的存量表

`md_relationship` / `md_teams` / `md_team_member` / `md_team_relationship` / `md_comments` / `md_blogs` / `md_label` / `md_templates` / `md_member_token` / `md_itemsets`（降级为字段）—— 对应 per_doc 已裁剪的角色矩阵、团队协作、评论、文章、标签、模板、邮件找回等特性。

#### 关键决策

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

#### 实现与设计的偏差

1. **新增 `scripts/verify_migration.py` 校验脚本**：方案 §10.3 只列了校验清单，未指定由谁执行。本模块补一个独立脚本，逐项核对「文档总数 / Markdown 抽样比对 / 文档树层级与排序 / 历史条数 / 存量密码可用性 / 搜索可用性 / 管理员白名单 / 附件数量」，可作为部署流水线的一步。
2. **新增 `scripts/migration/` 子包而非单文件**：方案 §11.1 只写「`scripts/migrate_legacy_data.py`」。单文件会让「读取 / 映射 / 编排 / 报告」四类关注点混在一起，故拆为子包，入口文件只做参数解析与编排调用。
3. **存量密码不主动升级为 Argon2id**：方案 §10.1 写「密码保留旧 hash，首登升级为 Argon2」。本实现沿用该口径 —— 迁移时无法拿到明文，升级只能在登录校验通过的那一刻由 `auth_service._upgrade_password_hash` 完成。
4. **存量管理员进白名单而非建角色**：per_doc 已裁剪角色矩阵（只有「登录 / 游客」两种身份），后台准入靠 `md_options.admin_accounts` 白名单。存量 `role` 为 0（超管）/ 1（管理员）的账号自动并入白名单，角色 2/3 不进。
5. **存量已删除的文档库（`status = 1`）跳过而非导入**：per_doc 无「已删除」状态位（删除即删除），导入会产生一堆半残的库。
6. **封面图片不搬运物理文件**：存量封面指向 `/uploads/{年月}/xxx.png` 静态资源，per_doc 不静态托管 `uploads` 目录（附件下载走带鉴权的接口）。迁移保留原路径值，由前端决定是否展示；如需展示应另行实现封面上传。
7. **日志迁移的幂等口径是「条数对齐」而非「内容比对」**：日志是审计流水，目标库 id 与存量 id 无对应关系，只能按条数对齐（已有 N 条则只导入第 N+1 条起的后续记录）。

#### 实测数据（源库：`mindoc_windows_amd64/mindoc_db`）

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

#### 校验结果（`scripts/verify_migration.py`，11 项全部通过）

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

#### 检索效果评测（B10 遗留项收口）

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

#### 遗留待办

- B8 / B10：存量 435 篇文档的 golden 基准文件尚未补齐（B8、B10 均已列为遗留待办），补齐后可用于渲染与检索的一致性回归 → **已在 §5.4 A-8 完成**（60 篇存量文档的 golden 基准已生成并纳入 pytest 回归）
- 前端（F7 / F10）：迁移后的文档树为「根 → 顶层文档」两层结构，前端树组件需确认根节点的展示方式（存量是一层，per_doc 多一层根节点）→ **已在 §6.5.4 明确口径**（按 `identify === 'root'` 识别并隐藏）
- 前端（F7）：文档库封面图片路径仍指向存量静态目录，若需在首页展示卡片封面，需实现封面上传或静态托管 → **已在 §6.5.10 明确口径**（前端自带默认资源）
- 部署：迁移前建议先备份目标库；迁移脚本不提供「回滚」，需靠备份恢复
- 部署：MySQL 源库需额外安装 `pymysql`（`pip install pymysql`），否则脚本会给出明确提示
- 部署：存量 `uploads/` 目录若不在源库同级的上级目录，需用 `--legacy-root` 显式指定
- 部署：迁移后建议执行一次 `python -m scripts.rebuild_search_index` 复核索引（迁移脚本默认已重建，索引重建失败时报告会给出警告）

### B16 两级身份模型（2026-11-30）

**状态**：✅ 已完成（2026-11-30）　**依赖**：B4,B13

#### 背景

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

#### 设计要点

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

#### 接口鉴权口径变更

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

#### 关键决策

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

#### 实现与设计的偏差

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

#### 遗留待办

- 展开状态按用户分别存储（需新增偏好表）
- 若将来需要「A 看不到 B 的文档库」，白名单方案解决不了，
  必须引入资源级授权（`space_grants` 关系表 + 统一的 `can(user, resource, action)` 判定）——
  这是独立立项，工作量约为本模块的 5 倍

---

### B14 收尾：后端全量体检（2026-11-26）

**状态**：✅ 已完成（2026-11-26）　**依赖**：B2

B14 完成后对整个后端做了一次面向前端的全面体检，产出 §6.5「前端接入契约」。

#### 检查方式

| 手段 | 覆盖 |
|---|---|
| 静态规则扫描 | 分层禁令（api 层 ORM / commit、services 层 HTTPException / Depends、裸 except、`print`、`session.query`、硬编码 `md_` 前缀、`TODO`） |
| OpenAPI 全量导出 | 40 个接口的路径、参数、请求体、响应 schema、状态码 |
| 契约探针 | 以前端视角真实调用全部 40 个接口，核对状态码、响应字段、空值口径 |
| 边界探针 | 私有库可见性、CORS 预检、CSRF 生命周期、根节点写保护、分页边界、错误体格式 |
| 回归 | 完整 pytest（843 项）+ `ruff check` / `ruff format` 全绿 |

#### 结论：后端 OK，可进入前端开发。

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
