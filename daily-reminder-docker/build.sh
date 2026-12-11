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
docker build -f "$DF" -t "$IMAGE" .

# ---- 打包 + 校验 ----
echo "[打包] docker save -> ${TAR}"
docker save "$IMAGE" -o "$TAR"
sha256sum "$TAR" > "${TAR}.sha256"

echo
echo "[完成] ${TAR}  $(du -h "$TAR" | cut -f1)"
echo "  校验：sha256sum -c ${TAR}.sha256"
echo "  下一步：把 ${TAR} 拷到部署目录，更新 SHA256SUMS 后 docker load -i ${TAR}"
