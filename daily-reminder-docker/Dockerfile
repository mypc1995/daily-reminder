# daily-reminder 完整构建
#
# 与 daily-reminder:1.0.0 的镜像构建历史逐条对齐（由该镜像的 history 反推重建）。
# 离线可构建：依赖走本地 wheels/，不访问 PyPI。
#
#   docker build -t daily-reminder:1.2.1 .
#
# 前提：本机已有 python:3.11-slim-bookworm 镜像。
# 若本机无该基础镜像但已有 daily-reminder:1.0.0，请改用 Dockerfile.inherit。
FROM python:3.11-slim-bookworm

LABEL org.opencontainers.image.title="daily-reminder" \
      org.opencontainers.image.description="多平台天气定时推送机器人（天气+节假日倒计时+每日一句）" \
      org.opencontainers.image.source="https://github.com/mypc1995/daily-reminder"

# 时区固定 Asia/Shanghai：容器默认 UTC 会让 09:00 推送错 8 小时
ENV TZ=Asia/Shanghai \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    CONFIG_PATH=/config/config.json

# 基础镜像缺时区数据时再装（已有则跳过，避免无谓的 apt 层）
RUN if [ ! -f /usr/share/zoneinfo/Asia/Shanghai ]; then \
        apt-get update && \
        apt-get install -y --no-install-recommends tzdata ca-certificates && \
        rm -rf /var/lib/apt/lists/*; \
    fi

# 依赖离线安装：--no-index 保证构建期不碰网络
COPY wheels/ /tmp/wheels/
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-index --find-links=/tmp/wheels -r /tmp/requirements.txt \
    && rm -rf /tmp/wheels /tmp/requirements.txt

WORKDIR /app
COPY app/ /app/
COPY tests/ /app/tests/

# 入口脚本
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh

# 非 root 运行：uid 10001，与 uid 10001 的 config.json 权限模型对齐
RUN chmod +x /app/run_if_workday.sh \
    && chmod +x /usr/local/bin/entrypoint.sh \
    && mkdir -p /app/logs /config \
    && useradd --system --uid 10001 --create-home --home-dir /home/bot --shell /usr/sbin/nologin bot \
    && chown -R bot:bot /app \
    && chown bot:bot /config

USER bot
# 注意：必须用空格形式 VOLUME /app/logs。
# 写成 VOLUME [/app/logs] 时，Docker 29 的 buildkit 会把方括号当成路径的一部分，
# 生成 Volumes={"[/app/logs]":{}}，容器创建时直接报
# "invalid mount config for type volume: mount path must be absolute"。
VOLUME /app/logs

# 健康检查：Web 管理服务活着 + 配置可解析
HEALTHCHECK --interval=180s --timeout=20s --start-period=30s --retries=3 \
    CMD python3 -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:'+(__import__('os').environ.get('WEB_PORT','8090'))+'/api/session', timeout=5).status==200 else 1)" || exit 1

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD []
