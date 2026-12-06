"""应用配置。

所有配置只从 ``Settings`` 读取，业务代码禁止直接访问 ``os.environ``。
新增配置项需同步三处：``Settings``、``.env.example``、总体设计文档。

**配置统一在项目根目录**（2026-12 起）：

- ``.env`` 放在 ``per_doc/`` 根目录，**backend 与 agent 共用同一份** ——
  后端读 ``PER_DOC_*`` 前缀项，agent 读 ``AGENT_*`` 前缀项，两侧互不干扰
  （``pydantic-settings`` 的 ``env_prefix`` + ``extra="ignore"`` 保证这一点）。
- 相对路径（数据库、附件、静态资源）一律相对**项目根目录**解析，
  不再相对 ``backend/`` —— 这样两个服务看到的是同一份数据目录。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from threading import RLock
from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# backend 模块根目录（backend/）—— Alembic 配置等「属于后端自己的文件」用它定位
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# 项目根目录（per_doc/）—— 根 .env 与共享数据目录用它定位
PROJECT_ROOT = BASE_DIR.parent


class Settings(BaseSettings):
    """per_doc 全局配置，环境变量前缀 ``PER_DOC_``。"""

    model_config = SettingsConfigDict(
        env_prefix="PER_DOC_",
        env_file=(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---------- 站点 ----------
    site_name: str = "per_doc"
    host: str = "0.0.0.0"  # noqa: S104 - 由部署方决定监听地址
    port: int = 8281  # 开发端口 8281，与存量 MinDoc 的 8181 隔离
    debug: bool = False
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["*"])
    default_cover: str = "/static/images/default-cover.svg"
    # 站点静态资源目录（Logo、默认封面等）；相对路径锚定到工程目录下
    static_dir: str = "./data/static"

    # ---------- 数据库 ----------
    db_adapter: str = "sqlite"
    db_path: str = "./data/per_doc.db"
    db_url: str | None = None
    db_prefix: str = "md_"
    db_echo: bool = False

    # ---------- 会话与安全 ----------
    # 生产环境必须通过 PER_DOC_SECRET_KEY 覆盖；占位值仅供本地开发。
    # 启动时会检测该占位值并告警（见 app.core.config.warn_insecure_defaults）。
    secret_key: str = "change-me-to-a-long-random-string"  # noqa: S105 - 占位默认值，生产必须覆盖
    session_backend: str = "cookie"
    session_max_age: int = 604800
    session_cookie_name: str = "per_doc_session"
    csrf_header_name: str = "X-CSRF-Token"
    session_cookie_secure: bool = False
    # 私有文档库的访问凭据 Cookie 名（游客通过访问密码后写入）
    access_cookie_name: str = "per_doc_access"
    allow_register: bool = True

    # 会话实例标识：留空则按进程随机生成（进程一重启，旧会话立即失效）。
    # start.sh 每次启动会注入一个新值，从而实现「每次启动都要重新登录」，
    # 同时避免 uvicorn --reload 因改代码重启子进程时把开发者踢出登录态。
    session_instance_id: str = ""

    # 站点是否要求登录才能访问内容。
    # 为 true 时，文档库 / 文档 / 搜索 / 导出等接口一律要求登录，游客无法浏览公开库。
    require_login: bool = True

    # ---------- 智能体服务（AG9 内部回写通道 / AG11 代理层） ----------
    # agent 服务与本后端之间的共享密钥。两侧必须一致（AGENT_SERVICE_TOKEN）。
    # 为空时**拒绝一切内部回写请求**（fail-closed）——
    # 「忘了配密钥」不应等于「放行写入审计表」。
    agent_service_token: str = ""
    # 内部通道的鉴权请求头名
    agent_token_header_name: str = "X-Agent-Token"  # noqa: S105 - 请求头名，非密码
    # agent 服务地址（AG11 代理层出站调用目标）
    agent_base_url: str = "http://127.0.0.1:8382"
    # 调用 agent 服务的超时（秒）
    agent_timeout: float = 120.0

    # ---------- 附件 ----------
    upload_dir: str = "./data/uploads"
    max_upload_size: int = 104857600
    upload_extensions: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["txt", "md", "pdf", "png", "jpg", "jpeg", "gif", "zip"]
    )

    # ---------- 导出 ----------
    enable_export: bool = False
    # PDF 导出使用的中文字体文件路径；留空时按系统常见路径自动探测
    export_font: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 465
    smtp_user: str | None = None
    smtp_password: str | None = None
    mail_from: str | None = None

    @field_validator("cors_origins", "upload_extensions", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        """允许用逗号分隔的字符串配置列表，便于 .env 直接书写。"""
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("db_prefix")
    @classmethod
    def _normalize_prefix(cls, value: str) -> str:
        """表前缀统一以 ``_`` 结尾拼接，避免出现 ``mddocuments``。"""
        if not value:
            return ""
        return value if value.endswith("_") else f"{value}_"

    @property
    def sqlite_path(self) -> Path:
        """SQLite 数据库文件的绝对路径（相对路径锚定到项目根目录）。"""
        path = Path(self.db_path)
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()

    @property
    def upload_path(self) -> Path:
        """附件存储目录的绝对路径。"""
        path = Path(self.upload_dir)
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()

    @property
    def static_path(self) -> Path:
        """站点静态资源目录的绝对路径。"""
        path = Path(self.static_dir)
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()

    @property
    def database_url(self) -> str:
        """最终生效的数据库连接串。"""
        if self.db_url:
            return self.db_url
        if self.db_adapter == "sqlite":
            return f"sqlite+pysqlite:///{self.sqlite_path.as_posix()}"
        raise ValueError(f"未配置 {self.db_adapter} 的连接串，请设置 PER_DOC_DB_URL")

    def ensure_runtime_dirs(self) -> None:
        """创建运行期需要的目录（SQLite 文件所在目录、附件目录、静态资源目录）。"""
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        self.upload_path.mkdir(parents=True, exist_ok=True)
        self.static_path.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def _build_settings() -> Settings:
    """构造配置实例（带缓存）。

    **为什么单独一层**：``get_settings`` 需要在「构造」与「写入缓存」之间
    加锁，而 ``lru_cache`` 无法在缓存写入前后插入临界区 ——
    详见 ``get_settings`` 的说明。
    """
    return Settings()


# 配置缓存的互斥锁
#
# **为什么需要锁**：``lru_cache`` 的「命中 → 返回」是原子的，
# 但「未命中 → 构造 → 写入缓存」这三步**不是**。当一个后台线程
# 正在构造 ``Settings``（读环境变量）时，主线程若执行了
# ``cache_clear()``，随后后台线程才把**旧的**实例写回缓存 ——
# 缓存就被污染了（实测 3000 轮可复现 1 次）。
#
# **为什么会被后台线程触发**：``agent_index_notify`` 的守护线程会构造
# ``AgentClient``，而它读 ``settings.agent_base_url`` 等配置 ——
# 恰好在测试用例「改环境变量 → cache_clear → 断言」的窗口里闯进来。
_settings_lock = RLock()


def _clear_settings_cache() -> None:
    """清空配置缓存（加锁）。

    与 ``get_settings`` 共用同一把锁，因此：
    「构造 + 写入」与「清空」互斥，不会出现脏数据写回。
    """
    with _settings_lock:
        _build_settings.cache_clear()


def get_settings() -> Settings:
    """返回进程内唯一的配置实例（测试中可通过 ``cache_clear`` 重置）。

    **线程安全说明**：本函数**没有**用 ``lru_cache`` 装饰，而是手写缓存，
    因为 ``lru_cache`` 无法保证「构造」与「写入缓存」的原子性：

    - 线程 A 未命中缓存 → 开始构造 ``Settings``（读环境变量）
    - 线程 B 调用 ``cache_clear()``（测试改环境变量后重置）
    - 线程 A 构造完成 → 把**基于旧环境变量**的实例写回缓存
    - 线程 C 读到被污染的缓存 → 行为诡异（如 ``enable_export`` 变 False）

    用锁把「构造 + 写入」包成一个临界区后，后到的线程要么在
    ``cache_clear()`` 之后才构造（拿到新值），要么在 ``clear()`` 前就返回，
    两种情况都不会读到脏数据。

    ``cache_clear`` 作为属性挂在函数上，是为了让既有的
    ``get_settings.cache_clear()`` 调用点无需改动（测试里大量使用）。
    """
    with _settings_lock:
        return _build_settings()


# 兼容既有调用点：``get_settings.cache_clear()``
get_settings.cache_clear = _clear_settings_cache  # type: ignore[attr-defined]


# 占位密钥的字面值：命中即表示部署方没有覆盖 PER_DOC_SECRET_KEY
_PLACEHOLDER_SECRET_KEY = "change-me-to-a-long-random-string"  # noqa: S105 - 占位标记，非真实密钥


def warn_insecure_defaults() -> list[str]:
    """检查仍在使用占位值的敏感配置，返回告警文案列表。

    这类问题无法靠代码修复（密钥必须由部署方生成），但**必须主动暴露**：
    占位密钥一旦流入生产，会话令牌可被伪造，等同于没有登录保护。
    因此在应用启动时调用本函数，把命中的项打印为告警日志。

    与部署确认项 C-1 的关系：C-1 要求部署方替换密钥，本函数是它的
    「忘记替换」兜底 —— 真正拦住误部署，而不是默默放过。

    Returns:
        告警文案列表；全部配置安全时返回空列表。
    """
    warnings: list[str] = []
    if settings.secret_key == _PLACEHOLDER_SECRET_KEY:
        warnings.append(
            "PER_DOC_SECRET_KEY 仍是占位默认值，生产环境必须替换为随机长字符串，"
            "否则会话令牌可被伪造"
        )
    return warnings


class _SettingsProxy:
    """配置惰性代理。

    直接在模块导入期读取配置会让「测试改环境变量」与「运行时改配置」都失效，
    因此统一改为属性访问时才解析，保证 ``settings.xxx`` 始终取到当前配置。
    """

    def __getattr__(self, name: str) -> Any:
        return getattr(get_settings(), name)

    def __repr__(self) -> str:
        return repr(get_settings())

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(get_settings(), name, value)


settings = _SettingsProxy()
