#!/usr/bin/env bash
#
# ==============================================================================
# per_doc 一键启动脚本（后端 :8281 + 智能体 :8382 + 前端 :5173）
# ==============================================================================
#
# 用法：
#   ./start.sh                前台启动（Ctrl+C 一键停止全部服务）
#   ./start.sh -d             后台启动（用 ./stop.sh 一键停止）
#   ./start.sh --restart      先停止已有服务再重新启动
#   ./start.sh --install      先安装依赖再启动
#   ./start.sh --init-db      启动前执行数据库迁移 / 初始化
#   ./start.sh --backend-only 只启动后端
#   ./start.sh --agent-only   只启动智能体服务
#   ./start.sh --frontend-only 只启动前端
#   ./start.sh --no-reload    关闭后端热重载（生产式运行）
#   ./start.sh --help         查看全部参数
#
# 设计要点（借鉴 ERP-AGENT 的 start.sh / stop.sh）：
#   - 单一虚拟环境：per_doc/.venv（后端与智能体共用）
#   - 单一环境配置：per_doc/.env（后端读 PER_DOC_*，智能体读 AGENT_*）
#   - PID 落在 .run/*.pid，日志落在 logs/*.log
#   - 端口占用时自动顺延，并把实际端口同步给前端代理与智能体上游地址
#
# 目录约定：
#   per_doc/
#     .env                统一环境配置
#     .venv/              统一虚拟环境
#     logs/               运行日志（backend.log / agent.log / frontend.log）
#     .run/               PID 文件（backend.pid / agent.pid / frontend.pid）
#     backend/  agent/  frontend/

set -uo pipefail

# --------------------------------------------------------------------------
# 路径与常量
# --------------------------------------------------------------------------
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$PROJECT_DIR/backend"
AGENT_DIR="$PROJECT_DIR/agent"
FRONTEND_DIR="$PROJECT_DIR/frontend"
LOG_DIR="$PROJECT_DIR/logs"
RUN_DIR="$PROJECT_DIR/.run"
ENV_FILE="$PROJECT_DIR/.env"

# 后端端口起点（被占用时顺延）
BACKEND_PORT="${PER_DOC_PORT:-8281}"
# 智能体端口（默认 8382，刻意落在后端顺延范围 8281-8330 之外）
AGENT_PORT="${AGENT_SERVICE_PORT:-8382}"
# 前端 dev server 端口
FRONTEND_PORT="${VITE_DEV_PORT:-5173}"

# 端口顺延的最大尝试次数
MAX_PORT_TRY=50

# 运行参数
DAEMON_MODE=false
FORCE_RESTART=false
DO_INSTALL=false
DO_INIT_DB=false
RUN_BACKEND=true
RUN_AGENT=true
RUN_FRONTEND=true
USE_RELOAD=true

PYTHON=""
NODE_BIN=""

# 本次实际启动的端口（用于清理与校验）
STARTED_BACKEND_PORT=""
STARTED_AGENT_PORT=""
STARTED_FRONTEND_PORT=""

# 是否真的启动了服务
STARTED_ANY=false

# Windows 检测（Git Bash / MSYS2 / Cygwin）
IS_WINDOWS=false
case "$(uname -s 2>/dev/null || echo unknown)" in
  MINGW*|MSYS*|CYGWIN*|Windows_NT) IS_WINDOWS=true ;;
esac

# --------------------------------------------------------------------------
# 输出helper
# --------------------------------------------------------------------------
info()  { printf '\033[36m[INFO]\033[0m %s\n' "$*"; }
ok()    { printf '\033[32m[ OK ]\033[0m %s\n' "$*"; }
warn()  { printf '\033[33m[WARN]\033[0m %s\n' "$*" >&2; }
error() { printf '\033[31m[ERR ]\033[0m %s\n' "$*" >&2; }

usage() {
  # 打印文件头部的注释块（从第 2 行到首个空行为止）
  awk 'NR>1 { if ($0 ~ /^[[:space:]]*#/) { sub(/^#[[:space:]]?/, ""); print; next } else { exit } }' "${BASH_SOURCE[0]}"
}

# --------------------------------------------------------------------------
# 参数解析
# --------------------------------------------------------------------------
while [ $# -gt 0 ]; do
  case "$1" in
    -d|--daemon)      DAEMON_MODE=true ;;
    --restart)        FORCE_RESTART=true ;;
    --install)        DO_INSTALL=true ;;
    --init-db)        DO_INIT_DB=true ;;
    --backend-only)   RUN_AGENT=false; RUN_FRONTEND=false ;;
    --agent-only)     RUN_BACKEND=false; RUN_FRONTEND=false ;;
    --frontend-only)  RUN_BACKEND=false; RUN_AGENT=false ;;
    --no-reload)      USE_RELOAD=false ;;
    -h|--help)        usage; exit 0 ;;
    *)                error "未知参数：$1（用 --help 查看用法）"; exit 2 ;;
  esac
  shift
done

mkdir -p "$LOG_DIR" "$RUN_DIR"

# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------

# 读取 .env 中的某个键（返回空串表示未设置）
read_env_value() {
  local file="$1" key="$2"
  [ -f "$file" ] || return 0
  sed -n "s/^[[:space:]]*${key}[[:space:]]*=[[:space:]]*//p" "$file" | tail -n 1
}

# 判断端口是否已被占用（占用返回 0）
port_in_use() {
  local port="$1"
  if [ "$IS_WINDOWS" = true ] && command -v netstat >/dev/null 2>&1; then
    [ -n "$(windows_pid_on_port "$port")" ]
  else
    "$PYTHON" - "$port" <<'PY' >/dev/null 2>&1 && return 1 || return 0
import socket, sys
s = socket.socket()
try:
    s.bind(("127.0.0.1", int(sys.argv[1])))
except OSError:
    sys.exit(1)
finally:
    s.close()
PY
  fi
}

# 从起始端口向后寻找一个空闲端口
find_free_port() {
  local port="$1" i=0
  while [ "$i" -lt "$MAX_PORT_TRY" ]; do
    if ! port_in_use "$port"; then
      echo "$port"
      return 0
    fi
    port=$((port + 1))
    i=$((i + 1))
  done
  return 1
}

# 等待端口就绪；进程提前退出则报错并打印日志尾部
wait_for_port() {
  local name="$1" port="$2" timeout="$3" pid="$4" log_file="$5" elapsed=0
  while [ "$elapsed" -lt "$timeout" ]; do
    if ! kill -0 "$pid" 2>/dev/null; then
      error "$name 启动失败（进程已退出），最近日志如下："
      tail -n 25 "$log_file" 2>/dev/null || true
      return 1
    fi
    if port_in_use "$port"; then
      ok "$name 已就绪 (:$port)"
      return 0
    fi
    sleep 1
    elapsed=$((elapsed + 1))
  done
  warn "$name 在 ${timeout}s 内尚未监听 :$port，请查看日志：$log_file"
  return 0
}

# --------------------------------------------------------------------------
# 环境检查
# --------------------------------------------------------------------------
check_python() {
  if [ -x "$PROJECT_DIR/.venv/Scripts/python.exe" ]; then
    PYTHON="$PROJECT_DIR/.venv/Scripts/python.exe"
  elif [ -x "$PROJECT_DIR/.venv/bin/python" ]; then
    PYTHON="$PROJECT_DIR/.venv/bin/python"
  elif command -v python3 >/dev/null 2>&1; then
    PYTHON="$(command -v python3)"
  elif command -v python >/dev/null 2>&1; then
    PYTHON="$(command -v python)"
  else
    error "未找到 Python，请先安装 Python 3.12+ 并创建虚拟环境 per_doc/.venv"
    exit 1
  fi
  info "Python：$PYTHON（$("$PYTHON" -V 2>&1)）"
}

check_node() {
  if ! command -v npm >/dev/null 2>&1; then
    error "未找到 npm，请先安装 Node.js 18+"
    exit 1
  fi
  NODE_BIN="$(command -v node 2>/dev/null || echo '未知')"
  info "Node：$NODE_BIN"
}

# --------------------------------------------------------------------------
# 环境配置与依赖
# --------------------------------------------------------------------------
prepare_env() {
  if [ ! -f "$ENV_FILE" ]; then
    if [ -f "$PROJECT_DIR/.env.example" ]; then
      cp "$PROJECT_DIR/.env.example" "$ENV_FILE"
      warn "已生成 .env（默认值来自 .env.example），请务必修改 PER_DOC_SECRET_KEY 与 AGENT_SERVICE_TOKEN"
    else
      error ".env 不存在，且没有 .env.example 可复制"
      exit 1
    fi
  fi

  # 两侧共享密钥必须一致 —— 不一致时内部通道会 fail-closed，
  # 表现为「智能体拿不到模型配置」，很难一眼看出原因。
  local backend_token agent_token
  backend_token="$(read_env_value "$ENV_FILE" PER_DOC_AGENT_SERVICE_TOKEN)"
  agent_token="$(read_env_value "$ENV_FILE" AGENT_SERVICE_TOKEN)"
  if [ -z "$backend_token" ] || [ -z "$agent_token" ]; then
    error "PER_DOC_AGENT_SERVICE_TOKEN 与 AGENT_SERVICE_TOKEN 不能为空（内部通道鉴权用）"
    exit 1
  fi
  if [ "$backend_token" != "$agent_token" ]; then
    error "PER_DOC_AGENT_SERVICE_TOKEN 与 AGENT_SERVICE_TOKEN 不一致 —— 智能体将无法拉取模型配置"
    exit 1
  fi
  ok "服务间共享密钥已配置且两侧一致"
}

install_deps() {
  if [ "$RUN_BACKEND" = true ] || [ "$RUN_AGENT" = true ]; then
    info "安装 Python 依赖…"
    if [ ! -d "$PROJECT_DIR/.venv" ]; then
      "$PYTHON" -m venv "$PROJECT_DIR/.venv"
      if [ -x "$PROJECT_DIR/.venv/Scripts/python.exe" ]; then
        PYTHON="$PROJECT_DIR/.venv/Scripts/python.exe"
      else
        PYTHON="$PROJECT_DIR/.venv/bin/python"
      fi
    fi
    "$PYTHON" -m pip install --upgrade pip >/dev/null 2>&1
    "$PYTHON" -m pip install -r "$PROJECT_DIR/requirements.txt"
  fi
  if [ "$RUN_FRONTEND" = true ]; then
    info "安装前端依赖…"
    (cd "$FRONTEND_DIR" && npm install)
  fi
}

# --------------------------------------------------------------------------
# 数据库准备
# --------------------------------------------------------------------------
prepare_database() {
  info "执行数据库迁移（Alembic upgrade head）…"
  (cd "$BACKEND_DIR" && "$PYTHON" -m alembic upgrade head) || {
    error "数据库迁移失败，请手动执行：cd backend && ../.venv/bin/python -m alembic upgrade head"
    exit 1
  }
  if [ "$DO_INIT_DB" = true ]; then
    info "初始化管理员账号…"
    (cd "$BACKEND_DIR" && "$PYTHON" -m scripts.init_db --admin admin) || {
      warn "管理员初始化失败（可能已存在），可忽略"
    }
  fi
}

# --------------------------------------------------------------------------
# 端口分配
# --------------------------------------------------------------------------
prepare_ports() {
  local env_port free

  # 以 .env 中的配置为准（环境变量优先）
  env_port="$(read_env_value "$ENV_FILE" PER_DOC_PORT)"
  [ -z "${PER_DOC_PORT:-}" ] && [ -n "$env_port" ] && BACKEND_PORT="$env_port"
  env_port="$(read_env_value "$ENV_FILE" AGENT_SERVICE_PORT)"
  [ -z "${AGENT_SERVICE_PORT:-}" ] && [ -n "$env_port" ] && AGENT_PORT="$env_port"
  env_port="$(read_env_value "$ENV_FILE" VITE_DEV_PORT)"
  [ -z "${VITE_DEV_PORT:-}" ] && [ -n "$env_port" ] && FRONTEND_PORT="$env_port"

  if [ "$RUN_BACKEND" = true ]; then
    if free="$(find_free_port "$BACKEND_PORT")"; then
      if [ "$free" != "$BACKEND_PORT" ]; then
        warn "后端端口 $BACKEND_PORT 已被占用，改用 $free"
        BACKEND_PORT="$free"
      fi
    else
      error "找不到可用后端端口（从 $BACKEND_PORT 起连续 $MAX_PORT_TRY 个均被占用）"
      exit 1
    fi
  fi

  if [ "$RUN_AGENT" = true ]; then
    if free="$(find_free_port "$AGENT_PORT")"; then
      if [ "$free" != "$AGENT_PORT" ]; then
        warn "智能体端口 $AGENT_PORT 已被占用，改用 $free"
        AGENT_PORT="$free"
      fi
    else
      error "找不到可用智能体端口（从 $AGENT_PORT 起连续 $MAX_PORT_TRY 个均被占用）"
      exit 1
    fi
  fi

  if [ "$RUN_FRONTEND" = true ]; then
    if free="$(find_free_port "$FRONTEND_PORT")"; then
      if [ "$free" != "$FRONTEND_PORT" ]; then
        warn "前端端口 $FRONTEND_PORT 已被占用，改用 $free"
        FRONTEND_PORT="$free"
      fi
    else
      error "找不到可用前端端口（从 $FRONTEND_PORT 起连续 $MAX_PORT_TRY 个均被占用）"
      exit 1
    fi
  fi

  # 把实际端口同步给前端代理与智能体上游地址
  export VITE_API_TARGET="http://127.0.0.1:$BACKEND_PORT"
  export VITE_DEV_PORT="$FRONTEND_PORT"
  export AGENT_PER_DOC_BASE_URL="http://127.0.0.1:$BACKEND_PORT"
  export AGENT_SERVICE_PORT="$AGENT_PORT"
  export PER_DOC_PORT="$BACKEND_PORT"
  export PER_DOC_AGENT_BASE_URL="http://127.0.0.1:$AGENT_PORT"

  # 会话实例标识：每次启动都换新值。
  # 后端把它写进会话 Cookie，重启后浏览器里的旧 Cookie 与新值不匹配，
  # 于是判定为「未登录」—— 这就是「每次启动都要重新登录」的落地点。
  # 必须是**本次启动批次内固定**的值（uvicorn --reload 重启子进程时要一致）。
  PER_DOC_SESSION_INSTANCE_ID="$(date +%s)-$$-${RANDOM}"
  export PER_DOC_SESSION_INSTANCE_ID
}

# --------------------------------------------------------------------------
# 进程清理辅助（与旧 start.sh 一致：Windows 下按端口反查 native 进程）
# --------------------------------------------------------------------------

# 收集指定 MSYS PID 的直接子进程 PID
child_pids() {
  local pid="$1"
  [ -z "$pid" ] && return 0
  ps -W 2>/dev/null | awk -v parent="$pid" 'NR > 1 && $2 == parent { print $1 }'
}

# 结束进程及其所有子进程（先子后父），TERM 后补 KILL
kill_tree() {
  local pid="$1" child
  [ -z "$pid" ] && return 0
  for child in $(child_pids "$pid"); do
    kill_tree "$child"
  done
  kill -TERM "$pid" 2>/dev/null
}

# 查占用指定端口且处于 LISTENING 的 Windows PID
windows_pid_on_port() {
  local port="$1"
  [ -z "$port" ] && return 0
  netstat -ano 2>/dev/null \
    | awk -v port="$port" '
        $1 == "TCP" && ($4 == "LISTENING" || $4 == "侦听") {
          n = split($2, parts, ":")
          if (parts[n] == port) { print $NF; exit }
        }'
}

# 跨平台查「占用指定端口的监听进程 PID」
pid_on_port() {
  local port="$1"
  [ -z "$port" ] && return 0
  if [ "$IS_WINDOWS" = true ]; then
    windows_pid_on_port "$port"
    return 0
  fi
  if command -v ss >/dev/null 2>&1; then
    ss -ltnp 2>/dev/null \
      | awk -v port="$port" '
          $4 ~ (":" port "$") {
            if (match($0, /pid=[0-9]+/)) { print substr($0, RSTART + 4, RLENGTH - 4); exit }
          }'
  elif command -v lsof >/dev/null 2>&1; then
    lsof -ti "tcp:${port}" -sTCP:LISTEN 2>/dev/null | head -n 1
  fi
}

# 把 MSYS PID 映射为 Windows PID
msys_to_windows_pid() {
  local pid="$1"
  [ -z "$pid" ] && return 0
  ps -W 2>/dev/null | awk -v p="$pid" 'NR > 1 && $1 == p { print $4; exit }'
}

# 按 Windows PID 强杀进程树
taskkill_tree() {
  local pid="$1" label="$2" status output
  [ -z "$pid" ] && return 0
  output="$(taskkill //F //T //PID "$pid" 2>&1)"
  status=$?
  if [ "$status" -eq 0 ]; then
    info "已结束 $label（Windows PID $pid）"
  elif printf '%s' "$output" | grep -qiE 'not found|没有找到进程|no running instance'; then
    info "$label（Windows PID $pid）已不在运行"
  else
    warn "结束 $label（Windows PID $pid）失败：$output"
  fi
  return 0
}

# Windows 兜底强杀：按端口反查 native 进程并 taskkill
force_kill_windows() {
  local pid winpid port
  for pid in "$@"; do
    [ -z "$pid" ] && continue
    winpid="$(msys_to_windows_pid "$pid")"
    if [ -n "$winpid" ]; then
      taskkill_tree "$winpid" "服务进程树"
    fi
  done
}

# 收尾校验：确认端口真的释放了
verify_ports_released() {
  local port pid label leaked=0
  for pair in "$STARTED_BACKEND_PORT:后端" "$STARTED_AGENT_PORT:智能体" "$STARTED_FRONTEND_PORT:前端"; do
    port="${pair%%:*}"
    label="${pair##*:}"
    [ -z "$port" ] && continue
    pid="$(pid_on_port "$port")"
    if [ -n "$pid" ]; then
      leaked=1
      warn "$label端口 $port 仍被占用（PID $pid），请手动执行：taskkill //F //T //PID $pid"
    fi
  done
  return $leaked
}

# --------------------------------------------------------------------------
# 启动各服务
# --------------------------------------------------------------------------
start_backend() {
  info "启动后端（FastAPI，:$(read_env_value "$ENV_FILE" PER_DOC_PORT)→$BACKEND_PORT）…"
  : > "$LOG_DIR/backend.log"
  if [ "$USE_RELOAD" = true ]; then
    (
      cd "$BACKEND_DIR" || exit 1
      exec "$PYTHON" -m uvicorn app.main:app \
        --host "${PER_DOC_HOST:-127.0.0.1}" --port "$BACKEND_PORT" --reload
    ) >> "$LOG_DIR/backend.log" 2>&1 &
  else
    (
      cd "$BACKEND_DIR" || exit 1
      exec "$PYTHON" -m uvicorn app.main:app \
        --host "${PER_DOC_HOST:-127.0.0.1}" --port "$BACKEND_PORT"
    ) >> "$LOG_DIR/backend.log" 2>&1 &
  fi
  local pid=$!
  echo "$pid" > "$RUN_DIR/backend.pid"
  STARTED_BACKEND_PORT="$BACKEND_PORT"
  STARTED_ANY=true
  wait_for_port "后端" "$BACKEND_PORT" 40 "$pid" "$LOG_DIR/backend.log" || {
    "$PROJECT_DIR/stop.sh" >/dev/null 2>&1 || true
    exit 1
  }
}

start_agent() {
  info "启动智能体服务（:8382→$AGENT_PORT）…"
  : > "$LOG_DIR/agent.log"
  (
    cd "$AGENT_DIR" || exit 1
    exec "$PYTHON" -m uvicorn app.main:app \
      --host "${AGENT_SERVICE_HOST:-127.0.0.1}" --port "$AGENT_PORT"
  ) >> "$LOG_DIR/agent.log" 2>&1 &
  local pid=$!
  echo "$pid" > "$RUN_DIR/agent.pid"
  STARTED_AGENT_PORT="$AGENT_PORT"
  STARTED_ANY=true
  wait_for_port "智能体" "$AGENT_PORT" 40 "$pid" "$LOG_DIR/agent.log" || {
    "$PROJECT_DIR/stop.sh" >/dev/null 2>&1 || true
    exit 1
  }
}

start_frontend() {
  info "启动前端（Vite，:$FRONTEND_PORT）…"
  : > "$LOG_DIR/frontend.log"
  (
    cd "$FRONTEND_DIR" || exit 1
    exec npm run dev -- --port "$FRONTEND_PORT" --strictPort
  ) >> "$LOG_DIR/frontend.log" 2>&1 &
  local pid=$!
  echo "$pid" > "$RUN_DIR/frontend.pid"
  STARTED_FRONTEND_PORT="$FRONTEND_PORT"
  STARTED_ANY=true
  wait_for_port "前端" "$FRONTEND_PORT" 40 "$pid" "$LOG_DIR/frontend.log" || {
    "$PROJECT_DIR/stop.sh" >/dev/null 2>&1 || true
    exit 1
  }
}

# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
main() {
  check_python
  [ "$RUN_FRONTEND" = true ] && check_node
  prepare_env

  if [ "$DO_INSTALL" = true ]; then
    install_deps
  fi

  if [ "$FORCE_RESTART" = true ]; then
    info "正在停止已有服务…"
    "$PROJECT_DIR/stop.sh" || true
  fi

  if [ "$RUN_BACKEND" = true ]; then
    prepare_database
  fi

  prepare_ports

  if [ "$RUN_BACKEND" = true ]; then
    start_backend
  fi
  if [ "$RUN_AGENT" = true ]; then
    start_agent
  fi
  if [ "$RUN_FRONTEND" = true ]; then
    start_frontend
  fi

  echo ""
  echo "================================================================="
  echo " per_doc 全部服务启动完成"
  echo "-----------------------------------------------------------------"
  [ "$RUN_FRONTEND" = true ] && echo " 前端页面:    http://127.0.0.1:$FRONTEND_PORT"
  [ "$RUN_BACKEND" = true ]  && echo " 后端接口:    http://127.0.0.1:$BACKEND_PORT/api  (文档 /docs)"
  [ "$RUN_AGENT" = true ]    && echo " 智能体服务:  http://127.0.0.1:$AGENT_PORT  (健康检查 /health)"
  echo " 日志目录:    $LOG_DIR/{backend,agent,frontend}.log"
  echo " PID 目录:    $RUN_DIR/{backend,agent,frontend}.pid"
  echo "================================================================="
  echo ""

  if [ "$DAEMON_MODE" = true ]; then
    echo "后台运行中。查看日志：tail -f logs/*.log    停止全部服务：./stop.sh"
    exit 0
  fi

  # 前台模式：聚合日志 + Ctrl+C 一键停止
  TAIL_FILES=()
  [ "$RUN_BACKEND" = true ]  && TAIL_FILES+=("$LOG_DIR/backend.log")
  [ "$RUN_AGENT" = true ]    && TAIL_FILES+=("$LOG_DIR/agent.log")
  [ "$RUN_FRONTEND" = true ] && TAIL_FILES+=("$LOG_DIR/frontend.log")

  cleanup_foreground() {
    echo ""
    info "收到退出信号，正在停止全部服务…"
    "$PROJECT_DIR/stop.sh" >/dev/null 2>&1 || true
    ok "全部服务已停止。"
    exit 0
  }
  trap cleanup_foreground INT TERM

  if [ "${#TAIL_FILES[@]}" -gt 0 ]; then
    tail -n 20 -f "${TAIL_FILES[@]}" &
    TAIL_PID=$!
    wait "$TAIL_PID" || true
  else
    wait
  fi
}

main "$@"
