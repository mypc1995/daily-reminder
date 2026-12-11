#!/bin/bash
# 在目标 Linux 机器上构建并打包 daily-reminder 镜像。
#
#   ./build.sh              # 构建 + 打包 + 生成校验文件
#   VERSION=1.2.0 ./build.sh
#
# 构建方式自动二选一：
#   1) 本机有 python:3.11-slim-bookworm  -> 走 Dockerfile（完整构建，不联网装依赖）
#   2) 否则本机有 daily-reminder:1.0.0  -> 走 Dockerfile.inherit（离线继承构建）
#   3) 都没有 -> 报错退出
set -euo pipefail
cd "$(dirname "$0")"

VERSION="${VERSION:-1.1.0}"
IMAGE="daily-reminder:${VERSION}"
TAR="daily-reminder-${VERSION}.tar"
BASE="python:3.11-slim-bookworm"
OLD="daily-reminder:1.0.0"

# ---- 选构建方式 ----
if docker image inspect "$BASE" >/dev/null 2>&1; then
  DF="Dockerfile"
  MODE="完整构建（基础镜像 ${BASE}）"
elif docker image inspect "$OLD" >/dev/null 2>&1; then
  DF="Dockerfile.inherit"
  MODE="离线继承构建（基于 ${OLD}）"
else
  echo "[错误] 本机既没有 ${BASE}，也没有 ${OLD}，无法构建。" >&2
  echo "       请先 docker load 旧镜像，或 docker pull ${BASE}。" >&2
  exit 1
fi

echo "[构建] 版本 ${VERSION} ｜ 方式：${MODE}"

# ---- 构建 ----
docker build --provenance=false -f "$DF" -t "$IMAGE" .

# ---- 产物自检 ----
# buildkit 可能把 VOLUME [/app/logs] 解析成字面量路径 "/app/logs"，
# 生成一个创建不出容器的镜像。这里显式校验，不合格就当场失败，
# 绝不把坏镜像打成 tar 交付出去。
VOL=$(docker image inspect "$IMAGE" --format '{{json .Config.Volumes}}')
EP=$(docker image inspect "$IMAGE" --format '{{json .Config.Entrypoint}}')
if [ "$VOL" != '{"/app/logs":{}}' ]; then
  echo "[错误] 镜像 Volumes 声明异常: $VOL" >&2
  echo "       期望 {\"/app/logs\":{}}；检查 Dockerfile 是否写成了 VOLUME [/app/logs]" >&2
  exit 1
fi
if [ "$EP" != '["/usr/local/bin/entrypoint.sh"]' ]; then
  echo "[错误] 镜像 Entrypoint 异常: $EP" >&2
  exit 1
fi
echo "[自检] Volumes / Entrypoint 正常"

# ---- 打包 + 校验 ----
echo "[打包] docker save -> ${TAR}"
docker save "$IMAGE" -o "$TAR"
sha256sum "$TAR" > "${TAR}.sha256"

# 打包后再验一次：确认 save 出来的 tar 里配置没被改坏
docker load -i "$TAR" >/dev/null
LOADED=$(docker image inspect "$IMAGE" --format '{{json .Config.Volumes}}')
if [ "$LOADED" != '{"/app/logs":{}}' ]; then
  echo "[错误] docker save/load 往返后 Volumes 声明异常: $LOADED" >&2
  exit 1
fi
echo "[自检] save/load 往返后配置正常"

echo
echo "[完成] ${TAR}  $(du -h "$TAR" | cut -f1)"
echo "  校验：sha256sum -c ${TAR}.sha256"
echo "  下一步：把 ${TAR} 拷到部署目录，更新 SHA256SUMS 后 docker load -i ${TAR}"
