# -*- coding: utf-8 -*-
"""
天气 API 封装
使用高德天气 API 获取实时天气数据
"""
import json
import logging
from typing import Dict, List, Optional, Any
from datetime import datetime
from config_manager import config
from utils import retry_request

logger = logging.getLogger(__name__)


class WeatherAPIError(Exception):
    pass


class WeatherData:
    def __init__(self, city: str, data: Dict[str, Any]):
        self.city = city
        self.data = data

    @property
    def temperature(self) -> str:
        return self.data.get("temperature", "未知")

    @property
    def weather(self) -> str:
        return self.data.get("weather", "未知")

    @property
    def wind(self) -> str:
        return self.data.get("wind", "未知")

    @property
    def aqi(self) -> str:
        return self.data.get("aqi", "未知")

    @property
    def aqi_level(self) -> str:
        return self.data.get("aqi_level", "未知")

    @property
    def update_time(self) -> str:
        return self.data.get("update_time", "")

    @property
    def humidity(self) -> str:
        return self.data.get("humidity", "")

    def to_markdown(self) -> str:
        return (
            f"**{self.city}**\n"
            f"- 温度: {self.temperature}℃\n"
            f"- 天气: {self.weather}\n"
            f"- 湿度: {self.humidity}%\n"
            f"- 风力: {self.wind}"
        )


class WeatherClient:
    def __init__(self, api_key: str = None):
        self.api_key = api_key or config.amap_api_key
        self.base_url = "https://restapi.amap.com/v3"
        self.retry_times = config.retry_times
        self.retry_delay = config.retry_delay
        self.timeout = config.timeout

    def _get_aqi_level(self, aqi_str: str) -> str:
        try:
            aqi = int(aqi_str)
        except (ValueError, TypeError):
            return "未知"
        if aqi <= 50:
            return "优"
        elif aqi <= 100:
            return "良"
        elif aqi <= 150:
            return "轻度污染"
        elif aqi <= 200:
            return "中度污染"
        elif aqi <= 300:
            return "重度污染"
        else:
            return "严重污染"

    def get_weather(self, city_code: str, city_name: str = None) -> WeatherData:
        params = {
            "key": self.api_key,
            "city": city_code,
            "extensions": "base",
            "output": "json",
        }
        url = f"{self.base_url}/weather/weatherInfo"

        result = retry_request(
            method="GET",
            url=url,
            params=params,
            timeout=self.timeout,
            retry_times=self.retry_times,
            retry_delay=self.retry_delay,
            success_check=lambda r: r.get("status") == "1",
            error_msg_key="info",
        )

        lives = result.get("lives", [])
        if lives:
            live = lives[0]
            weather_info = {
                "temperature": live.get("temperature", "未知"),
                "weather": live.get("weather", "未知"),
                "wind": f"{live.get('winddirection', '')}风 {live.get('windpower', '')}级",
                "humidity": live.get("humidity", "未知"),
                "aqi": live.get("aqi", "未知"),
                "aqi_level": self._get_aqi_level(live.get("aqi", "未知")),
                "update_time": live.get("reporttime", ""),
            }
        else:
            forecasts = result.get("forecasts", [])
            if forecasts and forecasts[0].get("casts"):
                cast = forecasts[0]["casts"][0]
                weather_info = {
                    "temperature": cast.get("dayTemp", "未知"),
                    "weather": cast.get("dayWeather", "未知"),
                    "wind": f"{cast.get('dayWind', '')}风 {cast.get('dayPower', '')}级",
                    "humidity": "未知",
                    "aqi": "未知",
                    "aqi_level": "未知",
                    "update_time": "",
                }
            else:
                raise WeatherAPIError("未获取到天气数据")

        logger.info(f"成功获取{city_name or city_code}天气数据: {weather_info}")
        return WeatherData(city_name or city_code, weather_info)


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
                weather = self.client.get_weather(city_code, city_name)
                results.append(weather)
            except Exception as e:
                logger.error(f"获取{city.get('name', '未知')}天气失败: {e}")
        return results

    def get_weather_markdown(self, cities: List[Dict[str, str]]) -> str:
        weathers = self.get_weather_for_cities(cities)
        if not weathers:
            return "⚠️ 暂时无法获取天气信息"
        md_parts = ["## 🌤️ 今日天气\n"]
        for w in weathers:
            md_parts.append(w.to_markdown())
            md_parts.append("\n---\n")
        return "".join(md_parts[:-1])
