#!/bin/bash
# daily-reminder 离线部署脚本
# 目标机器无需外网：从同目录的镜像 tar 导入后直接启动。
#
#   ./deploy.sh            部署（导入镜像 + 启动）
#   ./deploy.sh send       立即手动推送一次（不等 09:00）
#   ./deploy.sh status     查看容器与机器人状态
#   ./deploy.sh web        打印 Web 管理界面地址与登录提示
#   ./deploy.sh logs       跟踪容器日志
#   ./deploy.sh stop       停止并移除容器
#
# 切换版本：IMAGE_TAG=daily-reminder:1.2.1 ./deploy.sh
set -euo pipefail
cd "$(dirname "$0")"

# 镜像标签与 compose 保持一致
IMAGE_TAG="${IMAGE_TAG:-daily-reminder:1.0.0}"
export IMAGE_TAG
IMAGE="$IMAGE_TAG"
IMAGE_TAR="daily-reminder-${IMAGE_TAG##*:}.tar"
CONTAINER_UID=10001
WEB_PORT="${WEB_PORT:-8090}"

compose() {
  if docker compose version >/dev/null 2>&1; then
    docker compose "$@"
  else
    docker-compose "$@"
  fi
}

ensure_image() {
  if docker image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "[镜像] $IMAGE 已存在"
    return
  fi
  if [ ! -f "$IMAGE_TAR" ]; then
    echo "[错误] 缺少镜像文件 $IMAGE_TAR，无法离线部署" >&2
    exit 1
  fi
  echo "[镜像] 正在从 $IMAGE_TAR 导入（本地文件，无需联网）..."
  docker load -i "$IMAGE_TAR"
  docker image inspect "$IMAGE" >/dev/null 2>&1 \
    || { echo "[错误] 导入后仍找不到 $IMAGE" >&2; exit 1; }
  echo "[镜像] 导入完成"
}

ensure_config() {
  if [ ! -f config.json ]; then
    if [ -f config.example.json ]; then
      echo "[错误] 缺少 config.json。请执行：cp config.example.json config.json 后填入密钥" >&2
    else
      echo "[错误] 缺少 config.json" >&2
    fi
    exit 1
  fi

  # 预检：容器内以 uid 10001 运行，配置文件必须对该用户可读，
  # 否则入口脚本会因权限不足直接退出并进入重启循环。
  local owner mode other
  owner=$(stat -c '%u' config.json)
  if [ "$owner" != "$CONTAINER_UID" ]; then
    if [ "$(id -u)" = "0" ]; then
      echo "[配置] 容器以 uid $CONTAINER_UID 运行，正在对齐属主..."
      chown "$CONTAINER_UID:$CONTAINER_UID" config.json
      chmod 600 config.json
      echo "[配置] 已设置为 uid:$(stat -c '%u:%g' config.json) 权限$(stat -c '%a' config.json)"
    else
      mode=$(stat -c '%a' config.json)
      other=$(( 0$mode % 10 ))
      if [ $(( other & 4 )) -eq 0 ]; then
        echo "[错误] config.json 属主为 uid $owner，且 other 无读权限；" >&2
        echo "       容器内 uid $CONTAINER_UID 将无法读取，容器会反复重启。" >&2
        echo "       请用 root 执行：chown $CONTAINER_UID:$CONTAINER_UID config.json && chmod 600 config.json" >&2
        exit 1
      fi
      echo "[配置] 属主 uid $owner，但 other 可读，容器可正常读取"
    fi
  fi

  # JSON 合法性
  if ! python3 -c "import json,sys; json.load(open(sys.argv[1], encoding='utf-8'))" config.json 2>/dev/null; then
    echo "[错误] config.json 不是合法 JSON，排查：python3 -m json.tool config.json" >&2
    exit 1
  fi

  # Web 端在线编辑配置需要写回文件
  if [ ! -w config.json ]; then
    echo "[警告] config.json 当前不可写，Web 端将无法在线保存配置（仍可查看状态与手动推送）" >&2
    echo "       修复：chown $CONTAINER_UID:$CONTAINER_UID config.json && chmod 600 config.json" >&2
  fi
  echo "[配置] $(pwd)/config.json 校验通过"
}

# 日志目录必须对容器内 uid 10001 可写，
# 否则 RotatingFileHandler 在 09:00 定时任务里会直接 PermissionError 崩溃，当天推送丢失。
ensure_logdir() {
  mkdir -p logs
  if [ "$(stat -c '%u' logs)" != "$CONTAINER_UID" ] && [ "$(id -u)" = "0" ]; then
    echo "[日志] 对齐 logs 目录属主到 uid $CONTAINER_UID"
    chown "$CONTAINER_UID:$CONTAINER_UID" logs
  fi
  chmod 755 logs
  if [ ! -w logs ] && [ "$(id -u)" != "0" ]; then
    echo "[错误] logs 目录不可写，容器内 uid $CONTAINER_UID 写日志会失败" >&2
    echo "       请执行：chown $CONTAINER_UID:$CONTAINER_UID logs && chmod 755 logs" >&2
    exit 1
  fi
  echo "[日志] $(pwd)/logs 就绪（属主 uid $(stat -c '%u' logs)）"
}

case "${1:-deploy}" in
  deploy)
    echo "=== [1/4] 检查 Docker ==="
    docker info >/dev/null 2>&1 || {
      echo "[错误] 无法连接 Docker 守护进程，请先启动 Docker" >&2; exit 1; }
    docker --version

    echo "=== [2/4] 准备镜像 ==="
    ensure_image

    echo "=== [3/4] 准备配置 ==="
    ensure_config
    ensure_logdir

    echo "=== [4/4] 启动容器 ==="
    compose up -d
    sleep 5
    compose ps
    echo
    echo "部署完成。查看日志： ./deploy.sh logs"
    echo "Web 管理界面：http://<本机IP>:${WEB_PORT}   （口令见 logs/initial-password.txt）"
    ;;

  send)
    ensure_image; ensure_config
    compose run --rm daily-reminder send
    ;;

  status)
    compose ps
    echo
    compose run --rm daily-reminder status 2>/dev/null || \
      docker exec daily-reminder python3 /app/main.py status
    ;;

  web)
    echo "Web 管理界面地址："
    echo "  本机    : http://127.0.0.1:${WEB_PORT}"
    echo "  局域网  : http://$(hostname -I 2>/dev/null | awk '{print $1}'):${WEB_PORT}"
    echo
    echo "初始访问口令："
    if [ -f logs/initial-password.txt ]; then
      echo "  $(cat logs/initial-password.txt)"
      echo "  （登录后请到「配置」页修改，修改后该文件会自动删除）"
    else
      echo "  已修改过初始口令，用当前口令登录。"
    fi
    ;;

  logs)
    compose logs -f --tail=100
    ;;

  stop)
    compose down
    echo "已停止"
    ;;

  *)
    echo "用法: ./deploy.sh [deploy|send|status|web|logs|stop]"
    exit 2
    ;;
esac
