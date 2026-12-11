#!/bin/sh
# 容器入口脚本
#   默认（无参数）  -> 启动 Web 管理服务（内含调度线程），作为 PID 1
#   test / send     -> 立即执行一次完整推送（不常驻）
#   status          -> 打印机器人状态
#   其他参数        -> 原样 exec，便于排障
set -e

APP_DIR=/app
CONFIG_PATH="${CONFIG_PATH:-/config/config.json}"
WEB_HOST="${WEB_HOST:-0.0.0.0}"
WEB_PORT="${WEB_PORT:-8090}"
CONTAINER_UID="$(id -u)"

check_config() {
  if [ ! -e "$CONFIG_PATH" ]; then
    echo "[entrypoint] 错误：未找到配置文件 $CONFIG_PATH" >&2
    echo "[entrypoint] 修复：把宿主机 config.json 挂载到容器的 $CONFIG_PATH" >&2
    echo "[entrypoint]      （docker-compose.yml 已含该 volume，请确认宿主机目录下确有 config.json）" >&2
    exit 1
  fi

  # 非 root 运行时，最常见的失败原因是宿主机配置文件权限过严
  if [ ! -r "$CONFIG_PATH" ]; then
    echo "[entrypoint] 错误：配置文件存在，但容器内当前用户无读取权限" >&2
    echo "[entrypoint]       路径    : $CONFIG_PATH" >&2
    echo "[entrypoint]       当前身份 : uid=$CONTAINER_UID ($(id -un 2>/dev/null || echo '?'))" >&2
    echo "[entrypoint] 修复方案（任选其一）：" >&2
    echo "[entrypoint]   1) 宿主机执行：chown 10001:10001 config.json && chmod 600 config.json" >&2
    echo "[entrypoint]   2) 放宽权限  ：chmod 644 config.json（安全性较低）" >&2
    echo "[entrypoint]   3) 以宿主用户运行：在 docker-compose.yml 中设置 user: \"\$(id -u):\$(id -g)\"" >&2
    exit 1
  fi

  if ! python3 -c "import json,sys; json.load(open(sys.argv[1], encoding='utf-8'))" "$CONFIG_PATH"; then
    echo "[entrypoint] 错误：配置文件不是合法 JSON -> $CONFIG_PATH" >&2
    echo "[entrypoint] 排查：python3 -m json.tool $CONFIG_PATH" >&2
    exit 1
  fi
}

# Web 管理界面的在线配置编辑需要把配置写回文件。
# 不可写时不阻断启动：界面仍可看状态、手动推送，只是改不了配置。
check_config_writable() {
  if [ ! -w "$CONFIG_PATH" ]; then
    echo "[entrypoint] 警告：配置文件不可写，Web 端无法在线保存配置" >&2
    echo "[entrypoint]       路径    : $CONFIG_PATH" >&2
    echo "[entrypoint]       当前身份 : uid=$CONTAINER_UID ($(id -un 2>/dev/null || echo '?'))" >&2
    echo "[entrypoint] 修复：宿主机执行 chown 10001:10001 config.json && chmod 600 config.json" >&2
    echo "[entrypoint]       并确认 docker-compose.yml 中的挂载没有 :ro" >&2
  fi
}

# 日志目录不可写时，定时任务会在 09:00 静默崩溃（RotatingFileHandler 抛 PermissionError）。
# 这里在启动阶段就把它变成显式报错。
check_logdir() {
  LOG_DIR="${LOG_DIR:-/app/logs}"
  if [ ! -d "$LOG_DIR" ]; then
    echo "[entrypoint] 错误：日志目录不存在 $LOG_DIR" >&2
    echo "[entrypoint] 修复：在 docker-compose.yml 中挂载 ./logs:/app/logs" >&2
    exit 1
  fi
  if ! touch "$LOG_DIR/.write-test" 2>/dev/null; then
    echo "[entrypoint] 错误：日志目录不可写，定时推送会失败" >&2
    echo "[entrypoint]       目录    : $LOG_DIR" >&2
    echo "[entrypoint]       当前身份 : uid=$CONTAINER_UID ($(id -un 2>/dev/null || echo '?'))" >&2
    echo "[entrypoint] 修复：宿主机执行 chown 10001:10001 logs && chmod 755 logs" >&2
    exit 1
  fi
  rm -f "$LOG_DIR/.write-test"
}

case "${1:-}" in
  test|send|status|daemon)
    check_config
    check_logdir
    echo "[entrypoint] 单次执行: main.py $1"
    exec python3 "$APP_DIR/main.py" "$1"
    ;;
  scheduler|"")
    check_config
    check_logdir
    check_config_writable
    echo "[entrypoint] 容器时区    : ${TZ:-未设置}"
    echo "[entrypoint] 当前时间    : $(date '+%Y-%m-%d %H:%M:%S %Z')"
    echo "[entrypoint] 配置文件    : $CONFIG_PATH"
    echo "[entrypoint] 运行身份    : uid=$CONTAINER_UID ($(id -un 2>/dev/null || echo '?'))"
    echo "[entrypoint] Web 管理界面: http://${WEB_HOST}:${WEB_PORT}"
    exec python3 "$APP_DIR/web.py"
    ;;
  *)
    exec "$@"
    ;;
esac
