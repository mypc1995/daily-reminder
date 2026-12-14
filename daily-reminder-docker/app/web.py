# -*- coding: utf-8 -*-
"""
Web 管理服务

零第三方依赖：HTTP 服务用标准库 http.server，界面用原生 HTML/CSS/JS。
保持 daily-reminder「完全离线、镜像自包含」的设计前提。

职责：
  1. 提供 Web 管理界面：状态仪表盘 / 手动推送 / 配置在线编辑 / 定时任务启停
  2. 接管定时调度（替代 supercronic + crontab），使启停与改推送时刻立即生效

安全边界：
  - 管理界面持有钉钉加签密钥，全站需登录口令；口令以 PBKDF2 哈希存储，明文不落盘
  - 配置写入前校验，敏感字段回显一律走 masked_dict 脱敏
  - 状态变更接口要求 X-Requested-With 头，配合 SameSite=Strict Cookie 防 CSRF

运行：容器内作为 PID 1（entrypoint.sh 的 scheduler 分支）。
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import signal
import sys
import threading
import time
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional
from urllib.parse import urlparse, parse_qs

from config_manager import config, coerce_bool, masked_dict, mask_value
from logger import LoggerManager
from holiday import holiday_manager, holidays_view
from main import WeatherBot
from time_control import TimeController
from pidlock import SendPidLock, PidLockBusy

logger = logging.getLogger(__name__)

APP_DIR = os.path.dirname(os.path.abspath(__file__))
WEBUI_DIR = os.path.join(APP_DIR, "webui")

WEB_HOST = os.environ.get("WEB_HOST", "0.0.0.0")
WEB_PORT = int(os.environ.get("WEB_PORT", "8090"))

SESSION_COOKIE = "dr_session"
SESSION_TTL = 8 * 3600
SCHEDULER_INTERVAL = 20          # 调度轮询间隔（秒）
PASSWORD_ITERATIONS = 120000
INITIAL_PASSWORD_REL = os.path.join("logs", "initial-password.txt")
CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "daily-reminder"

CONFIG_PLAIN_FIELDS = (
    "cities", "send_time", "enabled_platforms",
    "retry_times", "retry_delay", "timeout", "log_level",
)

WEEKDAY_CN = {
    "Monday": "周一", "Tuesday": "周二", "Wednesday": "周三", "Thursday": "周四",
    "Friday": "周五", "Saturday": "周六", "Sunday": "周日",
}


# ====================================================================== #
#  口令与会话
# ====================================================================== #

def hash_password(password: str, salt: bytes = None) -> str:
    """PBKDF2-HMAC-SHA256，输出 pbkdf2_sha256$迭代次数$salt$hash"""
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )
    return "pbkdf2_sha256${}${}${}".format(
        PASSWORD_ITERATIONS,
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode(),
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, int(iterations)
        )
    except Exception:
        return False
    return hmac.compare_digest(digest, expected)


class SessionManager:
    """内存会话。容器重启即失效，是刻意的：口令与令牌都不落盘。"""

    def __init__(self, ttl: int = SESSION_TTL):
        self.ttl = ttl
        self._sessions: Dict[str, float] = {}
        self._lock = threading.Lock()

    def _prune(self) -> None:
        now = time.time()
        for token in [t for t, exp in self._sessions.items() if exp <= now]:
            del self._sessions[token]

    def create(self) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._prune()
            self._sessions[token] = time.time() + self.ttl
        return token

    def valid(self, token: Optional[str]) -> bool:
        if not token:
            return False
        with self._lock:
            self._prune()
            return token in self._sessions

    def drop(self, token: Optional[str]) -> None:
        if not token:
            return
        with self._lock:
            self._sessions.pop(token, None)


def initial_password_path() -> str:
    return os.path.join(APP_DIR, INITIAL_PASSWORD_REL)


def ensure_initial_password() -> Optional[str]:
    """首次启动生成随机口令：哈希入库，明文只落在 logs/initial-password.txt。"""
    if config.web_password_hash:
        return None

    password = secrets.token_urlsafe(9)
    config.web_password_hash = hash_password(password)
    try:
        config.save_config()
    except Exception as e:
        # 落盘失败不阻断：本次运行仍可用内存中的哈希登录，重启后会重新生成
        logger.error(f"初始口令写入配置文件失败，本次运行仍可用该口令登录: {e}")

    path = initial_password_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(password + "\n")
        os.chmod(path, 0o600)
    except OSError as e:
        logger.error(f"初始口令文件写入失败: {e}")

    logger.warning("=" * 60)
    logger.warning("Web 管理界面已生成初始口令，登录后请立即修改")
    logger.warning(f"初始口令: {password}")
    logger.warning(f"口令文件: {path}")
    logger.warning("=" * 60)
    return password


def need_password_change() -> bool:
    """初始口令文件还在，说明用户还没改过口令。"""
    return os.path.exists(initial_password_path())


# ====================================================================== #
#  业务门面
# ====================================================================== #

class BotService:
    """对上层只暴露：状态查询、发送、配置重载。"""

    def __init__(self):
        self._send_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self.bot: Optional[WeatherBot] = None
        self.sending = False
        self.last_send: Dict[str, Any] = {}
        self._build()

    def _build(self) -> None:
        self.bot = WeatherBot()

    def reload(self) -> None:
        """重新读配置并重建机器人实例（改 webhook / 城市 / 节假日表后立即生效）。"""
        with self._state_lock:
            config.reload()
            holiday_manager.reload()
            self._build()
        logger.info("配置已重新加载，机器人实例与节假日表已重建")

    def send(self, source: str = "手动") -> bool:
        with self._send_lock:
            self.sending = True
            try:
                with SendPidLock():
                    ok = self.bot._do_send()
                detail = "推送成功" if ok else "所有平台推送失败"
                self._record(source, ok, detail)
                return ok
            except PidLockBusy as e:
                logger.warning(f"{source}推送被跳过: {e}")
                self._record(source, False, str(e))
                return False
            except Exception as e:
                logger.error(f"{source}推送异常: {e}", exc_info=True)
                self._record(source, False, f"异常: {e}")
                return False
            finally:
                self.sending = False

    def _record(self, source: str, success: bool, detail: str) -> None:
        with self._state_lock:
            self.last_send = {
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "success": success,
                "detail": detail,
                "source": source,
            }

    # ------------------------------------------------------------------ #
    #  状态
    # ------------------------------------------------------------------ #

    def log_path(self) -> str:
        path = config.log_path
        return path if os.path.isabs(path) else os.path.join(APP_DIR, path)

    def _last_send_from_log(self) -> Optional[Dict[str, Any]]:
        """容器重启后从日志里恢复最近一次推送结果。"""
        path = self.log_path()
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()[-500:]
        except OSError:
            return None
        for line in reversed(lines):
            if "消息发送完成" in line:
                success = "失败 0 个" in line
                return {
                    "time": line[:19],
                    "success": success,
                    "detail": line.split("]")[-1].strip(),
                    "source": "历史记录",
                }
            if "所有平台消息发送失败" in line:
                return {
                    "time": line[:19],
                    "success": False,
                    "detail": "所有平台推送失败",
                    "source": "历史记录",
                }
        return None

    def next_send_time(self) -> str:
        try:
            return TimeController(config.send_time).get_next_send_time().strftime("%Y-%m-%d %H:%M:%S")
        except Exception as e:
            logger.warning(f"计算下次推送时刻失败: {e}")
            return ""

    def status(self) -> Dict[str, Any]:
        with self._state_lock:
            bot_status = self.bot.get_status() if self.bot else {}
            last = dict(self.last_send)
            sending = self.sending
        if not last.get("time"):
            last = self._last_send_from_log() or last
        return {
            "running": True,
            "sending_now": sending,
            "scheduler_enabled": config.scheduler_enabled,
            "send_time": config.send_time,
            "next_send_time": self.next_send_time(),
            "is_workday": holiday_manager.is_send_day(date.today()),
            "today": "{date} {weekday}".format(
                date=datetime.now().strftime("%Y-%m-%d"),
                weekday=WEEKDAY_CN.get(datetime.now().strftime("%A"), ""),
            ),
            "cities": bot_status.get("cities", []),
            "enabled_platforms": bot_status.get("enabled_platforms", []),
            "active_bots": bot_status.get("active_bots", []),
            "last_send": last,
            "config_writable": config.writable(),
            "web_port": WEB_PORT,
        }


# ====================================================================== #
#  调度线程
# ====================================================================== #

class Scheduler(threading.Thread):
    """
    定时调度。替代 supercronic + crontab：
    启停与改推送时刻立即生效，不需要重启容器。
    """

    def __init__(self, service: BotService, interval: int = SCHEDULER_INTERVAL):
        super().__init__(name="scheduler", daemon=True)
        self.service = service
        self.interval = interval
        self._stop_event = threading.Event()
        self._controller: Optional[TimeController] = None
        self._controller_send_time: Optional[str] = None

    def run(self) -> None:
        logger.info(f"调度线程已启动，轮询间隔 {self.interval} 秒")
        while not self._stop_event.is_set():
            try:
                self._tick()
            except Exception as e:
                logger.error(f"调度循环异常: {e}", exc_info=True)
            self._stop_event.wait(self.interval)
        logger.info("调度线程已停止")

    def _get_controller(self) -> TimeController:
        """推送时刻变了就重建控制器，保证改时间立即生效。"""
        if self._controller is None or self._controller_send_time != config.send_time:
            self._controller = TimeController(config.send_time)
            self._controller_send_time = config.send_time
            logger.info(f"调度器采用推送时刻 {config.send_time}")
        return self._controller

    def _tick(self) -> None:
        if not config.scheduler_enabled:
            return
        controller = self._get_controller()
        if controller.is_send_time():
            logger.info("到达定时推送时刻")
            self.service.send(source="定时")

    def stop(self) -> None:
        self._stop_event.set()


# ====================================================================== #
#  HTTP 处理
# ====================================================================== #

class WebHandler(BaseHTTPRequestHandler):
    server_version = "daily-reminder"
    sys_version = ""

    # -- 访问日志降到 DEBUG，避免刷屏 -- #
    def log_message(self, fmt, *args):
        logger.debug("%s %s", self.address_string(), fmt % args)

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    # ------------------------------------------------------------------ #
    #  基础工具
    # ------------------------------------------------------------------ #

    def _json(self, obj: Any, status: int = 200, headers: Optional[Dict[str, str]] = None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _error(self, message: str, status: int = 400):
        self._json({"ok": False, "error": message}, status=status)

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as e:
            raise ValueError(f"请求体不是合法 JSON: {e}")
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    def _cookie(self, name: str) -> Optional[str]:
        for part in (self.headers.get("Cookie") or "").split(";"):
            key, _, value = part.strip().partition("=")
            if key == name:
                return value
        return None

    def _authed(self) -> bool:
        return self.server.sessions.valid(self._cookie(SESSION_COOKIE))

    def _csrf_ok(self) -> bool:
        """状态变更接口要求自定义头，挡住跨站表单发起的请求。"""
        return self.headers.get(CSRF_HEADER) == CSRF_VALUE

    # ------------------------------------------------------------------ #
    #  路由
    # ------------------------------------------------------------------ #

    def _dispatch(self, method: str):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)
        try:
            if method == "GET" and path == "/":
                return self._serve_static("index.html")
            if method == "GET" and path.startswith("/static/"):
                return self._serve_static(path[len("/static/"):])
            if path.startswith("/api/"):
                return self._route_api(method, path, query)
            self._error("Not Found", 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            logger.error(f"请求处理异常 {method} {path}: {e}", exc_info=True)
            try:
                self._error("服务器内部错误", 500)
            except Exception:
                pass

    def _route_api(self, method: str, path: str, query):
        if path == "/api/login" and method == "POST":
            return self._api_login()
        if path == "/api/logout" and method == "POST":
            return self._api_logout()
        if path == "/api/session" and method == "GET":
            return self._api_session()

        if not self._authed():
            return self._error("未登录或会话已过期", 401)
        if method in ("POST", "PUT") and not self._csrf_ok():
            return self._error("请求头校验失败", 403)

        if path == "/api/status" and method == "GET":
            return self._json({"ok": True, "data": self.server.service.status()})
        if path == "/api/holidays" and method == "GET":
            return self._api_get_holidays()
        if path == "/api/holidays" and method == "PUT":
            return self._api_put_holidays()
        if path == "/api/config" and method == "GET":
            return self._api_get_config()
        if path == "/api/config" and method == "PUT":
            return self._api_put_config()
        if path == "/api/send" and method == "POST":
            return self._api_send()
        if path == "/api/scheduler" and method == "POST":
            return self._api_scheduler()
        self._error("Not Found", 404)

    # ------------------------------------------------------------------ #
    #  接口实现
    # ------------------------------------------------------------------ #

    def _api_login(self):
        try:
            data = self._read_json()
        except ValueError as e:
            return self._error(str(e))
        password = str(data.get("password") or "")
        if not password:
            return self._error("请输入访问口令")
        stored = config.web_password_hash
        if not stored:
            return self._error("服务端尚未初始化口令，请查看容器日志", 503)
        if not verify_password(password, stored):
            logger.warning("Web 登录失败：口令错误")
            return self._error("口令错误", 401)
        token = self.server.sessions.create()
        cookie = f"{SESSION_COOKIE}={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_TTL}"
        logger.info("Web 登录成功")
        return self._json(
            {"ok": True, "data": {"need_password_change": need_password_change()}},
            headers={"Set-Cookie": cookie},
        )

    def _api_logout(self):
        self.server.sessions.drop(self._cookie(SESSION_COOKIE))
        cookie = f"{SESSION_COOKIE}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"
        return self._json({"ok": True}, headers={"Set-Cookie": cookie})

    def _api_session(self):
        authed = self._authed()
        return self._json({
            "ok": True,
            "data": {
                "authenticated": authed,
                "need_password_change": authed and need_password_change(),
            },
        })

    def _api_get_config(self):
        data = masked_dict(config.all())
        data["config_writable"] = config.writable()
        return self._json({"ok": True, "data": data})

    # ------------------------------------------------------------------ #
    #  节假日表（法定假日 / 调休补班）
    # ------------------------------------------------------------------ #

    def _api_get_holidays(self):
        data = holidays_view()
        data["config_writable"] = config.writable()
        return self._json({"ok": True, "data": data})

    def _api_put_holidays(self):
        try:
            data = self._read_json()
        except ValueError as e:
            return self._error(str(e))

        if not config.writable():
            return self._error("配置文件不可写，无法保存节假日表", 409)

        # 恢复内置表：清掉 config 里的覆盖项
        if data.get("reset"):
            config._config.pop("holidays", None)
            config._config.pop("workdays", None)
            try:
                config.save_config()
            except Exception as e:
                return self._error(f"保存失败: {e}", 500)
            try:
                self.server.service.reload()
            except Exception as e:
                return self._error(f"已保存但重载失败: {e}", 500)
            logger.info("节假日表已恢复为内置数据")
            return self._json({"ok": True, "data": holidays_view()})

        error = self._validate_holidays(data)
        if error:
            return self._error(error)

        config.set("holidays", data.get("holidays"))
        config.set("workdays", data.get("workdays"))
        try:
            config.save_config()
        except Exception as e:
            return self._error(f"保存失败: {e}", 500)
        try:
            self.server.service.reload()
        except Exception as e:
            return self._error(f"已保存但重载失败: {e}", 500)
        logger.info("节假日表已更新")
        return self._json({"ok": True, "data": holidays_view()})

    @staticmethod
    def _validate_holidays(data: Dict[str, Any]) -> str:
        """校验节假日表，返回错误信息；空串表示通过。"""
        holidays = data.get("holidays")
        workdays = data.get("workdays")
        if not isinstance(holidays, dict) or not isinstance(workdays, dict):
            return "holidays / workdays 必须是对象"

        def parse_year(key):
            text = str(key)
            if not re.fullmatch(r"\d{4}", text):
                raise ValueError(f"年度「{text}」格式不对，应为四位数字")
            return int(text)

        def parse_day(text, label):
            parts = str(text).split("-")
            if len(parts) != 3:
                raise ValueError(f"{label} 的日期格式应为 YYYY-MM-DD：{text}")
            try:
                return date(int(parts[0]), int(parts[1]), int(parts[2]))
            except ValueError:
                raise ValueError(f"{label} 的日期不存在：{text}")

        holiday_dates = {}
        for year_key, festivals in holidays.items():
            try:
                year = parse_year(year_key)
            except ValueError as e:
                return str(e)
            if not isinstance(festivals, dict):
                return f"{year} 年的法定节假日必须是对象"
            for name, spec in festivals.items():
                label = f"{year} 年节日「{name}」"
                if not str(name).strip():
                    return "节日名称不能为空"
                if not isinstance(spec, dict):
                    return f"{label} 格式不对"
                try:
                    start = parse_day(spec.get("start", ""), label)
                    end = parse_day(spec.get("end") or spec.get("start", ""), label)
                except ValueError as e:
                    return str(e)
                if start.year != year or end.year != year:
                    return f"{label} 的日期必须落在 {year} 年内"
                if end < start:
                    return f"{label} 的结束日期不能早于开始日期"
                current = start
                while current <= end:
                    holiday_dates.setdefault(
                        (current.year, current.month, current.day), str(name)
                    )
                    current += timedelta(days=1)

        for year_key, dates in workdays.items():
            try:
                year = parse_year(year_key)
            except ValueError as e:
                return str(e)
            if not isinstance(dates, list):
                return f"{year} 年的补班日必须是数组"
            for item in dates:
                try:
                    day = parse_day(item, f"{year} 年补班日")
                except ValueError as e:
                    return str(e)
                if day.year != year:
                    return f"补班日 {item} 不在 {year} 年内"
                clash = holiday_dates.get((day.year, day.month, day.day))
                if clash:
                    return f"补班日 {item} 与法定假日「{clash}」冲突，请去掉其中一个"
        return ""

    def _api_put_config(self):
        try:
            data = self._read_json()
        except ValueError as e:
            return self._error(str(e))

        if not config.writable():
            return self._error(
                "配置文件不可写，无法保存。请检查 config.json 的挂载权限与属主（容器内 uid 10001）",
                409,
            )

        error = self._validate_config(data)
        if error:
            return self._error(error)

        for key in CONFIG_PLAIN_FIELDS:
            if key in data:
                config.set(key, data[key])

        for key in ("amap_api_key", "dingtalk_webhook", "dingtalk_secret",
                    "tianapi_key", "wechatwork_webhook", "feishu_webhook"):
            if key not in data:
                continue
            new = data[key]
            if not isinstance(new, str):
                continue
            new = new.strip()
            current = config.get(key, "") or ""
            if current and new == mask_value(current):
                continue          # 前端回传的是掩码，视作未修改
            config.set(key, "" if new == "未配置" else new)

        if "scheduler_enabled" in data:
            # 交给 setter 做类型归一：bool("false") 是 True，不能直接转
            config.scheduler_enabled = data["scheduler_enabled"]

        new_password = str(data.get("web_password") or "").strip()
        if new_password:
            if len(new_password) < 6:
                return self._error("登录口令至少 6 位")
            config.web_password_hash = hash_password(new_password)
            try:
                os.remove(initial_password_path())
            except OSError:
                pass

        try:
            config.save_config()
        except Exception as e:
            logger.error(f"保存配置失败: {e}")
            return self._error(f"保存失败: {e}", 500)

        try:
            self.server.service.reload()
        except Exception as e:
            logger.error(f"重载配置失败: {e}", exc_info=True)
            return self._error(f"配置已保存，但重载失败: {e}", 500)

        logger.info("配置已更新")
        out = masked_dict(config.all())
        out["config_writable"] = config.writable()
        return self._json({"ok": True, "data": out})

    @staticmethod
    def _validate_config(data: Dict[str, Any]) -> str:
        if "send_time" in data:
            value = str(data["send_time"]).strip()
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
                return "推送时刻必须是 HH:MM 格式"
        if "cities" in data:
            cities = data["cities"]
            if not isinstance(cities, list) or not cities:
                return "城市列表不能为空"
            for city in cities:
                if not isinstance(city, dict):
                    return "城市格式错误"
                if not str(city.get("name") or "").strip():
                    return "城市名称不能为空"
                if not str(city.get("code") or "").strip():
                    return f"城市「{city.get('name')}」缺少高德城市编码"
        if "enabled_platforms" in data:
            platforms = data["enabled_platforms"]
            allowed = {"dingtalk", "wechatwork", "feishu"}
            if not isinstance(platforms, list) or not platforms:
                return "至少启用一个推送平台"
            if not set(platforms) <= allowed:
                return "推送平台只能是 dingtalk / wechatwork / feishu"
        if "log_level" in data:
            if str(data["log_level"]).upper() not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
                return "日志级别只能是 DEBUG / INFO / WARNING / ERROR"
        return ""

    def _api_send(self):
        service = self.server.service
        if service.sending:
            return self._error("已有推送任务在执行中", 409)

        def worker():
            service.send(source="手动")

        threading.Thread(target=worker, name="manual-send", daemon=True).start()
        logger.info("已触发手动推送")
        return self._json({"ok": True, "data": {"started": True}})

    def _api_scheduler(self):
        try:
            data = self._read_json()
        except ValueError as e:
            return self._error(str(e))
        if not config.writable():
            return self._error("配置文件不可写，无法保存调度开关", 409)
        # 前端可能回传字符串 "false"，必须按语义解析
        enabled = coerce_bool(data.get("enabled", True), True)
        config.scheduler_enabled = enabled
        try:
            config.save_config()
        except Exception as e:
            return self._error(f"保存失败: {e}", 500)
        logger.info(f"定时推送已{'启用' if enabled else '暂停'}")
        return self._json({"ok": True, "data": {"scheduler_enabled": enabled}})

    # ------------------------------------------------------------------ #
    #  静态资源
    # ------------------------------------------------------------------ #

    def _serve_static(self, rel: str):
        rel = rel.lstrip("/")
        if not rel:
            rel = "index.html"
        full = os.path.normpath(os.path.join(WEBUI_DIR, rel))
        if not full.startswith(os.path.normpath(WEBUI_DIR)) or not os.path.isfile(full):
            return self._error("Not Found", 404)
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".svg": "image/svg+xml",
            ".ico": "image/x-icon",
            ".json": "application/json; charset=utf-8",
        }.get(os.path.splitext(full)[1].lower(), "application/octet-stream")
        with open(full, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)


class WebServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, handler_cls, service: BotService, sessions: SessionManager):
        super().__init__(addr, handler_cls)
        self.service = service
        self.sessions = sessions


# ====================================================================== #
#  入口
# ====================================================================== #

def main():
    LoggerManager()

    logger.info("=" * 60)
    logger.info("daily-reminder Web 管理服务启动")
    logger.info("=" * 60)

    if not config.amap_api_key:
        logger.error("未配置高德 API 密钥（amap_api_key），天气将无法获取")

    ensure_initial_password()

    service = BotService()
    sessions = SessionManager()
    scheduler = Scheduler(service)
    scheduler.start()

    try:
        httpd = WebServer((WEB_HOST, WEB_PORT), WebHandler, service, sessions)
    except OSError as e:
        logger.error(f"无法监听 {WEB_HOST}:{WEB_PORT} -> {e}")
        sys.exit(1)

    display_host = "127.0.0.1" if WEB_HOST == "0.0.0.0" else WEB_HOST
    logger.info(f"Web 管理界面: http://{display_host}:{WEB_PORT}")
    logger.info(f"调度状态: {'启用' if config.scheduler_enabled else '暂停'}，推送时刻 {config.send_time}")

    def shutdown(signum, frame):
        logger.info(f"收到信号 {signum}，准备退出")
        scheduler.stop()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        scheduler.stop()
        httpd.server_close()
    logger.info("Web 管理服务已退出")


if __name__ == "__main__":
    main()
