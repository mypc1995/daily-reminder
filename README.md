<h1 align="center">daily-reminder</h1>

<p align="center">
  一个跑在内网、只依赖两个第三方包的天气定时推送机器人<br>
  自带 Web 管理台 · 镜像自带全部依赖 · 法定节假日自动静默
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white" alt="Python 3.11">
  <img src="https://img.shields.io/badge/Docker-linux%2Famd64-2496ED?logo=docker&logoColor=white" alt="Docker linux/amd64">
  <img src="https://img.shields.io/badge/%E7%AC%AC%E4%B8%89%E6%96%B9%E4%BE%9D%E8%B5%96-2%20%E4%B8%AA-success" alt="两个第三方依赖">
  <img src="https://img.shields.io/badge/%E7%A6%BB%E7%BA%BF%E5%AE%89%E8%A3%85-%E9%9B%B6%E5%A4%96%E7%BD%91-success" alt="离线安装，零外网拉包">
  <img src="https://img.shields.io/badge/tests-15%20passed-brightgreen" alt="15 项测试">
  <img src="https://img.shields.io/badge/License-MIT-yellow" alt="License MIT">
</p>

---

每个工作日早上 09:00，把当天**天气**、**节假日倒计时**、**每日一句**推送到钉钉群；法定节假日不打扰，调休补班日照常推送。管理台在浏览器里，改城市、改时刻、改密钥、启停定时任务都不用再碰配置文件。

## 播报长什么样

天气部分取高德天气查询的**实况**与**逐日预报**两档。这两档在接口里是互斥的（`extensions=base` 只给实况、`all` 只给预报），所以按城市各请求一次；任一档失败就降级播报，不会整体失败。

```
**上海** · 雾 · 6℃ · 湿度 85% · 12:31 发布
- 今日 阴 · 5~9℃ · 北风 1-3级
- 明日 周二 · 小雨 · 4~8℃
- 💡 明天有雨，出门带伞
- 💡 能见度低，出行注意安全
```

下方依次接节假日倒计时与每日一句。

> 明细一律输出为列表项：钉钉的 markdown 会把连续普通行合并成一段，只有列表项能稳定分行。数据发布时刻放在首行，避免尾行与列表粘连。

出行提示由 `weather.py` 的 `build_hints()` 按固定规则生成，最多两条（雨雪优先，其次降温、高温、低温、温差、大风、能见度）：

| 条件 | 提示 |
|------|------|
| 今日有雨 / 雪 | 带伞；有雪时提示防滑 |
| 明日有雨雪、今日没有 | 提醒明天带伞（不重复提醒） |
| 明日最高温较今日低 5℃ 以上 | 明日降温 N℃，注意添衣 |
| 今日最高 ≥35℃ | 防暑补水 |
| 今日最低 ≤0℃ | 保暖防滑 |
| 昼夜温差 ≥10℃ | 早晚加件外套 |
| 白天风力 ≥5 级 | 注意防风 |
| 实况或今日为雾 / 霾 / 沙尘 | 能见度低，出行注意安全 |

官方文档与实际返回有几处出入，代码里按实际行为实现并加了注释：`week` 是 `"1"`~`"7"` 而非「星期一」、预报字段是小写 `daytemp` 一类、`casts` 实际给 4 天、接口不返回 `aqi`。

## 为什么不用现成的定时脚本

| 常见做法 | 问题 | 这里的做法 |
|---------|------|-----------|
| 宿主机 crontab 调 `python main.py` | 改推送时刻要改 crontab，容器里很难生效 | 调度线程与 Web 服务同进程，改完立刻生效 |
| 法定节假日靠工作日判断 | 国庆、春节照样推送，调休补班日反而静默 | 内置国务院办公厅放假安排表，两档判定；也可在页面里改 |
| 密钥写进镜像或 compose | 换 Key 要重建镜像，镜像一分发密钥就跟着走 | 密钥只进挂载的 `config.json`，镜像里没有 |
| 依赖 FastAPI / Flask 做管理页 | 离线环境要打的 wheel 越滚越多 | Web 服务用标准库 `http.server`，前端原生 HTML/CSS/JS |
| 目标机联网 `pip install` | 内网机器根本装不上 | 镜像内置全部依赖，构建期 `--no-index` |

## 特性

| | 说明 |
|---|---|
| **多平台推送** | 钉钉、企业微信、飞书，可同时开启；钉钉支持加签 |
| **工作日判定** | 调休补班日照常推送，法定节假日（含落在工作日的）不推送 |
| **节假日倒计时** | 12 月底自动跨年，不会出现「近期节假日：无」 |
| **天气播报** | 实况 + 今日/明日预报 + 自动出行提示（带伞 / 添衣 / 防风 / 防暑），实况与预报分别兜底 |
| **Web 管理台** | 仪表盘、配置在线编辑、节假日表增删改、定时任务启停，全部即时生效 |
| **密钥掩码回显** | 页面只显示掩码，原样保留即不修改，明文不落浏览器缓存 |
| **口令鉴权** | PBKDF2 哈希存储，明文不落盘；首次启动生成随机口令 |
| **推送互斥** | 定时、手动、命令行三路共用一把 PID 锁，并发时后到者跳过，不会重复刷屏 |
| **非 root 运行** | 容器内 uid 10001，`config.json` 按 `600` 归属该用户 |
| **离线安装** | 镜像 tar 自带 Python 运行时与全部依赖，构建与安装都不拉取任何包；运行期只需能出网访问高德、天行与钉钉 |

## 快速开始

### 1. 构建镜像

仓库内已带离线 wheel 与 Dockerfile，两种构建方式二选一：

```bash
cd daily-reminder-docker

# 方式 A：完整构建（需要本机已有 python:3.11-slim-bookworm）
docker build -t daily-reminder:1.2.1 .

# 方式 B：打包成可离线分发的 tar（推荐，会顺带产出校验值）
VERSION=1.2.1 ./build.sh
```

`build.sh` 会自动选择构建路径：本机有基础镜像走完整构建，否则以已有的旧版镜像做离线继承构建。详见 [BUILD.md](daily-reminder-docker/BUILD.md)。

### 2. 准备配置

```bash
cp config.example.json config.json
$EDITOR config.json      # 填入高德 Key、钉钉 Webhook 与加签密钥
chown 10001:10001 config.json && chmod 600 config.json
```

三项必填，缺失时入口脚本会明确报错退出而不是静默重启：

| 键 | 说明 |
|----|------|
| `amap_api_key` | 高德开放平台「Web 服务」Key，用于天气 |
| `dingtalk_webhook` | 钉钉自定义机器人 Webhook |
| `dingtalk_secret` | 钉钉加签密钥（`SEC` 开头；未开加签可留空） |

### 3. 启动

```bash
docker load -i daily-reminder-1.2.1.tar   # 用现成 tar 时
docker compose up -d
```

浏览器打开 `http://<目标机>:8090`，初始口令在 `logs/initial-password.txt`。

```bash
./deploy.sh web       # 打印访问地址与当前口令
./deploy.sh send      # 立即推送一次，不等 09:00
./deploy.sh status    # 容器状态与机器人状态
./deploy.sh logs      # 跟踪业务日志
```

## Web 管理台

| 页签 | 能做什么 |
|------|---------|
| 仪表盘 | 运行状态、调度开关、下次推送时刻、今日是否工作日、最近一次推送结果 |
| 配置 | 城市、推送时刻、平台开关、密钥与 Webhook、重试参数；密钥掩码回显 |
| 节假日 | 法定节假日与调休补班日两张表，可直接增删改，保存即生效 |
| 定时任务 | 启停立即生效；改推送时刻不需要重启容器 |

`config.json` 对容器内 uid 10001 **必须可写**（管理台要写回），compose 里该挂载不能带 `:ro`。

## 推送日判定

规则一句话：**法定节假日不推送，调休补班日照常推送**。

| 日子 | 是否推送 |
|------|---------|
| 调休补班日（国办安排里「某日上班」，常落在周六周日） | **推送** |
| 法定节假日（含落在周一至周五的） | **不推送** |
| 普通周一至周五 | 推送 |
| 普通周六周日 | 不推送 |

内置表预置了 2026 / 2027 两年安排，数据来自国务院办公厅通知（2026：国办发明电〔2025〕7号；2027：国办发明电〔2026〕10号）。

节假日数据有**两层来源**：`config.json` 里存在 `holidays` / `workdays` 键时以其为准，否则用代码内置表。点页面上的「恢复内置表」只删除这两个键，不动其他配置。

## 设计与实现要点

- **调度同进程**：`app/web.py` 内的调度线程每 20 秒轮询一次，取代了早期版本依赖的 supercronic。启停与改时刻立即生效是这个设计的直接收益。
- **配置双路径落盘**：`save_config()` 先尝试原子替换（`os.replace`），失败则回退「备份 + 原地写入」，兼容配置以单文件挂载进容器（此时目录不可写，无法 rename）的场景。
- **配置类型归一**：Web 表单提交的数值是字符串，`retry_times` 之类若原样落盘，`range("3")` 会抛 `TypeError` 让整条取数链路失败。`ConfigManager.normalize()` 在加载、重载、落盘三处统一归一，属性读取时再兜一层；`bool("false")` 是 `True` 的坑同样在这里处理。
- **时区固定** `TZ=Asia/Shanghai`。容器默认 UTC 会让 09:00 错 8 小时，这是定时类容器最常见的坑。
- **密钥不进镜像**：`config.json` 挂载到 `/config/config.json`，换密钥不重建镜像。
- **业务日志不写 stdout**：`logs/dingtalk_bot.log`、`logs/cron.log` 落盘，容器重建不丢。

<details>
<summary><b>目录结构</b></summary>

```
daily-reminder/
├── docker-compose.yml          编排定义
├── deploy.sh                   一键部署 / 运维脚本
├── config.example.json         配置模板（真实密钥不入库）
├── LICENSE                     MIT
├── SHA256SUMS                  部署件校验值（sha256sum -c 可验）
└── daily-reminder-docker/      源码工程 = 构建上下文
    ├── Dockerfile              完整构建
    ├── Dockerfile.inherit      以旧版镜像为底的离线继承构建
    ├── build.sh                构建 + 产物自检 + 打包 tar
    ├── BUILD.md                构建说明
    ├── requirements.txt        第三方依赖（只有 requests 与 lunardate）
    ├── wheels/                 离线 wheel 及第三方许可证
    ├── docker/entrypoint.sh    入口脚本（校验配置后可写性，再起服务）
    ├── app/
    │   ├── main.py             主流程：取天气 → 拼消息 → 推送
    │   ├── holiday.py          放假安排表与三档判定
    │   ├── web.py              管理台 HTTP 服务 + 调度线程
    │   ├── webui/              前端（原生 HTML/CSS/JS）
    │   ├── config_manager.py   配置读写、掩码、口令哈希
    │   ├── pidlock.py          推送互斥锁
    │   ├── weather.py          高德天气取数与出行提示
    │   └── dingtalk.py / wechatwork.py / feishu.py
    └── tests/                  节假日判定 15 项 + 天气播报 27 项回归测试
```

</details>

## 维护：节假日表每年要核对一次

国办通常在每年 11 月底发布次年放假安排。有两种改法：

1. **在管理台「节假日」页签里改**（推荐），改完立即生效，不用重建镜像；
2. 或改 `app/holiday.py` 里的 `_HOLIDAYS_BY_YEAR` / `_WORKDAYS_BY_YEAR` 后重建镜像。

改完跑一遍回归测试：

```bash
docker exec daily-reminder python3 /app/tests/test_holiday.py
docker exec daily-reminder python3 /app/tests/test_weather.py
```

## 已知限制

1. **播报里没有空气质量**。高德天气查询接口（实况与预报都算）不返回 `aqi` 字段，所以播报不含 AQI；要显示需另接高德 air 接口。
2. **农历依赖 `lunardate`（GPL-3.0）**。若使用场合不允许 GPL，可去掉该依赖，农历只影响「每日一句」的展示，不影响推送主流程。见 [wheels/LICENSES](daily-reminder-docker/wheels/LICENSES/README.md)。
3. **`main.py daemon` 模式不可用**。`guardian.py` 会以无参数方式拉起 `main.py`，而后者无参数时会立即发送一次并退出，被守护进程反复拉起后触发限流放弃。容器默认走 Web 调度路径，不涉及此问题。
4. **未随仓库提供预构建镜像**。镜像 tar 约 48MB，请用 `build.sh` 自行离线构建。

## 许可

本项目采用 [MIT 许可证](LICENSE)，可自由使用、修改、再分发，保留版权声明即可。

第三方组件的许可证独立于本项目：`requests` / `urllib3` / `certifi` / `charset_normalizer` / `idna` 均为宽松许可，而 **`lunardate` 是 GPL-3.0-or-later**。分发含该依赖的镜像或 wheel 时须一并提供其许可证全文，见 [wheels/LICENSES](daily-reminder-docker/wheels/LICENSES/README.md)。
