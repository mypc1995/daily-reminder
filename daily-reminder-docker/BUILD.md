# daily-reminder 构建上下文

本目录是 `daily-reminder` 的**镜像构建上下文**。在 v1.1.0 之前，项目的全部源代码只存在于
`daily-reminder-1.0.0.tar` 镜像内部，无法修改、无法版本管理、无法重建。

v1.1.0 起，`web.py` 接管了定时调度，**supercronic 与 crontab 已从镜像中移除**。

## 目录内容

| 路径 | 来源 | 说明 |
|------|------|------|
| `app/` | 镜像层 `248531975` + 新增 | 应用模块 14 个（字节级还原）+ `web.py` / `pidlock.py` / `webui/` |
| `tests/` | 新增 | 节假日与推送判定的回归测试（纯标准库，容器内可直接跑） |
| `docker/entrypoint.sh` | 镜像层 `240cd656` + 改造 | 容器入口脚本，scheduler 分支改为启动 `web.py` |
| `wheels/` | 镜像层 `0056e721` | 6 个离线 wheel：requests / lunardate / urllib3 / certifi / idna / charset_normalizer |
| `requirements.txt` | 镜像层 `a7254f0b` | 构建期 pip 安装清单 |
| `Dockerfile` | 由镜像 `history` 反推重建 | 完整构建，与原镜像 29 步历史逐条对齐 |
| `Dockerfile.inherit` | 新增 | 离线继承构建，以 `daily-reminder:1.0.0` 为底 |
| `build.sh` | 新增 | 目标机上的构建 + 打包脚本 |

### v1.1.0 的镜像结构变化

| 项 | v1.0.0 | v1.1.0 |
|----|--------|--------|
| PID 1 | supercronic（跑 crontab） | `web.py`（HTTP 服务 + 调度线程同进程） |
| 调度来源 | `/etc/daily-reminder.crontab` | `config.json` 的 `send_time`，20 秒轮询 |
| 启停 / 改时刻 | 需改 crontab 并重启容器 | Web 端即时生效，无需重启 |
| `/usr/local/bin/supercronic` | 14MB | 已移除 |
| `/etc/daily-reminder.crontab` | 有 | 已移除 |
| HEALTHCHECK | 导入 `main` 模块 | 请求 `/api/session` 探活 |
| 镜像 tar 体积 | 161MB | 48MB |

`app/run_if_workday.sh` 保留在镜像里，供宿主机 cron 兜底使用（它调的是同一套 `holiday_manager`）。

## 还原方法与可核验性

镜像 tar 是 OCI 格式，`manifest.json` 列出 15 层，`blobs/sha256/*` 每个都是一层 gzip tar。
本目录的文件全部用 `tar -x` 从对应层直接取出，**未经任何重新编码**。

v1.0.0 的 17 个文件（14 个模块 + entrypoint + crontab + requirements）逐一比对 sha256，
与镜像层内文件**完全一致**。

> 注：原 `manifest.json` 的 `Layers` 数组中，`7b8c826c`（supercronic 的 COPY 与 chmod
> 两步）出现了两次。两次应用的是同一层内容，重复应用不改变文件；此现象为原始
> `docker save` 的产物，未在带 Docker 的环境实测加载行为。

## 构建

### ⚠️ 一个必须知道的坑：VOLUME 的写法

Docker 29 的 buildkit **不支持** `VOLUME [/app/logs]` 的 JSON 数组写法，会把方括号当成路径的一部分：

```json
"Volumes": { "[/app/logs]": {} }     // 错
"Volumes": { "/app/logs": {} }       // 对
```

错误的写法不会在构建时报错，而是等到 `docker compose up` 时才炸：

```
Error response from daemon: invalid mount config for type "volume":
invalid mount path: '[/app/logs]' mount path must be absolute
```

而且这个坏镜像能被正常 `docker save` 成 tar —— 也就是说**离线包会被打成一个装不起来的镜像**，
要等到目标机部署时才暴露。

因此 `build.sh` 在打包前后各做一次配置自检（`Volumes` 与 `Entrypoint`），
不合格当场退出，绝不产出坏包。`CMD []` 在同一版本下会被解析成 `Cmd: null`，
语义等价于「无命令」，入口脚本会以无参模式启动调度，符合预期。

### 方式一：完整构建（推荐，用于长期维护）

需要本机已有 `python:3.11-slim-bookworm` 镜像：

```bash
docker pull python:3.11-slim-bookworm       # 离线环境先 docker load 基础镜像
VERSION=1.2.1 ./build.sh
```

### 方式二：离线继承构建（目标机无基础镜像时）

目标机已经 `docker load` 过 `daily-reminder:1.0.0` 即可，**完全不需要联网**：

```bash
VERSION=1.2.1 ./build.sh      # 脚本检测不到基础镜像时自动走 Dockerfile.inherit
```

继承构建只替换 `/app` 下的应用代码，Python 运行时、pip 依赖、entrypoint、`bot` 用户
全部沿用旧镜像；旧镜像里的 supercronic 与 crontab 会在继承层里被删掉。

### 手动构建

```bash
docker build -t daily-reminder:1.2.1 .                                    # 完整
docker build -f Dockerfile.inherit -t daily-reminder:1.2.1 .               # 继承
docker save daily-reminder:1.2.1 -o daily-reminder-1.2.1.tar
```

## 部署到目标机

```bash
# 1. 传输
scp daily-reminder-1.2.1.tar root@目标机:/opt/daily-reminder/

# 2. 校验
cd /opt/daily-reminder
sha256sum daily-reminder-1.2.1.tar

# 3. 导入镜像
docker load -i daily-reminder-1.2.1.tar

# 4. 切版本号后重建容器
export IMAGE_TAG=daily-reminder:1.2.1
docker compose up -d --force-recreate daily-reminder

# 5. 放通 Web 管理端口（容器内 8090）
firewall-cmd --permanent --add-port=8090/tcp && firewall-cmd --reload

# 6. 验证
docker compose ps                 # 应为 healthy
curl -s http://127.0.0.1:8090/api/session
tail -f logs/dingtalk_bot.log
```

回滚：`export IMAGE_TAG=daily-reminder:1.0.0 && docker compose up -d --force-recreate daily-reminder`

## 配置写回的一个坑

`config.json` 通常是**单文件 bind-mount**。这种情况下：

- `/config` 目录未必对 uid 10001 可写 → 临时文件建不出来
- 目标文件本身是挂载点 → `os.replace()` 必然 `EBUSY`

所以 `ConfigManager.save_config()` 的策略是：**先尝试原子替换，失败则退回「备份 + 原地写入」**，
备份落在可写的 `logs/config.json.bak`。不要把 `save_config` 改回单纯的 `os.replace`。

## 节假日数据的两层来源

| 来源 | 位置 | 生效条件 |
|------|------|---------|
| 内置表 | `app/holiday.py` 的 `_HOLIDAYS_BY_YEAR` / `_WORKDAYS_BY_YEAR` | `config.json` 里没有 `holidays` / `workdays` |
| 自定义表 | `config.json` 的 `holidays` / `workdays` | 只要存在就覆盖内置表 |

Web 端「节假日」页签保存时写入的是 `config.json`，所以运维改放假安排不必重建镜像。
`config.json` 里的格式：

```json
{
  "holidays": {
    "2027": { "春节": { "start": "2027-02-05", "end": "2027-02-13" } }
  },
  "workdays": { "2027": ["2027-01-31", "2027-02-14"] }
}
```

节日也接受逐日列表写法 `{"元旦": ["2027-01-01", "2027-01-02"]}`。
解析入口是 `holiday.py` 的 `_parse_holidays()` / `_parse_workdays()`。

一般配置保存（`PUT /api/config`）不会动这两张表——它们不在 `CONFIG_PLAIN_FIELDS` 里。

## 修改代码后的验证清单

1. `docker build` 通过
2. 容器起得来且健康检查为 `healthy`（`docker compose ps`）
3. 回归测试通过：
   ```bash
   docker exec daily-reminder python3 /app/tests/test_holiday.py
   ```
4. `./deploy.sh send` 手动推一次，看 `logs/dingtalk_bot.log` 的「消息发送完成」
5. `docker compose exec daily-reminder python3 /app/main.py status` 输出正常
6. 打开 `http://<目标机IP>:8090` 登录，仪表盘状态与实际一致
7. 确认 `logs/cron.log` 或 `logs/dingtalk_bot.log` 次日 09:00 有真实推送记录
