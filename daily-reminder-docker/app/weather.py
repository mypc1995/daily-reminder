# -*- coding: utf-8 -*-
"""
天气 API 封装

数据来源：高德天气查询 https://restapi.amap.com/v3/weather/weatherInfo

接口有两个互斥的气象类型（实测确认，与文档描述略有出入）：
  - extensions=base  -> 只返回 lives（实况），含 weather / temperature /
                        winddirection / windpower / humidity / reporttime
  - extensions=all   -> 只返回 forecasts（预报），casts 实际给 **4 天**（文档写 3 天），
                        字段全为小写：dayweather/nightweather/daytemp/nighttemp/
                        daywind/nightwind/daypower/nightpower，week 是 "1"~"7" 而非"星期一"

两档都要，所以按城市各请求一次；任一档失败时降级播报，不整体失败。
接口不返回 aqi 字段，空气质量不在播报范围内。
"""
import re
import logging
from typing import Dict, List, Optional, Any
from config_manager import config
from utils import retry_request

logger = logging.getLogger(__name__)

WEEK_CN = {
    "1": "周一", "2": "周二", "3": "周三", "4": "周四",
    "5": "周五", "6": "周六", "7": "周日",
}

# 提示语最多两条，再多就淹没了天气本身
MAX_HINTS = 2


class WeatherAPIError(Exception):
    pass


def _to_int(value: Any) -> Optional[int]:
    """把 "6" / "6.0" 之类转成 int，失败返回 None"""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _power_max(power: Any) -> Optional[int]:
    """风力 "1-3" / "≤3" / "4-5" / "6" 的上限值，取串内最大数字"""
    nums = re.findall(r"\d+", str(power or ""))
    return max(int(n) for n in nums) if nums else None


def _precip_kind(text: Any) -> Optional[str]:
    """从天气现象判断降水类型，返回 "雨" / "雨夹雪" / "雪"，无降水返回 None"""
    s = str(text or "")
    if "雨夹雪" in s:
        return "雨夹雪"
    if "雨" in s:
        return "雨"
    if "雪" in s:
        return "雪"
    return None


def _is_hazy(text: Any) -> bool:
    """雾 / 霾 / 沙尘这类影响能见度的天气"""
    s = str(text or "")
    return any(k in s for k in ("雾", "霾", "浮尘", "扬沙", "沙尘"))


def _fmt_range(low: Optional[int], high: Optional[int]) -> str:
    if low is None and high is None:
        return "气温未知"
    if low is None:
        return f"{high}℃"
    if high is None:
        return f"{low}℃"
    if low == high:
        return f"{high}℃"
    return f"{low}~{high}℃"


def _today_str() -> str:
    from datetime import date
    return date.today().strftime("%Y-%m-%d")


def build_hints(weather: "WeatherData") -> List[str]:
    """
    根据实况与逐日预报生成出行提示。

    纯函数（只读 WeatherData，不发请求），便于回归测试。
    返回按优先级排序的提示语，最多 MAX_HINTS 条。
    """
    hints: List[str] = []
    today = weather.today
    tomorrow = weather.tomorrow

    today_precip = _precip_kind(today.get("dayweather")) or _precip_kind(today.get("nightweather"))
    tomorrow_precip = None
    if tomorrow:
        tomorrow_precip = (
            _precip_kind(tomorrow.get("dayweather"))
            or _precip_kind(tomorrow.get("nightweather"))
        )

    # 1. 今天的雨雪
    if today_precip == "雪":
        hints.append("今天有雪，路面湿滑，注意保暖防滑")
    elif today_precip:
        hints.append(f"今天有{today_precip}，记得带伞")

    # 2. 明天的雨雪（今天没有才提醒，否则属重复）
    if tomorrow_precip and not today_precip:
        if tomorrow_precip == "雪":
            hints.append("明天有雪，出门注意防滑")
        else:
            hints.append(f"明天有{tomorrow_precip}，出门带伞")

    # 3. 明显降温：明日最高温比今日低 5℃ 及以上
    today_high = _to_int(today.get("daytemp"))
    tomorrow_high = _to_int(tomorrow.get("daytemp")) if tomorrow else None
    if today_high is not None and tomorrow_high is not None:
        drop = today_high - tomorrow_high
        if drop >= 5:
            hints.append(f"明日降温 {drop}℃，注意添衣")

    # 4. 高温
    if today_high is not None and today_high >= 35:
        hints.append(f"最高 {today_high}℃，注意防暑补水")

    # 5. 低温结冰
    today_low = _to_int(today.get("nighttemp"))
    if today_low is not None and today_low <= 0:
        hints.append(f"最低 {today_low}℃，注意保暖防滑")

    # 6. 昼夜温差
    if today_high is not None and today_low is not None:
        diff = today_high - today_low
        if diff >= 10:
            hints.append(f"昼夜温差 {diff}℃，早晚加件外套")

    # 7. 大风
    if (_power_max(today.get("daypower")) or 0) >= 5:
        hints.append(f"白天风力 {today.get('daypower')}级，注意防风")

    # 8. 低能见度：实况优先，其次今日预报
    if _is_hazy(weather.weather) or _is_hazy(today.get("dayweather")):
        hints.append("能见度低，出行注意安全")

    return hints[:MAX_HINTS]


class WeatherData:
    """一个城市的实况 + 逐日预报"""

    def __init__(self, city: str, live: Optional[Dict[str, Any]] = None,
                 casts: Optional[List[Dict[str, Any]]] = None):
        self.city = city
        self.live = live or {}
        self.casts = casts or []

    # ---------------- 实况 ----------------
    @property
    def temperature(self) -> str:
        return self.live.get("temperature", "未知")

    @property
    def weather(self) -> str:
        # 实况缺失时退回今日预报的白天天气，避免显示"未知"
        return self.live.get("weather") or self.today.get("dayweather") or "未知"

    @property
    def humidity(self) -> str:
        return self.live.get("humidity", "")

    @property
    def wind(self) -> str:
        direction = self.live.get("winddirection")
        power = self.live.get("windpower")
        if not direction and not power:
            return "未知"
        return f"{direction}风 {power}级"

    @property
    def update_time(self) -> str:
        return self.live.get("reporttime", "")

    @property
    def aqi(self) -> str:
        # 高德该接口不返回 aqi，保留属性仅为兼容旧调用方
        return self.live.get("aqi", "未知")

    @property
    def aqi_level(self) -> str:
        return "未知"

    # ---------------- 预报 ----------------
    @property
    def today(self) -> Dict[str, Any]:
        if not self.casts:
            return {}
        # 正常情况 casts[0] 就是今天，这里仍按日期兜底，避免跨天或缓存错位
        for cast in self.casts:
            if cast.get("date") and cast.get("date") == _today_str():
                return cast
        return self.casts[0]

    @property
    def tomorrow(self) -> Dict[str, Any]:
        if len(self.casts) < 2:
            return {}
        today_date = self.today.get("date")
        for cast in self.casts:
            if cast.get("date") and today_date and cast["date"] > today_date:
                return cast
        return self.casts[1]

    @property
    def has_forecast(self) -> bool:
        return bool(self.casts)

    @property
    def today_desc(self) -> str:
        return self._day_desc(self.today)

    def _day_desc(self, cast: Dict[str, Any]) -> str:
        day = cast.get("dayweather") or ""
        night = cast.get("nightweather") or ""
        if day and night and day != night:
            return f"{day}转{night}"
        return day or night or "未知"

    # ---------------- 播报 ----------------
    def to_markdown(self) -> str:
        lines = []
        today = self.today

        # 首行：城市 + 实况。实况缺失时用今日预报最高温顶替，绝不显示"未知℃"
        head = f"**{self.city}** · {self.weather}"
        temp = self.temperature
        if _to_int(temp) is None and today:
            temp = today.get("daytemp", "")
        if _to_int(temp) is not None:
            head += f" · {temp}℃"
        if self.humidity:
            head += f" · 湿度 {self.humidity}%"
        # 发布时刻放首行，避免尾行在钉钉里与列表粘连
        if len(self.update_time) >= 16:
            head += f" · {self.update_time[11:16]} 发布"
        lines.append(head)

        # 明细一律用列表项：钉钉 markdown 会把连续普通行合并成一段，
        # 列表项才能稳定分行（旧版播报同样采用这个写法）
        if today:
            temps = _fmt_range(_to_int(today.get("nighttemp")), _to_int(today.get("daytemp")))
            line = f"- 今日 {self._day_desc(today)} · {temps}"
            if today.get("daywind"):
                line += f" · {today['daywind']}风 {today.get('daypower', '')}级"
            lines.append(line)

        tomorrow = self.tomorrow
        if tomorrow:
            week = WEEK_CN.get(str(tomorrow.get("week")), "")
            temps = _fmt_range(_to_int(tomorrow.get("nighttemp")), _to_int(tomorrow.get("daytemp")))
            when = " ".join(p for p in ("明日", week) if p)
            lines.append(f"- {when} · {self._day_desc(tomorrow)} · {temps}")

        for hint in build_hints(self):
            lines.append(f"- 💡 {hint}")

        return "\n".join(lines)


class WeatherClient:
    def __init__(self, api_key: str = None):
        self.api_key = api_key or config.amap_api_key
        self.base_url = "https://restapi.amap.com/v3"
        self.retry_times = config.retry_times
        self.retry_delay = config.retry_delay
        self.timeout = config.timeout

    def _fetch(self, city_code: str, extensions: str) -> Dict[str, Any]:
        params = {
            "key": self.api_key,
            "city": city_code,
            "extensions": extensions,
            "output": "json",
        }
        return retry_request(
            method="GET",
            url=f"{self.base_url}/weather/weatherInfo",
            params=params,
            timeout=self.timeout,
            retry_times=self.retry_times,
            retry_delay=self.retry_delay,
            success_check=lambda r: r.get("status") == "1",
            error_msg_key="info",
        )

    def get_weather(self, city_code: str, city_name: str = None) -> WeatherData:
        name = city_name or city_code
        live: Dict[str, Any] = {}
        casts: List[Dict[str, Any]] = []

        # 实况与预报分别兜底：任一档失败仍能播报另一部分
        try:
            lives = self._fetch(city_code, "base").get("lives") or []
            if lives:
                live = lives[0]
        except Exception as e:
            logger.warning(f"{name} 实况天气获取失败: {e}")

        try:
            forecasts = self._fetch(city_code, "all").get("forecasts") or []
            if forecasts:
                casts = forecasts[0].get("casts") or []
        except Exception as e:
            logger.warning(f"{name} 预报天气获取失败: {e}")

        if not live and not casts:
            raise WeatherAPIError("未获取到天气数据")

        data = WeatherData(name, live=live, casts=casts)
        logger.info(
            f"成功获取{name}天气: {data.weather} {data.temperature}℃, "
            f"预报{len(casts)}天, 提示{len(build_hints(data))}条"
        )
        return data


class WeatherManager:
    def __init__(self, api_key: str = None):
        self.client = WeatherClient(api_key)

    def get_weather_for_cities(self, cities: List[Dict[str, str]]) -> List[WeatherData]:
        results = []
        for city in cities:
            try:
                city_name = city.get("name", "")
                city_code = city.get("code", "")
                if not city_code:
                    logger.warning(f"城市{city_name}缺少代码配置")
                    continue
                results.append(self.client.get_weather(city_code, city_name))
            except Exception as e:
                logger.error(f"获取{city.get('name', '未知')}天气失败: {e}")
        return results

    def get_weather_markdown(self, cities: List[Dict[str, str]]) -> str:
        weathers = self.get_weather_for_cities(cities)
        if not weathers:
            return "⚠️ 暂时无法获取天气信息"
        return "## 🌤️ 今日天气\n\n" + "\n\n".join(w.to_markdown() for w in weathers)
