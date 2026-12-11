# daily-reminder 离线部署包

多平台天气定时推送机器人。每个工作日 09:00，把「天气 + 节假日倒计时 + 每日一句」推送到钉钉群。

**v1.1.0 起内置 Web 管理界面**：浏览器里看状态、手动推送、改配置、启停定时任务，无需改文件重启容器。

本包**完全离线**：镜像 tar 内已包含 Python 运行时、全部依赖和 Web 管理服务，目标机器无需任何外网访问。

---

## 包内容

| 文件 | 说明 |
|------|------|
| `daily-reminder-1.0.0.tar` | 镜像包（约 165MB），`docker load` 导入 |
| `docker-compose.yml` | 编排定义 |
| `deploy.sh` | 一键部署 / 运维脚本 |
| `config.example.json` | 配置模板，**需复制为 `config.json` 并填入真实密钥** |
| `SHA256SUMS` | 校验文件，用于确认传输完整 |
| `daily-reminder-docker/` | **源码工程**（应用代码 + Dockerfile + 离线构建上下文） |

---

## Web 管理界面

| 项目 | 值 |
|------|-----|
| 地址 | `http://<目标机IP>:8090` |
| 初始口令 | `logs/initial-password.txt`（首次启动自动生成） |
| 认证 | 全站口令登录，PBKDF2 哈希存储，明文不落盘 |

功能：

- **仪表盘** —— 运行状态、调度开关、下次推送时刻、今日是否工作日、最近一次推送结果
- **立即推送** —— 手动触发一次，不等 09:00
- **配置在线编辑** —— 城市、推送时刻、平台开关、密钥与 Webhook、重试参数；密钥回显为掩码，原样保留即不修改
- **节假日表编辑** —— 法定节假日与调休补班日可直接在页面上增删改，保存后立即生效
- **定时任务启停** —— 启停立即生效，改推送时刻不需要重启容器

改完配置点击保存即写入 `config.json` 并重载机器人实例，无需重启容器。

### 节假日表（法定假日 / 调休补班）

页面上维护两张表，规则是**法定节假日不推送、调休补班日照常推送**：

| 表 | 作用 | 例子 |
|----|------|------|
| 法定节假日 | 填开始与结束日期，系统逐日展开；这些日期不推送 | 国庆节 2026-10-01 ~ 2026-10-07 |
| 调休补班日 | 单独日期；即使落在周六周日也要推送 | 2026-10-10 |

数据来源有两种，页面顶部会标明：

- **内置表** —— `holiday.py` 里预置的 2026 / 2027 安排（来自国务院办公厅通知）
- **自定义** —— 在页面上改过之后，以 `config.json` 里的 `holidays` / `workdays` 为准

想退回内置表，点「恢复内置表」即可。校验会拦住非法日期、跨年日期，
以及"补班日与法定假日撞车"这种自相矛盾的配置。

```bash
./deploy.sh web      # 打印访问地址与当前口令
```

> Web 端要保存配置，`config.json` 必须对容器内 uid 10001 **可写**。
> `docker-compose.yml` 中该挂载不能带 `:ro`。

---

## 部署步骤

### 1. 拷贝整个目录到目标机器

```bash
scp -r daily-reminder-offline/ root@目标机器:/opt/
```

### 2. 校验文件完整性（可选但建议）

```bash
cd /opt/daily-reminder-offline
sha256sum -c SHA256SUMS
```

### 3. 准备配置

```bash
cp config.example.json config.json
vi config.json      # 填入高德 API Key、钉钉 Webhook 与加签密钥
```

至少需要填这三项，否则启动即报错退出：

- `amap_api_key` —— 高德开放平台 Web 服务 Key
- `dingtalk_webhook` —— 钉钉自定义机器人 Webhook
- `dingtalk_secret` —— 钉钉加签密钥（`SEC` 开头；未开启加签可留空）

### 4. 一键部署

```bash
chmod +x deploy.sh
./deploy.sh
```

脚本会依次：检查 Docker → 从本地 tar 导入镜像 → 校验配置 → 启动容器。

**首次部署不需要联网。**

---

## 运维命令

```bash
./deploy.sh send      # 立即手动推送一次，不等 09:00
./deploy.sh status    # 查看容器状态与机器人状态
./deploy.sh web       # Web 管理界面地址与口令
./deploy.sh logs      # 跟踪容器日志
./deploy.sh stop      # 停止并移除容器
```

改配置后重启生效：

```bash
docker compose restart daily-reminder
```

> 业务日志不写容器 stdout，看这里：`tail -f logs/dingtalk_bot.log`、`tail -f logs/cron.log`。

---

## 关键设计

**时区**：镜像内置 `TZ=Asia/Shanghai`。容器默认 UTC 会让推送时刻错 8 小时，这是定时类容器最常见的坑。

**密钥不进镜像**：`config.json` 以挂载方式注入 `/config/config.json`，改密钥不用重建镜像，也不会随镜像分发。

**调度**：由 `web.py` 内的调度线程接管（v1.1.0 起），与 Web 管理服务同进程。启停与改推送时刻立即生效，不再依赖外部 cron。

**推送日判定**（`holiday.py`，规则有回归测试覆盖）：

| 日子 | 是否推送 |
|------|---------|
| 调休补班日（国办安排里"某日上班"，常落在周六周日） | **推送** |
| 法定节假日（含落在周一至周五的） | **不推送** |
| 普通周一至周五 | 推送 |
| 普通周六周日 | 不推送 |

**非 root**：容器内以 uid 10001 运行。

**推送互斥**：定时调度、手动推送、`deploy.sh send` 共用同一把 PID 锁（`app/pidlock.py`），并发时后到者跳过，不会重复刷屏。

**零第三方依赖**：Web 服务用 Python 标准库 `http.server` 实现，前端是原生 HTML/CSS/JS。整个镜像只依赖 `requests` 与 `lunardate` 两个第三方包，镜像 tar 体积因此保持在可控范围。

---

## 注意事项

1. **节假日表每年都要核对一次**。`holiday.py` 里的内置表来自国务院办公厅通知：
   - 2026：国办发明电〔2025〕7号
   - 2027：国办发明电〔2026〕10号

   国办通常在每年 11 月底发布次年安排。**现在有两种改法**：
   - 直接在 Web 管理台的「节假日」页签里改（推荐，改完立即生效，不用重建镜像）
   - 或者改 `holiday.py` 里的 `_HOLIDAYS_BY_YEAR` / `_WORKDAYS_BY_YEAR` 后重建镜像

   改完跑一遍回归测试确认：

   ```bash
   docker exec daily-reminder python3 /app/tests/test_holiday.py
   ```

2. **配置文件权限**：容器内以 uid 10001 运行，`config.json` 必须对该用户可读**且可写**（Web 端要写回）。
   `deploy.sh` 以 root 执行时会自动 `chown 10001:10001` + `chmod 600`；手动设置则用：
   ```bash
   chown 10001:10001 config.json && chmod 600 config.json
   ```
   若既不改属主也不给 other 读权限，入口脚本会明确报「无读取权限」并退出，不会静默重启。

3. **「近期节假日」倒计时跨年正常**。12 月底会提前显示下一年元旦与春节的倒计时，不会再显示「无」。

4. **AQI 恒为「未知」**。项目从高德 `weatherInfo` 的 `lives` 接口取 `aqi` 字段，但该接口不返回此字段。要显示真实空气质量需另行接入高德 air 接口。

5. **不要使用 `main.py daemon` 模式**。该模式存在缺陷：`guardian.py` 会以无参数方式拉起 `main.py`，而 `main.py` 无参数时会立即发送一次并退出，被守护进程反复拉起，最终每小时发满 5 次后放弃。容器默认走 Web 调度路径，不涉及此问题。

6. **改配置后旧的机器人实例会被重建**。Web 端保存配置后立即重载，但已发出的消息不受影响。

---

## 离线重建镜像（可选）

源码工程在 `daily-reminder-docker/`，构建上下文保留了本地 wheel，构建过程不需要联网：

```bash
cd daily-reminder-docker
VERSION=1.1.0 ./build.sh
```

脚本会自动选择构建方式：本机有 `python:3.11-slim-bookworm` 走完整构建，否则用已有的 `daily-reminder:1.0.0` 做离线继承构建。
详细说明见 `daily-reminder-docker/BUILD.md`。
