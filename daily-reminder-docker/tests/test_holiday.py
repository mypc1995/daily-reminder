# -*- coding: utf-8 -*-
"""
节假日与推送判定回归测试

只依赖标准库，可直接在容器内运行：
    docker exec daily-reminder python3 /app/tests/test_holiday.py
"""
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from holiday import holiday_manager, _HOLIDAYS_BY_YEAR, _WORKDAYS_BY_YEAR


def expected_push(d: date) -> bool:
    """规则定义：补班日照常推送，法定节假日一律不推送，其余按周一至周五。"""
    t = (d.year, d.month, d.day)
    if t in _WORKDAYS_BY_YEAR.get(d.year, set()):
        return True
    for dates in _HOLIDAYS_BY_YEAR.get(d.year, {}).values():
        if t in dates:
            return False
    return d.weekday() < 5


class HolidayRulesTest(unittest.TestCase):

    def test_full_year_matches_spec(self):
        """2026、2027 逐日比对：实现与规则定义必须完全一致"""
        for year in (2026, 2027):
            d = date(year, 1, 1)
            while d.year == year:
                self.assertEqual(
                    holiday_manager.is_send_day(d), expected_push(d),
                    f"{d} 判定与规则不符",
                )
                d += timedelta(days=1)

    def test_statutory_holidays_not_pushed(self):
        """法定节假日（含落在周一至周五的）一律不推送"""
        checked = 0
        for year in (2026, 2027):
            for name, dates in _HOLIDAYS_BY_YEAR[year].items():
                for tup in dates:
                    d = date(*tup)
                    self.assertTrue(holiday_manager.is_holiday(d), f"{d} 应识别为法定假日")
                    self.assertFalse(
                        holiday_manager.is_send_day(d), f"{d}（{name}）不应推送"
                    )
                    checked += 1
        self.assertGreater(checked, 50, "法定假期样本太少，测试没覆盖到")

    def test_makeup_workdays_pushed(self):
        """调休补班日照常推送（即使落在周六周日）"""
        for year in (2026, 2027):
            for tup in _WORKDAYS_BY_YEAR[year]:
                d = date(*tup)
                self.assertFalse(holiday_manager.is_holiday(d), f"{d} 不应是法定假日")
                self.assertTrue(holiday_manager.is_send_day(d), f"{d}（调休补班）应推送")

    def test_weekend_not_pushed(self):
        """普通周末不推送"""
        d = date(2026, 11, 7)  # 周六
        while d.year == 2026:
            if d.weekday() >= 5:
                self.assertFalse(
                    holiday_manager.is_send_day(d), f"{d}（周末）不应推送"
                )
            d += timedelta(days=1)

    def test_year_end_countdown_not_empty(self):
        """12 月底要能倒计时到下一年元旦，不能显示「无」"""
        holidays = holiday_manager.get_next_holidays(date(2026, 12, 20), count=2)
        self.assertTrue(holidays, "12 月底查不到任何节假日")
        self.assertEqual(holidays[0]["name"], "元旦")
        self.assertEqual(holidays[0]["days"], 12)  # 12-20 → 01-01

    def test_next_rest_day_reports_holiday_name(self):
        """节前最后一个工作日应指出下一个休息日是法定节假日，而不是周六"""
        nxt, kind = holiday_manager.get_next_rest_day(date(2026, 12, 31))
        self.assertEqual(nxt, date(2027, 1, 1))
        self.assertEqual(kind, "元旦")


class SchedulerSkipTest(unittest.TestCase):
    """调度器层面的端到端判定：到点了到底发不发。"""

    def test_holiday_does_not_trigger_send(self):
        """法定节假日到了发送时刻也不触发"""
        from time_control import TimeController
        from datetime import datetime
        # 2026-10-01 国庆第一天（周四）——工作日，但是法定假日
        tc = TimeController("09:00")
        self.assertFalse(tc.is_send_time(datetime(2026, 10, 1, 9, 0)),
                         "国庆当天不应触发推送")

    def test_makeup_workday_triggers_send(self):
        """调休补班日到了发送时刻照常触发"""
        from time_control import TimeController
        from datetime import datetime
        # 2026-10-10 周六 —— 非工作日，但是调休补班
        tc = TimeController("09:00")
        self.assertTrue(tc.is_send_time(datetime(2026, 10, 10, 9, 0)),
                        "调休补班日应触发推送")

    def test_normal_workday_triggers_send(self):
        """普通工作日照常触发"""
        from time_control import TimeController
        from datetime import datetime
        tc = TimeController("09:00")
        self.assertTrue(tc.is_send_time(datetime(2026, 12, 11, 9, 0)),
                        "普通工作日应触发推送")


class ConfigOverrideTest(unittest.TestCase):
    """Web 端保存的节假日表（config.json 覆盖内置表）的解析路径。"""

    def test_range_form_expands_to_days(self):
        from holiday import _parse_holidays
        parsed = _parse_holidays({"2028": {"元旦": {"start": "2028-01-01", "end": "2028-01-03"}}})
        self.assertIn(2028, parsed)
        self.assertEqual(parsed[2028]["元旦"], [(2028, 1, 1), (2028, 1, 2), (2028, 1, 3)])

    def test_date_list_form_accepted(self):
        from holiday import _parse_holidays
        parsed = _parse_holidays({"2028": {"元旦": ["2028-01-01", "2028-01-02"]}})
        self.assertEqual(len(parsed[2028]["元旦"]), 2)

    def test_reversed_range_is_normalised(self):
        from holiday import _parse_holidays
        parsed = _parse_holidays({"2028": {"元旦": {"start": "2028-01-03", "end": "2028-01-01"}}})
        self.assertEqual(parsed[2028]["元旦"], [(2028, 1, 1), (2028, 1, 2), (2028, 1, 3)])

    def test_workday_list_parsed(self):
        from holiday import _parse_workdays
        parsed = _parse_workdays({"2028": ["2028-02-06", "2028-02-20"]})
        self.assertEqual(parsed[2028], {(2028, 2, 6), (2028, 2, 20)})

    def test_bad_year_key_ignored(self):
        from holiday import _parse_holidays, _parse_workdays
        self.assertEqual(_parse_holidays({"abcd": {"元旦": ["2028-01-01"]}}), {})
        self.assertEqual(_parse_workdays({"abcd": ["2028-01-01"]}), {})

    def test_view_shape(self):
        """Web 视图结构：每个节日给起止日期，补班日给日期串"""
        from holiday import holidays_view
        view = holidays_view()
        self.assertIn("years", view)
        self.assertIn("holidays", view)
        self.assertIn("workdays", view)
        self.assertIn(view["source"], ("config", "builtin"))
        for year, festivals in view["holidays"].items():
            for name, spec in festivals.items():
                self.assertRegex(spec["start"], r"^\d{4}-\d{2}-\d{2}$", f"{year} {name}")
                self.assertRegex(spec["end"], r"^\d{4}-\d{2}-\d{2}$", f"{year} {name}")


if __name__ == "__main__":
    unittest.main(verbosity=2)