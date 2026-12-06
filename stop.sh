#!/usr/bin/env bash
#
# ==============================================================================
# per_doc 一键停止脚本（后端 :8281 + 智能体 :8382 + 前端 :5173）
# ==============================================================================
#
# 用法：
#   ./stop.sh            停止全部服务
#   ./stop.sh --clean    停止后顺带清理 PID 文件与日志
#
# 停止顺序：**前端 → 智能体 → 后端**
#   前端先停，避免用户还在页面上发请求打到正在关闭的后端；
#   智能体先于后端停，让它先把会话状态落库（LangGraph checkpointer）。
#
# PID 文件位于 .run/*.pid，由 start.sh 写入；
# Windows 下额外按「监听端口」反查 native 进程兜底
# （Git Bash 的 MSYS PID 与 Windows PID 是两套编号空间，taskkill 需要后者）。

set -uo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_DIR="$PROJECT_DIR/.run"
LOG_DIR="$PROJECT_DIR/logs"

CLEAN=false
for arg in "$@"; do
  case "$arg" in
    --clean) CLEAN=true ;;
    -h|--help)
      sed -n '4,16p' "$0"
      exit 0
      ;;
    *)
      echo "未知参数: $arg（使用 --help 查看用法）"
      exit 1
      ;;
  esac
done

# Windows 检测
IS_WINDOWS=false
case "$(uname -s 2>/dev/null || echo unknown)" in
  MINGW*|MSYS*|CYGWIN*|Windows_NT) IS_WINDOWS=true ;;
esac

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

# 按 Windows PID 强杀进程树
taskkill_tree() {
  local pid="$1" label="$2" status output
  [ -z "$pid" ] && return 0
  output="$(taskkill //F //T //PID "$pid" 2>&1)"
  status=$?
  if [ "$status" -eq 0 ]; then
    echo "[ OK ] 已结束 $label（Windows PID $pid）"
  elif printf '%s' "$output" | grep -qiE 'not found|没有找到进程|no running instance'; then
    echo "[ OK ] $label（Windows PID $pid）已不在运行"
  else
    echo "[WARN] 结束 $label（Windows PID $pid）失败：$output"
  fi
  return 0
}

# 结束 PID 文件记录的进程
stop_pid_file() {
  local name="$1" pid_file="$2"

  if [ ! -f "$pid_file" ]; then
    return 0
  fi

  local pid
  pid="$(cat "$pid_file" 2>/dev/null || true)"
  rm -f "$pid_file"

  if [ -z "$pid" ] || ! kill -0 "$pid" 2>/dev/null; then
    echo "[ OK ] $name 未在运行"
    return 0
  fi

  echo "[STOP] 正在停止 $name (PID $pid)..."
  # 先终止子进程（如 npm -> vite）
  pkill -TERM -P "$pid" 2>/dev/null || true
  kill -TERM "$pid" 2>/dev/null || true

  for _ in $(seq 1 10); do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "[ OK ] $name 已停止"
      return 0
    fi
    sleep 0.5
  done

  pkill -KILL -P "$pid" 2>/dev/null || true
  kill -KILL "$pid" 2>/dev/null || true
  echo "[ OK ] $name 已强制停止"
  return 0
}

# --------------------------------------------------------------------------
# 按 PID 文件停止（前端 → 智能体 → 后端）
# --------------------------------------------------------------------------
stop_pid_file "前端"       "$RUN_DIR/frontend.pid"
stop_pid_file "智能体服务" "$RUN_DIR/agent.pid"
stop_pid_file "后端"       "$RUN_DIR/backend.pid"

# --------------------------------------------------------------------------
# Windows 兜底：按端口反查残留的 native 监听进程
#
# 为什么需要：Git Bash 里存在两套 PID 空间 ——
#   - `ps` / `$!` 看到的是 MSYS PID；
#   - `taskkill` 需要的是 Windows PID（任务管理器里的号）。
# 两者数值不同，直接把 MSYS PID 传给 taskkill 会报「找不到进程」。
# 真正在提供服务的是「监听端口的那个 native 进程」
# （vite 的 node.exe、uvicorn reloader 的子进程），按端口反查才能一击命中。
# --------------------------------------------------------------------------
if [ "$IS_WINDOWS" = true ]; then
  for spec in "前端:5173" "智能体服务:8382" "后端:8281"; do
    label="${spec%%:*}"
    port="${spec##*:}"
    winpid="$(windows_pid_on_port "$port")"
    if [ -n "$winpid" ]; then
      taskkill_tree "$winpid" "$label（端口 $port）"
    fi
  done
fi

# --------------------------------------------------------------------------
# 兜底清理：按命令行特征清理仍残留在本项目目录下的进程
# --------------------------------------------------------------------------
pkill -f "$PROJECT_DIR/backend" 2>/dev/null || true
pkill -f "$PROJECT_DIR/agent" 2>/dev/null || true

if [ "$CLEAN" = true ]; then
  rm -f "$RUN_DIR"/*.pid 2>/dev/null || true
  rm -f "$LOG_DIR"/*.log 2>/dev/null || true
  echo "[CLEAN] 已清理 PID 文件与日志"
fi

echo "[DONE] per_doc 全部服务已停止。"