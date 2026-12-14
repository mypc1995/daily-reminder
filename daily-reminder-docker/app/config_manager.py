# -*- coding: utf-8 -*-
import os
import json
import logging
from typing import Dict, List, Any, Optional
from pathlib import Path

# 获取模块所在目录
MODULE_DIR = os.path.dirname(os.path.abspath(__file__))

# 数值型配置项：Web 表单提交上来的是字符串，写入后会让 range("3")、socket 超时
# 这类调用直接抛 TypeError，整条取数链路失败。这里统一归一，读取与落盘两侧都兜底。
# 值：(默认值, 允许的最小值)
INT_KEYS = {
    "retry_times": (3, 0),
    "retry_delay": (5, 0),
    "timeout": (10, 1),
}

# 布尔型配置项：bool("false") 是 True，必须按下表解析
BOOL_KEYS = {
    "scheduler_enabled": True,
}

_TRUE_WORDS = {"true", "1", "yes", "on"}
_FALSE_WORDS = {"false", "0", "no", "off", ""}


def coerce_int(value: Any, default: int, minimum: int = 0) -> int:
    """把 "3" / "3.0" / 3 统一成 int；无法解析或越界时回落默认值。"""
    if isinstance(value, bool):
        return default
    try:
        number = int(float(str(value).strip()))
    except (TypeError, ValueError):
        return default
    return number if number >= minimum else default


def coerce_bool(value: Any, default: bool = True) -> bool:
    """把 "false" / "0" / False 解析成 False，bool("false") 为 True 的坑由此避开。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    try:
        word = str(value).strip().lower()
    except Exception:
        return default
    if word in _TRUE_WORDS:
        return True
    if word in _FALSE_WORDS:
        return False
    return default


class ConfigManager:
    def __init__(self, config_path: str = None):
        # 默认使用模块目录下的 config.json
        if config_path is None:
            config_path = os.environ.get("CONFIG_PATH") or os.path.join(MODULE_DIR, "config.json")
        self.config_path = config_path
        self._config: Dict[str, Any] = {}
        self._load_config()

    def _load_config(self) -> None:
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    self._config = json.load(f)
                self.normalize()
            except Exception as e:
                print(f"配置文件加载失败: {e}")
                self._config = self._get_default_config()
        else:
            self._config = self._get_default_config()
            self.save_config()

    def normalize(self) -> None:
        """
        归一配置里各字段的类型。

        调用点有三处：加载后、重载后、落盘前。这样即使配置里已经是字符串
        （例如早期 Web 保存写进去的），也能就地纠正，并在下次保存时写回真类型。
        """
        for key, (default, minimum) in INT_KEYS.items():
            if key in self._config:
                self._config[key] = coerce_int(self._config[key], default, minimum)
        for key, default in BOOL_KEYS.items():
            if key in self._config:
                self._config[key] = coerce_bool(self._config[key], default)
        if "enabled_platforms" in self._config and not isinstance(self._config["enabled_platforms"], list):
            self._config["enabled_platforms"] = ["dingtalk"]
        if "cities" in self._config and not isinstance(self._config["cities"], list):
            self._config["cities"] = []

    def _get_default_config(self) -> Dict[str, Any]:
        return {
            "cities": [
                {"name": "北京", "code": "110000"}
            ],
            "send_time": "09:00",
            "amap_api_key": "",
            "dingtalk_webhook": "",
            "dingtalk_secret": "",
            "tianapi_key": "",
            "wechatwork_webhook": "",
            "feishu_webhook": "",
            "enabled_platforms": ["dingtalk"],
            "log_level": "INFO",
            "log_path": "logs/dingtalk_bot.log",
            "retry_times": 3,
            "retry_delay": 5,
            "timeout": 10
        }

    def backup_path(self) -> str:
        """配置备份落在日志目录：日志目录是可写挂载，单文件 bind-mount 的同级目录不一定可写。"""
        log_path = self.log_path
        if not os.path.isabs(log_path):
            log_path = os.path.join(MODULE_DIR, log_path)
        return os.path.join(os.path.dirname(log_path) or ".", "config.json.bak")

    def save_config(self) -> None:
        """
        写回配置文件。

        优先原子替换（临时文件 + os.replace）。但 config.json 通常是「单文件 bind-mount」，
        这种情况下 /config 目录未必可写，且目标文件本身是挂载点（rename 会 EBUSY），
        原子替换必然失败 —— 此时退回「备份 + 原地写入」。
        """
        self.normalize()
        payload = json.dumps(self._config, ensure_ascii=False, indent=4)
        directory = os.path.dirname(self.config_path) or "."
        tmp_path = os.path.join(directory, f".config.json.tmp.{os.getpid()}")

        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, self.config_path)
            return
        except OSError as e:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            print(f"原子写入失败，改用原地写入: {e}")

        # 兜底：先把旧内容备份到日志目录，再原地覆盖
        try:
            if os.path.exists(self.config_path):
                with open(self.config_path, "r", encoding="utf-8") as src:
                    old = src.read()
                backup = self.backup_path()
                os.makedirs(os.path.dirname(backup) or ".", exist_ok=True)
                with open(backup, "w", encoding="utf-8") as dst:
                    dst.write(old)
        except OSError as e:
            print(f"配置备份失败（继续写入）: {e}")

        with open(self.config_path, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())

    def reload(self) -> None:
        """重新从磁盘读取配置，就地更新（保持 config 对象引用不变）。"""
        if not os.path.exists(self.config_path):
            return
        try:
            with open(self.config_path, 'r', encoding='utf-8') as f:
                loaded = json.load(f)
        except Exception as e:
            print(f"配置文件重新加载失败: {e}")
            return
        self._config.clear()
        self._config.update(loaded)
        self.normalize()

    def writable(self) -> bool:
        """配置文件是否可写（Web 在线编辑配置的前提）。"""
        return os.access(self.config_path, os.W_OK) if os.path.exists(self.config_path) else False

    @property
    def cities(self) -> List[Dict[str, str]]:
        return self._config.get("cities", [])

    @cities.setter
    def cities(self, value: List[Dict[str, str]]) -> None:
        self._config["cities"] = value

    @property
    def send_time(self) -> str:
        return self._config.get("send_time", "09:00")

    @send_time.setter
    def send_time(self, value: str) -> None:
        self._config["send_time"] = value

    @property
    def amap_api_key(self) -> str:
        return self._config.get("amap_api_key", "")

    @amap_api_key.setter
    def amap_api_key(self, value: str) -> None:
        self._config["amap_api_key"] = value

    @property
    def dingtalk_webhook(self) -> str:
        return self._config.get("dingtalk_webhook", "")

    @dingtalk_webhook.setter
    def dingtalk_webhook(self, value: str) -> None:
        self._config["dingtalk_webhook"] = value

    @property
    def dingtalk_secret(self) -> str:
        return self._config.get("dingtalk_secret", "")

    @dingtalk_secret.setter
    def dingtalk_secret(self, value: str) -> None:
        self._config["dingtalk_secret"] = value

    @property
    def tianapi_key(self) -> str:
        return self._config.get("tianapi_key", "")

    @tianapi_key.setter
    def tianapi_key(self, value: str) -> None:
        self._config["tianapi_key"] = value

    @property
    def wechatwork_webhook(self) -> str:
        return self._config.get("wechatwork_webhook", "")

    @wechatwork_webhook.setter
    def wechatwork_webhook(self, value: str) -> None:
        self._config["wechatwork_webhook"] = value

    @property
    def feishu_webhook(self) -> str:
        return self._config.get("feishu_webhook", "")

    @feishu_webhook.setter
    def feishu_webhook(self, value: str) -> None:
        self._config["feishu_webhook"] = value

    @property
    def enabled_platforms(self) -> List[str]:
        return self._config.get("enabled_platforms", ["dingtalk"])

    @enabled_platforms.setter
    def enabled_platforms(self, value: List[str]) -> None:
        self._config["enabled_platforms"] = value

    @property
    def log_level(self) -> str:
        return self._config.get("log_level", "INFO")

    @log_level.setter
    def log_level(self, value: str) -> None:
        self._config["log_level"] = value

    @property
    def log_path(self) -> str:
        return self._config.get("log_path", "logs/dingtalk_bot.log")

    @log_path.setter
    def log_path(self, value: str) -> None:
        self._config["log_path"] = value

    @property
    def retry_times(self) -> int:
        return coerce_int(self._config.get("retry_times", 3), 3, 0)

    @property
    def retry_delay(self) -> int:
        return coerce_int(self._config.get("retry_delay", 5), 5, 0)

    @property
    def timeout(self) -> int:
        return coerce_int(self._config.get("timeout", 10), 10, 1)

    @property
    def web_password_hash(self) -> str:
        """Web 管理界面的登录口令哈希（PBKDF2-SHA256），明文口令不落盘。"""
        return self._config.get("web_password_hash", "")

    @web_password_hash.setter
    def web_password_hash(self, value: str) -> None:
        self._config["web_password_hash"] = value

    @property
    def scheduler_enabled(self) -> bool:
        """定时推送总开关。关闭后 Web 端仍可手动推送。"""
        return coerce_bool(self._config.get("scheduler_enabled", True), True)

    @scheduler_enabled.setter
    def scheduler_enabled(self, value: bool) -> None:
        self._config["scheduler_enabled"] = coerce_bool(value, True)

    def get(self, key: str, default: Any = None) -> Any:
        return self._config.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._config[key] = value

    def all(self) -> Dict[str, Any]:
        """配置全量副本。调用方输出到外部前必须走 masked_dict 脱敏。"""
        return dict(self._config)


# --------------------------------------------------------------------- #
#  敏感字段脱敏
#  所有对外输出配置的路径都必须走 masked_dict，不允许各自拼装掩码规则。
# --------------------------------------------------------------------- #

SENSITIVE_KEYS = {
    "amap_api_key",
    "dingtalk_webhook",
    "dingtalk_secret",
    "tianapi_key",
    "wechatwork_webhook",
    "feishu_webhook",
    "web_password_hash",
}


def is_sensitive_key(key: str) -> bool:
    return key in SENSITIVE_KEYS


def mask_value(value: str) -> str:
    """敏感值掩码：保留末尾 4 位，其余用圆点代替。未配置时返回占位符。"""
    if not value:
        return "未配置"
    tail = value[-4:] if len(value) >= 4 else value
    return f"••••{tail}"


def masked_dict(data: Dict[str, Any]) -> Dict[str, Any]:
    """返回脱敏后的配置副本。键顺序与原字典一致。"""
    result: Dict[str, Any] = {}
    for key, value in data.items():
        if is_sensitive_key(key):
            result[key] = mask_value(value) if isinstance(value, str) else value
        else:
            result[key] = value
    return result


config = ConfigManager()
