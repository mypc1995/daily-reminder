# -*- coding: utf-8 -*-
"""
配置类型归一回归测试

背景：Web 管理台保存配置时，表单提交的数值是字符串，曾被原样写进 config.json，
导致 range("3") / socket 超时直接抛 TypeError，天气取数整条失败。
此处的用例锁住「读入即归一、落盘写真类型」这个约束。

不联网，可直接在容器内运行：

    docker exec daily-reminder python3 /app/tests/test_config.py
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config_manager import (
    ConfigManager,
    coerce_bool,
    coerce_int,
)


def write_config(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)


def read_config(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


BASE = {
    "cities": [{"name": "上海", "code": "310000"}],
    "send_time": "09:00",
    "amap_api_key": "f" * 32,
    "dingtalk_webhook": "https://oapi.dingtalk.com/robot/send?access_token=abc",
    "dingtalk_secret": "SEC" + "0" * 61,
    "tianapi_key": "",
    "enabled_platforms": ["dingtalk"],
    "log_level": "INFO",
    "log_path": "logs/dingtalk_bot.log",
}


class CoerceHelperTest(unittest.TestCase):

    def test_coerce_int(self):
        self.assertEqual(coerce_int("3", 3), 3)
        self.assertEqual(coerce_int("3.0", 3), 3)
        self.assertEqual(coerce_int(3, 3), 3)
        self.assertEqual(coerce_int("abc", 3), 3)
        self.assertEqual(coerce_int(None, 3), 3)
        self.assertEqual(coerce_int(True, 3), 3, "布尔不该被当成 1")

    def test_coerce_int_minimum(self):
        self.assertEqual(coerce_int("0", 10, minimum=1), 10, "低于最小值回落默认")
        self.assertEqual(coerce_int("-5", 5, minimum=0), 5, "负数回落默认")

    def test_coerce_bool(self):
        for word in ("false", "False", "0", "no", "off", ""):
            self.assertIs(coerce_bool(word, True), False, word)
        for word in ("true", "True", "1", "yes", "on"):
            self.assertIs(coerce_bool(word, True), True, word)
        self.assertIs(coerce_bool(True, False), True)
        self.assertIs(coerce_bool(0, True), False)
        self.assertIs(coerce_bool("莫名其妙", default=False), False, "无法识别时用默认值")


class LegacyStringConfigTest(unittest.TestCase):
    """核心回归：已是字符串的旧配置，读出来必须是真类型"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "config.json")
        legacy = dict(BASE)
        legacy.update({"retry_times": "3", "retry_delay": "5", "timeout": "10",
                       "scheduler_enabled": "false"})
        write_config(self.path, legacy)
        self.cfg = ConfigManager(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_numeric_fields_are_int(self):
        self.assertIsInstance(self.cfg.retry_times, int)
        self.assertIsInstance(self.cfg.retry_delay, int)
        self.assertIsInstance(self.cfg.timeout, int)
        self.assertEqual((self.cfg.retry_times, self.cfg.retry_delay, self.cfg.timeout), (3, 5, 10))

    def test_scheduler_disabled_string_is_false(self):
        """bool("false") 是 True，这条用例防止调度开关失效"""
        self.assertIs(self.cfg.scheduler_enabled, False)

    def test_range_works(self):
        """正是 range(retry_times) 当初抛的异常"""
        self.assertEqual(list(range(self.cfg.retry_times)), [0, 1, 2])

    def test_other_fields_untouched(self):
        self.assertEqual(self.cfg.cities, BASE["cities"])
        self.assertEqual(self.cfg.send_time, "09:00")
        self.assertEqual(self.cfg.amap_api_key, BASE["amap_api_key"])

    def test_save_writes_real_types(self):
        self.cfg.save_config()
        saved = read_config(self.path)
        self.assertIsInstance(saved["retry_times"], int)
        self.assertIsInstance(saved["retry_delay"], int)
        self.assertIsInstance(saved["timeout"], int)
        self.assertIs(saved["scheduler_enabled"], False)

    def test_set_then_save_normalizes(self):
        """模拟 Web 提交字符串后保存：落盘必须是真类型"""
        self.cfg.set("retry_times", "7")
        self.cfg.set("timeout", "20")
        self.cfg.save_config()
        saved = read_config(self.path)
        self.assertEqual(saved["retry_times"], 7)
        self.assertEqual(saved["timeout"], 20)


class ReloadTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "config.json")
        good = dict(BASE)
        good.update({"retry_times": 3, "retry_delay": 5, "timeout": 10, "scheduler_enabled": True})
        write_config(self.path, good)
        self.cfg = ConfigManager(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_reload_normalizes(self):
        bad = dict(BASE)
        bad.update({"retry_times": "4", "retry_delay": "6", "timeout": "15",
                    "scheduler_enabled": "false"})
        write_config(self.path, bad)
        self.cfg.reload()
        self.assertEqual((self.cfg.retry_times, self.cfg.retry_delay, self.cfg.timeout), (4, 6, 15))
        self.assertIs(self.cfg.scheduler_enabled, False)

    def test_reload_keeps_holidays(self):
        with_holidays = dict(BASE)
        with_holidays["holidays"] = {"2026": {"国庆节": {"start": "2026-10-01", "end": "2026-10-07"}}}
        write_config(self.path, with_holidays)
        self.cfg.reload()
        self.assertIn("holidays", self.cfg.all())


class InvalidValueTest(unittest.TestCase):

    def test_bad_values_fall_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            bad = dict(BASE)
            bad.update({"retry_times": "很多", "retry_delay": "", "timeout": "0"})
            write_config(path, bad)
            cfg = ConfigManager(path)
            self.assertEqual(cfg.retry_times, 3)
            self.assertEqual(cfg.retry_delay, 5)
            self.assertEqual(cfg.timeout, 10, "timeout 最小为 1，0 应回落默认")


if __name__ == "__main__":
    unittest.main(verbosity=2)
