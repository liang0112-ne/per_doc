"""agent 服务的配置：模型、鉴权、落库模式、沙箱、会话存储。

与 per_doc 后端**完全独立**：独立的前缀（``AGENT_``）、独立的依赖
（见 ``pyproject.toml``）。两侧只通过 HTTP + JSON 契约耦合。

**硬约束（规则 A1 / A2）**：
    本包不得 import per_doc 的任何 Python 包，per_doc 后端也不得 import
    langchain / langgraph —— 依赖隔离是「智能体崩溃不拖垮文档服务」的前提。

**配置读取规则**：
    系统环境变量 > **项目根目录的 ``.env``** > 代码内默认值

    2026-12 起 ``.env`` 上移到 ``per_doc/`` 根目录，与后端**共用同一份文件** ——
    后端读 ``PER_DOC_*`` 前缀项，agent 读 ``AGENT_*`` 前缀项，互不干扰
    （``pydantic-settings`` 的 ``env_prefix`` + ``extra="ignore"`` 保证这一点）。
    「配置散落在多个 .env」是部署事故的常见来源：改了一处忘了另一处，
    服务起来却用旧值，且没有任何报错。
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from threading import RLock
from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# agent 模块根目录（agent/）
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# 项目根目录（per_doc/）—— 根 .env 与共享数据目录用它定位
PROJECT_ROOT = BASE_DIR.parent

# .env 文件路径；可用 AGENT_ENV_FILE 覆盖（测试用它指向不存在的路径，
# 避免测试结果依赖开发机上的 .env 内容）
ENV_FILE = Path(os.environ.get("AGENT_ENV_FILE", PROJECT_ROOT / ".env"))


class Settings(BaseSettings):
    """agent 服务全局配置，环境变量前缀 ``AGENT_``。"""

    model_config = SettingsConfigDict(
        env_prefix="AGENT_",
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---------- 服务与鉴权 ----------
    service_name: str = "per_doc-agent"
    # 只监听本机 / 内网：agent 服务不暴露公网（规则 A5）
    host: str = "127.0.0.1"  # noqa: S104 - 默认仅本机可访问，部署方按需放开
    # 端口选 8382 而非 8282：仓库根的 start.sh 在 8281 被占用时会自动顺延
    # （连续 50 个端口），后端可能落到 8282/8283… 与 agent 撞车。
    # 8382 在后端的顺延范围（8281–8330）之外，天然不冲突。
    port: int = 8382
    debug: bool = False
    # 服务间共享密钥；两侧必须一致。为空时服务拒绝一切业务请求。
    service_token: str = ""
    # 校验服务间请求来源的请求头名
    token_header_name: str = "X-Agent-Token"  # noqa: S105 - 请求头名，非密码

    # ---------- 上游 per_doc 后端 ----------
    # agent 调用 per_doc API 的基地址（AG3）
    per_doc_base_url: str = "http://127.0.0.1:8281"
    # 调用 per_doc 的超时（秒）
    per_doc_timeout: int = 30
    # 调用 per_doc 的重试次数；仅针对网络错误与 5xx
    per_doc_max_retries: int = 2

    # ---------- 模型（OpenAI 兼容协议） ----------
    # ⚠️ 规则 A12：模型配置（base_url / api_key / model）的**唯一权威源是
    #    per_doc 数据库**，agent 不得从环境变量读取 —— 否则「后台改配置免重启生效」
    #    就做不到（环境变量必须重启进程才能变）。
    #    档案经内部通道 /api/internal/agent/config 拉取，见 app.config.provider。
    #
    # 这里保留的只有**与模型选择无关**的运行参数（重试次数等），
    # 它们不构成「模型配置」，因此不违反 A12。
    # 单次模型调用的网络错误 / 5xx 重试次数；4xx 不重试
    llm_max_retries: int = 2

    # ---------- 落库模式与审批 ----------
    # 全局默认写模式：auto（直接写入）/ manual（人工介入，默认）/ mixed（白名单自动）
    write_mode: str = "manual"
    # mixed 模式下自动放行的工具名，逗号分隔
    write_mode_auto_tools: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # 审批挂起超时（秒），超时由后台任务自动拒绝并恢复
    approval_ttl: int = 3600

    # ---------- 智能体运行 ----------
    # 单轮工具调用上限，防止工具调用死循环
    max_tool_steps: int = 8

    # ---------- 配置拉取 ----------
    # 智能体配置的缓存 TTL（秒）—— 「改完配置多久生效」的延迟上界。
    # 调小更实时，但会增加 per_doc 的请求压力。
    config_ttl: int = 30

    # ---------- Skills ----------
    skills_dir: str = "./skills"

    # ---------- 沙箱 ----------
    sandbox_enabled: bool = True
    # 脚本墙钟超时（秒）
    sandbox_timeout: int = 30
    # 脚本内存上限（MB）
    sandbox_max_memory_mb: int = 256
    # 脚本 stdout 上限（字节）
    sandbox_max_output_bytes: int = 1048576
    # 沙箱内允许 import 的模块白名单
    sandbox_allowed_modules: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "json",
            "math",
            "re",
            "datetime",
            "collections",
            "itertools",
            "functools",
            "statistics",
            "textwrap",
            "string",
        ]
    )

    # ---------- 会话存储 ----------
    # LangGraph checkpointer 的 SQLite 路径；**独立于 per_doc 数据库**
    db_path: str = "./data/agent.db"

    @field_validator(
        "write_mode_auto_tools",
        "sandbox_allowed_modules",
        mode="before",
    )
    @classmethod
    def _split_csv(cls, value: object) -> object:
        """允许用逗号分隔的字符串配置列表，便于 .env 直接书写。"""
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("write_mode")
    @classmethod
    def _validate_write_mode(cls, value: str) -> str:
        """校验写模式取值，避免拼错后静默退化成「直接写入」。"""
        allowed = {"auto", "manual", "mixed"}
        normalized = value.strip().lower()
        if normalized not in allowed:
            raise ValueError(f"AGENT_WRITE_MODE 只能是 {sorted(allowed)} 之一，收到 {value!r}")
        return normalized

    @property
    def skills_path(self) -> Path:
        """Skills 目录的绝对路径。

        **Skills 目录留在 ``agent/skills/``** —— 它是**随代码走版本管理**的资产
        （系统 Skill），不是运行期数据，因此不挪到根 ``data/`` 下。
        """
        path = Path(self.skills_dir)
        return path if path.is_absolute() else (BASE_DIR / path).resolve()

    @property
    def db_file(self) -> Path:
        """会话库（SQLite）文件的绝对路径（相对路径锚定到项目根目录）。"""
        path = Path(self.db_path)
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()

    def ensure_runtime_dirs(self) -> None:
        """创建运行期需要的目录（会话库所在目录、Skills 目录）。"""
        self.db_file.parent.mkdir(parents=True, exist_ok=True)
        self.skills_path.mkdir(parents=True, exist_ok=True)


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
# 缓存就被污染了。
#
# **为什么会被后台线程触发**：本服务有四个守护线程
# （审批清扫、索引启动校验、索引同步、索引重建）会读配置，
# 它们恰好可能在测试用例「改环境变量 → cache_clear → 断言」的窗口里闯进来。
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
    - 线程 C 读到被污染的缓存 → 行为诡异

    用锁把「构造 + 写入」包成一个临界区后，后到的线程要么在
    ``cache_clear()`` 之后才构造（拿到新值），要么在 ``clear()`` 前就返回，
    两种情况都不会读到脏数据。

    ``cache_clear`` 作为属性挂在函数上，是为了让既有的
    ``get_settings.cache_clear()`` 调用点无需改动。
    """
    with _settings_lock:
        return _build_settings()


# 兼容既有调用点：``get_settings.cache_clear()``
get_settings.cache_clear = _clear_settings_cache  # type: ignore[attr-defined]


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
