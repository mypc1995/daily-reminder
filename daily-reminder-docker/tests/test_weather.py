# -*- coding: utf-8 -*-
"""
天气播报回归测试

不联网、不依赖真实 Key：用高德接口的真实返回结构构造样本，只测解析与拼装。
可直接在容器内运行：

    docker exec daily-reminder python3 /app/tests/test_weather.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from weather import (
    WeatherData,
    WEEK_CN,
    _fmt_range,
    _power_max,
    _precip_kind,
    _to_int,
    _is_hazy,
    build_hints,
    MAX_HINTS,
)

# 以下样本取自 extensions=base / extensions=all 的真实返回（2026-12-14 上海）
LIVE = {
    "province": "上海", "city": "上海市", "adcode": "310000",
    "weather": "雾", "temperature": "6",
    "winddirection": "东", "windpower": "≤3", "humidity": "85",
    "reporttime": "2026-12-14 12:31:33",
    "temperature_float": "6.0", "humidity_float": "85.0",
}

CASTS = [
    {"date": "2026-12-14", "week": "1", "dayweather": "阴", "nightweather": "阴",
     "daytemp": "9", "nighttemp": "5", "daywind": "北", "nightwind": "北",
     "daypower": "1-3", "nightpower": "1-3"},
    {"date": "2026-12-15", "week": "2", "dayweather": "小雨", "nightweather": "小雨",
     "daytemp": "8", "nighttemp": "4", "daywind": "北", "nightwind": "北",
     "daypower": "1-3", "nightpower": "1-3"},
    {"date": "2026-12-16", "week": "3", "dayweather": "小雨", "nightweather": "阴",
     "daytemp": "6", "nighttemp": "2", "daywind": "西北", "nightwind": "西北",
     "daypower": "1-3", "nightpower": "1-3"},
    {"date": "2026-12-17", "week": "4", "dayweather": "阴", "nightweather": "小雨",
     "daytemp": "7", "nighttemp": "4", "daywind": "东北", "nightwind": "东北",
     "daypower": "1-3", "nightpower": "1-3"},
]


def cast(date="2026-12-14", week="1", day="晴", night="晴",
         daytemp="20", nighttemp="12", daywind="北", daypower="1-3", **kw):
    d = {
        "date": date, "week": week, "dayweather": day, "nightweather": night,
        "daytemp": daytemp, "nighttemp": nighttemp,
        "daywind": daywind, "nightwind": daywind,
        "daypower": daypower, "nightpower": daypower,
    }
    d.update(kw)
    return d


class HelperTest(unittest.TestCase):
    """字段解析：接口给的是字符串，且风力有多种写法"""

    def test_to_int(self):
        self.assertEqual(_to_int("6"), 6)
        self.assertEqual(_to_int("6.0"), 6)
        self.assertEqual(_to_int("-3"), -3)
        self.assertIsNone(_to_int("未知"))
        self.assertIsNone(_to_int(None))

    def test_power_max(self):
        self.assertEqual(_power_max("1-3"), 3)
        self.assertEqual(_power_max("≤3"), 3)
        self.assertEqual(_power_max("4-5"), 5)
        self.assertEqual(_power_max("6"), 6)
        self.assertIsNone(_power_max(""))
        self.assertIsNone(_power_max(None))

    def test_precip_kind(self):
        self.assertEqual(_precip_kind("小雨"), "雨")
        self.assertEqual(_precip_kind("雷阵雨"), "雨")
        self.assertEqual(_precip_kind("中雪"), "雪")
        self.assertEqual(_precip_kind("雨夹雪"), "雨夹雪")
        self.assertIsNone(_precip_kind("阴"))
        self.assertIsNone(_precip_kind(""))

    def test_is_hazy(self):
        for t in ("雾", "霾", "浮尘", "扬沙"):
            self.assertTrue(_is_hazy(t), t)
        self.assertFalse(_is_hazy("多云"))

    def test_fmt_range(self):
        self.assertEqual(_fmt_range(5, 9), "5~9℃")
        self.assertEqual(_fmt_range(7, 7), "7℃")
        self.assertEqual(_fmt_range(None, 9), "9℃")
        self.assertEqual(_fmt_range(5, None), "5℃")
        self.assertEqual(_fmt_range(None, None), "气温未知")

    def test_week_map_covers_all_days(self):
        self.assertEqual(len(WEEK_CN), 7)
        self.assertEqual(WEEK_CN["1"], "周一")
        self.assertEqual(WEEK_CN["7"], "周日")


class MarkdownTest(unittest.TestCase):

    def test_full_block(self):
        """实况 + 预报齐全时的完整播报"""
        md = WeatherData("上海", LIVE, CASTS).to_markdown()
        lines = md.split("\n")

        self.assertEqual(lines[0], "**上海** · 雾 · 6℃ · 湿度 85% · 12:31 发布")
        self.assertIn("- 今日 阴 · 5~9℃ · 北风 1-3级", lines)
        self.assertIn("- 明日 周二 · 小雨 · 4~8℃", lines)
        self.assertIn("- 💡 明天有雨，出门带伞", lines)

    def test_detail_lines_are_list_items(self):
        """钉钉 markdown 会把连续普通行合并成一段，明细必须是列表项才能分行"""
        md = WeatherData("上海", LIVE, CASTS).to_markdown()
        for line in md.split("\n")[1:]:
            self.assertTrue(line.startswith("- "), f"未使用列表项: {line}")

    def test_live_only_degrades(self):
        """预报失败时只播实况，不出现今日/明日行，也不报错"""
        md = WeatherData("上海", LIVE, []).to_markdown()
        self.assertIn("**上海** · 雾 · 6℃", md)
        self.assertNotIn("今日", md)
        self.assertNotIn("明日", md)

    def test_forecast_only_degrades(self):
        """实况失败时用今日预报顶替天气现象，不显示"未知" """
        md = WeatherData("上海", {}, CASTS).to_markdown()
        self.assertIn("**上海** · 阴", md)
        self.assertNotIn("未知", md.split("\n")[0])
        self.assertNotIn("湿度", md.split("\n")[0])
        self.assertNotIn("发布", md, "无实况时不应出现数据发布时间")

    def test_day_night_differ(self):
        md = WeatherData("上海", LIVE, [cast(day="多云", night="小雨")]).to_markdown()
        self.assertIn("多云转小雨", md)

    def test_today_matched_by_date_not_index(self):
        """casts 顺序错位时仍按日期取今天"""
        shifted = [cast(date="2026-12-15", week="2", day="小雨"), cast(date="2026-12-16", week="3", day="阴")]
        w = WeatherData("上海", LIVE, shifted)
        # 今天(2026-12-14)不在 casts 里，退回首条，不能抛异常
        self.assertEqual(w.today["date"], "2026-12-15")
        self.assertEqual(w.tomorrow["date"], "2026-12-16")

    def test_no_markdown_crash_on_empty_casts(self):
        WeatherData("上海", LIVE, []).to_markdown()  # 不抛异常即可


class HintTest(unittest.TestCase):

    def _hints(self, live=None, casts=None):
        return build_hints(WeatherData("上海", live or LIVE, casts or []))

    def test_rain_today(self):
        hints = self._hints(casts=[cast(day="中雨", night="小雨")])
        self.assertTrue(any("带伞" in h for h in hints))

    def test_rain_tomorrow_only(self):
        hints = self._hints(casts=[cast(day="晴", night="晴"),
                                   cast(date="2026-12-15", week="2", day="小雨", night="小雨")])
        self.assertTrue(any("明天有雨" in h for h in hints))

    def test_no_duplicate_rain_hint(self):
        """今天和明天都下雨时，只提醒今天，不重复刷带伞"""
        hints = self._hints(casts=[cast(day="小雨"), cast(date="2026-12-15", week="2", day="小雨")])
        self.assertEqual(sum(1 for h in hints if "带伞" in h), 1)

    def test_snow(self):
        hints = self._hints(casts=[cast(day="中雪", night="小雪")])
        self.assertTrue(any("雪" in h and "滑" in h for h in hints))

    def test_temperature_drop(self):
        hints = self._hints(casts=[cast(daytemp="20", nighttemp="12"),
                                   cast(date="2026-12-15", week="2", daytemp="13", nighttemp="6")])
        self.assertTrue(any("降温 7℃" in h for h in hints))

    def test_small_drop_no_hint(self):
        hints = self._hints(casts=[cast(daytemp="20", nighttemp="12"),
                                   cast(date="2026-12-15", week="2", daytemp="17", nighttemp="9")])
        self.assertFalse(any("降温" in h for h in hints))

    def test_high_temp(self):
        hints = self._hints(casts=[cast(daytemp="37", nighttemp="28")])
        self.assertTrue(any("防暑" in h for h in hints))

    def test_low_temp(self):
        hints = self._hints(casts=[cast(daytemp="3", nighttemp="-2")])
        self.assertTrue(any("保暖" in h for h in hints))

    def test_diurnal_range(self):
        hints = self._hints(casts=[cast(daytemp="22", nighttemp="10")])
        self.assertTrue(any("昼夜温差 12℃" in h for h in hints))

    def test_strong_wind(self):
        hints = self._hints(casts=[cast(daypower="6-7")])
        self.assertTrue(any("防风" in h for h in hints))

    def test_haze_from_live(self):
        hints = build_hints(WeatherData("上海", dict(LIVE, weather="霾"), [cast(day="多云")]))
        self.assertTrue(any("能见度低" in h for h in hints))

    def test_max_hints_capped(self):
        """极端情况同时命中多条规则时，提示不超过 MAX_HINTS 条"""
        live = dict(LIVE, weather="雾")
        casts = [cast(daytemp="36", nighttemp="-1", day="小雨", daypower="6-7"),
                 cast(date="2026-12-15", week="2", daytemp="10", nighttemp="2")]
        hints = self._hints(live=live, casts=casts)
        self.assertLessEqual(len(hints), MAX_HINTS)
        self.assertGreaterEqual(len(hints), 1)

    def test_mild_day_no_hint(self):
        """温和的晴天不该有任何提示"""
        live = dict(LIVE, weather="晴")
        hints = self._hints(live=live, casts=[cast(daytemp="22", nighttemp="16")])
        self.assertEqual(hints, [])


class ManagerTest(unittest.TestCase):

    def test_aggregate_markdown(self):
        from weather import WeatherManager
        mgr = WeatherManager.__new__(WeatherManager)  # 不触发网络初始化
        mgr.get_weather_for_cities = lambda cities: [
            WeatherData("上海", LIVE, CASTS),
            WeatherData("杭州", LIVE, CASTS),
        ]
        md = mgr.get_weather_markdown([{"name": "上海", "code": "310000"},
                                       {"name": "杭州", "code": "330100"}])
        self.assertTrue(md.startswith("## 🌤️ 今日天气"))
        self.assertIn("**上海**", md)
        self.assertIn("**杭州**", md)

    def test_all_failed(self):
        from weather import WeatherManager
        mgr = WeatherManager.__new__(WeatherManager)
        mgr.get_weather_for_cities = lambda cities: []
        self.assertIn("暂时无法获取天气信息", mgr.get_weather_markdown([]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
