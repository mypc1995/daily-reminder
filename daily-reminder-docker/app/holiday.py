# -*- coding: utf-8 -*-
"""
节假日/调休管理模块
支持多年度（默认当前年度），自动识别公历+农历节日

数据来源有两层：
  1) 内置表（本文件里的 _HOLIDAYS_BY_YEAR / _WORKDAYS_BY_YEAR），是默认兜底
  2) config.json 里的 holidays / workdays 覆盖，Web 管理界面可在线编辑

只要 config.json 里存在 holidays 或 workdays，就以它为准；
不存在则用内置表。改完立即生效，不需要重启容器。
"""
import logging
from typing import Any, List, Tuple, Dict, Optional, Set
from datetime import datetime, date, timedelta
from lunardate import LunarDate

from config_manager import config

logger = logging.getLogger(__name__)

# 节假日及调休数据，按年度分块
#
# 数据来源：国务院办公厅关于 20XX 年部分节假日安排的通知
#   2026：国办发明电〔2025〕7号（2025-11-04 发布）
#   2027：国办发明电〔2026〕10号（2026-11-05 发布）
# 每年 11 月底前后国办会发布次年安排，届时核对本表即可，无需改代码逻辑。
_HOLIDAYS_BY_YEAR = {
    2026: {
        "元旦": [(2026, 1, 1), (2026, 1, 2), (2026, 1, 3)],
        "春节": [
            (2026, 2, 15), (2026, 2, 16), (2026, 2, 17),
            (2026, 2, 18), (2026, 2, 19), (2026, 2, 20),
            (2026, 2, 21), (2026, 2, 22), (2026, 2, 23),
        ],
        "清明节": [(2026, 4, 4), (2026, 4, 5), (2026, 4, 6)],
        "劳动节": [(2026, 5, 1), (2026, 5, 2), (2026, 5, 3), (2026, 5, 4), (2026, 5, 5)],
        "端午节": [(2026, 6, 19), (2026, 6, 20), (2026, 6, 21)],
        "中秋节": [(2026, 9, 25), (2026, 9, 26), (2026, 9, 27)],
        "国庆节": [
            (2026, 10, 1), (2026, 10, 2), (2026, 10, 3),
            (2026, 10, 4), (2026, 10, 5), (2026, 10, 6), (2026, 10, 7),
        ],
    },
    2027: {
        # 2027-01-01(周五)至01-03(周日)，共3天，无调休
        "元旦": [(2027, 1, 1), (2027, 1, 2), (2027, 1, 3)],
        # 2027-02-05(除夕 周五)至02-13(正月初八 周六)，共9天
        "春节": [
            (2027, 2, 5), (2027, 2, 6), (2027, 2, 7),
            (2027, 2, 8), (2027, 2, 9), (2027, 2, 10),
            (2027, 2, 11), (2027, 2, 12), (2027, 2, 13),
        ],
        # 2027-04-03(周六)至04-05(周一)，共3天
        "清明节": [(2027, 4, 3), (2027, 4, 4), (2027, 4, 5)],
        # 2027-05-01(周六)至05-05(周三)，共5天
        "劳动节": [(2027, 5, 1), (2027, 5, 2), (2027, 5, 3), (2027, 5, 4), (2027, 5, 5)],
        # 2027-06-09(周三)，共1天
        "端午节": [(2027, 6, 9)],
        # 2027-09-15(周三)，共1天
        "中秋节": [(2027, 9, 15)],
        # 2027-10-01(周五)至10-07(周四)，共7天
        "国庆节": [
            (2027, 10, 1), (2027, 10, 2), (2027, 10, 3),
            (2027, 10, 4), (2027, 10, 5), (2027, 10, 6), (2027, 10, 7),
        ],
    },
}

_WORKDAYS_BY_YEAR = {
    2026: {
        (2026, 1, 4),
        (2026, 2, 14),
        (2026, 2, 28),
        (2026, 5, 9),
        (2026, 9, 20),
        (2026, 10, 10),
    },
    # 2027 调休补班日（国办发明电〔2026〕10号）
    2027: {
        # 春节调休：1月31日(周日)、2月14日(周日)上班
        (2027, 1, 31),
        (2027, 2, 14),
        # 劳动节调休：5月8日(周六)上班
        (2027, 5, 8),
        # 国庆调休：9月26日(周日)、10月9日(周六)上班
        (2027, 9, 26),
        (2027, 10, 9),
    },
}


# --------------------------------------------------------------------- #
#  生效中的节假日表
#  config.json 里的 holidays / workdays 优先，没有就用上面的内置表。
# --------------------------------------------------------------------- #

_active_holidays: Dict[int, Dict[str, List[Tuple[int, int, int]]]] = {}
_active_workdays: Dict[int, Set[Tuple[int, int, int]]] = {}


def _parse_date_item(item) -> Optional[Tuple[int, int, int]]:
    """接受 "2027-01-01" 或 (2027, 1, 1) 两种写法。"""
    if isinstance(item, (list, tuple)) and len(item) == 3:
        try:
            return (int(item[0]), int(item[1]), int(item[2]))
        except (TypeError, ValueError):
            return None
    if isinstance(item, str):
        parts = item.split("-")
        if len(parts) == 3:
            try:
                return (int(parts[0]), int(parts[1]), int(parts[2]))
            except ValueError:
                return None
    return None


def _expand_range(start, end) -> List[Tuple[int, int, int]]:
    """把 {"start": "2027-02-05", "end": "2027-02-13"} 展开成逐日列表。"""
    start_parsed = _parse_date_item(start)
    end_parsed = _parse_date_item(end) or start_parsed
    if not start_parsed or not end_parsed:
        return []
    try:
        s = date(*start_parsed)
        e = date(*end_parsed)
    except ValueError:
        return []
    if e < s:
        s, e = e, s
    out = []
    d = s
    while d <= e:
        out.append((d.year, d.month, d.day))
        d += timedelta(days=1)
    return out


def _parse_holidays(raw) -> Dict[int, Dict[str, List[Tuple[int, int, int]]]]:
    """
    config 里的节假日表 -> 内部结构。

    支持两种节日写法：
      {"start": "2027-02-05", "end": "2027-02-13"}   区间（Web 界面用的就是这种）
      ["2027-02-05", "2027-02-06"]                   逐日列表
    """
    result: Dict[int, Dict[str, List[Tuple[int, int, int]]]] = {}
    for year_key, festivals in (raw or {}).items():
        try:
            year = int(year_key)
        except (TypeError, ValueError):
            logger.warning(f"节假日表年度键非法：{year_key}，已忽略")
            continue
        bucket: Dict[str, List[Tuple[int, int, int]]] = {}
        for name, spec in (festivals or {}).items():
            dates: List[Tuple[int, int, int]] = []
            if isinstance(spec, dict) and spec.get("start"):
                dates = _expand_range(spec.get("start"), spec.get("end"))
            elif isinstance(spec, (list, tuple)):
                for item in spec:
                    parsed = _parse_date_item(item)
                    if parsed:
                        dates.append(parsed)
            if dates:
                bucket[str(name)] = sorted(set(dates))
        if bucket:
            result[year] = bucket
    return result


def _parse_workdays(raw) -> Dict[int, Set[Tuple[int, int, int]]]:
    """config 里的补班日表 -> 内部结构。"""
    result: Dict[int, Set[Tuple[int, int, int]]] = {}
    for year_key, dates in (raw or {}).items():
        try:
            year = int(year_key)
        except (TypeError, ValueError):
            logger.warning(f"补班日表年度键非法：{year_key}，已忽略")
            continue
        parsed_set = set()
        for item in dates or []:
            parsed = _parse_date_item(item)
            if parsed:
                parsed_set.add(parsed)
        if parsed_set:
            result[year] = parsed_set
    return result


def load_tables():
    """载入生效中的节假日表。config 有就用 config 的，否则用内置表。"""
    global _active_holidays, _active_workdays
    cfg_holidays = config.get("holidays")
    cfg_workdays = config.get("workdays")
    _active_holidays = _parse_holidays(cfg_holidays) if cfg_holidays else _HOLIDAYS_BY_YEAR
    _active_workdays = _parse_workdays(cfg_workdays) if cfg_workdays else _WORKDAYS_BY_YEAR
    return _active_holidays, _active_workdays


def active_holidays(year: int) -> Dict[str, List[Tuple[int, int, int]]]:
    return _active_holidays.get(year, {})


def active_workdays(year: int) -> Set[Tuple[int, int, int]]:
    return _active_workdays.get(year, set())


def table_source() -> str:
    """当前节假日数据的来源：config（Web 自定义）还是 builtin（内置表）。"""
    return "config" if (config.get("holidays") or config.get("workdays")) else "builtin"


def _fmt_date(tup) -> str:
    return "%04d-%02d-%02d" % tup


def holidays_view() -> Dict[str, Any]:
    """Web 界面用的节假日表视图：config 覆盖优先，否则用内置表。"""
    cfg_holidays = config.get("holidays")
    cfg_workdays = config.get("workdays")

    holidays: Dict[str, Dict[str, Dict[str, str]]] = {}
    if cfg_holidays:
        for year_key, festivals in (cfg_holidays or {}).items():
            entry = {}
            for name, spec in (festivals or {}).items():
                if isinstance(spec, dict):
                    start = str(spec.get("start") or "")
                    end = str(spec.get("end") or start)
                else:
                    dates = [_parse_date_item(x) for x in (spec or [])]
                    dates = [d for d in dates if d]
                    if not dates:
                        continue
                    start = _fmt_date(min(dates))
                    end = _fmt_date(max(dates))
                if start:
                    entry[str(name)] = {"start": start, "end": end}
            holidays[str(year_key)] = entry
    else:
        for year, festivals in _HOLIDAYS_BY_YEAR.items():
            entry = {}
            for name, dates in festivals.items():
                if not dates:
                    continue
                entry[name] = {"start": _fmt_date(min(dates)), "end": _fmt_date(max(dates))}
            holidays[str(year)] = entry

    workdays: Dict[str, List[str]] = {}
    if cfg_workdays:
        for year_key, dates in (cfg_workdays or {}).items():
            workdays[str(year_key)] = [str(d) for d in (dates or [])]
    else:
        for year, dates in _WORKDAYS_BY_YEAR.items():
            workdays[str(year)] = sorted(_fmt_date(d) for d in dates)

    years = sorted(set(list(holidays.keys()) + list(workdays.keys())))
    return {
        "source": table_source(),
        "years": years,
        "holidays": holidays,
        "workdays": workdays,
    }


class HolidayManager:
    """
    节假日/调休管理
    支持通过 year 参数切换年度，默认使用当前年份
    """

    def __init__(self, year: int = None):
        self.year = year or datetime.now().year
        self._init_holidays()

    def _init_holidays(self):
        self.holidays = active_holidays(self.year)
        self.workdays = active_workdays(self.year)

    def reload(self):
        """重新载入生效中的节假日表（Web 端保存配置后调用）。"""
        load_tables()
        self._init_holidays()
        logger.info(f"节假日表已重新载入，来源：{table_source()}")

    def set_year(self, year: int):
        """切换年度（如进入下一年时调用）"""
        self.year = year
        self._init_holidays()

    # ------------------------------------------------------------------ #
    #  日期判断
    # ------------------------------------------------------------------ #

    def is_holiday(self, check_date: date) -> bool:
        # 按被检查日期自身的年份取表：跨年时不必先 set_year
        t = (check_date.year, check_date.month, check_date.day)
        for dates in active_holidays(check_date.year).values():
            if t in dates:
                return True
        return False

    def is_workday(self, check_date: date) -> bool:
        """
        是否推送日。

        规则：调休补班日照常推送，法定节假日一律不推送。
          1) 补班日优先：即使是周六周日也要上班（国办安排里的「X月X日上班」）
          2) 法定节假日：落在周一至周五的假期同样放假，不推送
          3) 其余按周一至周五
        """
        t = (check_date.year, check_date.month, check_date.day)
        if t in active_workdays(check_date.year):
            return True
        if self.is_holiday(check_date):
            return False
        return check_date.weekday() < 5  # 周一到周五

    def is_send_day(self, check_date: date = None) -> bool:
        if check_date is None:
            check_date = date.today()
        # 跨年自动切换
        if check_date.year != self.year:
            logger.warning(f"检测到年份变化 {self.year} -> {check_date.year}，自动切换节假日数据")
            self.set_year(check_date.year)
        return self.is_workday(check_date)

    # ------------------------------------------------------------------ #
    #  倒计时 / 下一个休息日
    # ------------------------------------------------------------------ #

    def get_next_rest_day(self, from_date: date = None) -> Tuple[date, str]:
        if from_date is None:
            from_date = date.today()
        check_date = from_date + timedelta(days=1)
        for _ in range(14):
            if not self.is_workday(check_date):
                wd = check_date.weekday()
                if wd in (5, 6):
                    day_type = "周六" if wd == 5 else "周日"
                else:
                    day_type = self._get_holiday_name(check_date) or "休息日"
                return check_date, day_type
            check_date += timedelta(days=1)
        return from_date + timedelta(days=7), "周末"

    def get_days_until(self, target_date: date, from_date: date = None) -> int:
        if from_date is None:
            from_date = date.today()
        return (target_date - from_date).days

    def _get_holiday_name(self, check_date: date) -> str:
        t = (check_date.year, check_date.month, check_date.day)
        for name, dates in active_holidays(check_date.year).items():
            if t in dates:
                return name
        return ""

    def get_next_holidays(self, from_date: date = None, count: int = 2) -> List[Dict]:
        """
        未来最近的若干个法定节假日。

        同时查 from_date 所在年份与下一年：只查当年表的话，
        每年 12 月底「近期节假日」会整整显示「无」——元旦已经近在眼前，
        却是下一年的日期。2027 年的安排在 2026 年 11 月底就已由国办发布。
        """
        if from_date is None:
            from_date = date.today()
        all_holidays = []
        for year in (from_date.year, from_date.year + 1):
            for name, dates in active_holidays(year).items():
                for d in dates:
                    hd = date(d[0], d[1], d[2])
                    if hd >= from_date:
                        all_holidays.append(
                            {
                                "name": name,
                                "date": hd,
                                "days": self.get_days_until(hd, from_date),
                            }
                        )
        all_holidays.sort(key=lambda x: x["date"])
        result = []
        seen = set()
        for h in all_holidays:
            if h["name"] not in seen:
                result.append(h)
                seen.add(h["name"])
                if len(result) >= count:
                    break
        return result

    def get_rest_countdown(self, from_date: date = None) -> str:
        if from_date is None:
            from_date = date.today()
        if not self.is_workday(from_date):
            return "0"
        next_rest, rest_type = self.get_next_rest_day(from_date)
        days = self.get_days_until(next_rest, from_date)
        return f"{days}天({rest_type})"

    def get_holiday_countdown(self, from_date: date = None) -> str:
        if from_date is None:
            from_date = date.today()
        next_holidays = self.get_next_holidays(from_date, count=4)
        if not next_holidays:
            return "无"
        parts = []
        for h in next_holidays:
            d = h["days"]
            if d == 0:
                parts.append(f"{h['name']} (今天)")
            elif d == 1:
                parts.append(f"{h['name']} (明天)")
            else:
                parts.append(f"{h['name']} ({d}天)")
        return " | ".join(parts)

    # ------------------------------------------------------------------ #
    #  农历 / 日期信息
    # ------------------------------------------------------------------ #

    def get_lunar_date(self, check_date: date = None) -> str:
        if check_date is None:
            check_date = date.today()
        try:
            lunar = LunarDate.fromSolarDate(
                check_date.year, check_date.month, check_date.day
            )
            month_names = [
                "", "正", "二", "三", "四", "五", "六",
                "七", "八", "九", "十", "冬", "腊",
            ]
            day_names = [
                "", "初一", "初二", "初三", "初四", "初五",
                "初六", "初七", "初八", "初九", "初十",
                "十一", "十二", "十三", "十四", "十五",
                "十六", "十七", "十八", "十九", "二十",
                "廿一", "廿二", "廿三", "廿四", "廿五",
                "廿六", "廿七", "廿八", "廿九", "三十",
            ]
            month_str = month_names[lunar.month]
            day_str = day_names[lunar.day]
            special = {
                (1, 1): "春节",
                (1, 15): "元宵节",
                (5, 5): "端午节",
                (8, 15): "中秋节",
                (9, 9): "重阳节",
            }
            return special.get((lunar.month, lunar.day), f"农历{month_str}月{day_str}")
        except Exception as e:
            logger.warning(f"农历日期计算失败: {e}")
            return ""

    def get_solar_date(self, check_date: date = None) -> str:
        if check_date is None:
            check_date = date.today()
        return f"{check_date.month}月{check_date.day}日"

    def get_date_info(self, check_date: date = None) -> str:
        if check_date is None:
            check_date = date.today()
        solar = self.get_solar_date(check_date)
        lunar = self.get_lunar_date(check_date)
        return f"{solar} ({lunar})" if lunar else solar

    def get_holiday_info_markdown(self) -> str:
        rest_countdown = self.get_rest_countdown()
        holiday_countdown = self.get_holiday_countdown()
        date_info = self.get_date_info()
        return (
            f"**📅 {date_info}**\n\n"
            f"**倒计时信息**\n"
            f"- 距离下一个休息日: {rest_countdown}\n"
            f"- 近期节假日: {holiday_countdown}"
        )


# 先载入生效中的表，再创建单例
load_tables()
holiday_manager = HolidayManager()
