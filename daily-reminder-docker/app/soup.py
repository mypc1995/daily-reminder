# -*- coding: utf-8 -*-
"""
毒鸡汤模块
调用天行数据 API 获取每日毒鸡汤
"""
import logging
import requests
from typing import Optional
from config_manager import config
from utils import retry_request

logger = logging.getLogger(__name__)


class TianAPIError(Exception):
    pass


class SoupClient:
    def __init__(self, api_key: str = None):
        self.api_key = api_key or config.tianapi_key
        self.base_url = "https://api.tianapi.com"
        self.retry_times = config.retry_times
        self.retry_delay = config.retry_delay
        self.timeout = config.timeout

    def get_soup(self) -> Optional[str]:
        if not self.api_key:
            logger.warning("天行API密钥未配置")
            return None

        params = {"key": self.api_key, "num": 1}
        url = f"{self.base_url}/dujitang/index"

        try:
            result = retry_request(
                method="GET",
                url=url,
                params=params,
                timeout=self.timeout,
                retry_times=self.retry_times,
                retry_delay=self.retry_delay,
                success_check=lambda r: r.get("code") == 200,
                error_msg_key="msg",
            )
            content = result["newslist"][0]["content"]
            logger.info(f"获取毒鸡汤成功: {content[:30]}...")
            return content
        except Exception as e:
            logger.error(f"天行API请求失败: {e}")
            return None


class SoupManager:
    def __init__(self, api_key: str = None):
        self.client = SoupClient(api_key)
        self._cache: Optional[str] = None

    def get_soup(self) -> str:
        if self._cache:
            return self._cache
        soup = self.client.get_soup()
        if soup:
            self._cache = soup
            return soup
        return "今天也要加油鸭！💪"

    def get_soup_markdown(self) -> str:
        return self.get_soup()


soup_manager = SoupManager()
