# -*- coding: utf-8 -*-
"""
企业微信机器人客户端
支持文本、Markdown、图文、图片、文件等消息类型
"""
import json
import logging
import requests
from typing import Dict, Any, List, Optional
from config_manager import config
from utils import retry_request

logger = logging.getLogger(__name__)


class WeChatWorkError(Exception):
    pass


class WeChatWorkClient:
    def __init__(self, webhook: str = None):
        self.webhook = webhook or config.wechatwork_webhook
        self.timeout = config.timeout
        self.retry_times = config.retry_times
        self.retry_delay = config.retry_delay

    def _post(self, data: Dict[str, Any]) -> bool:
        headers = {"Content-Type": "application/json"}
        retry_request(
            method="POST",
            url=self.webhook,
            data=json.dumps(data),
            headers=headers,
            timeout=self.timeout,
            retry_times=self.retry_times,
            retry_delay=self.retry_delay,
            success_check=lambda r: r.get("errcode") == 0,
            error_msg_key="errmsg",
        )
        logger.info("企业微信消息发送成功")
        return True

    def send_text(
        self,
        content: str,
        mentioned_list: List[str] = None,
        mentioned_mobile_list: List[str] = None,
    ) -> bool:
        data = {
            "msgtype": "text",
            "text": {
                "content": content,
                "mentioned_list": mentioned_list or [],
                "mentioned_mobile_list": mentioned_mobile_list or [],
            },
        }
        return self._post(data)

    def send_markdown(self, content: str) -> bool:
        data = {
            "msgtype": "markdown",
            "markdown": {"content": content},
        }
        return self._post(data)

    def send_news(self, articles: List[Dict]) -> bool:
        data = {
            "msgtype": "news",
            "news": {"articles": articles},
        }
        return self._post(data)

    def send_image(self, base64_str: str, md5: str) -> bool:
        data = {
            "msgtype": "image",
            "image": {"base64": base64_str, "md5": md5},
        }
        return self._post(data)

    def send_file(self, media_id: str) -> bool:
        data = {
            "msgtype": "file",
            "file": {"media_id": media_id},
        }
        return self._post(data)


class WeChatWorkBot:
    def __init__(self, webhook: str = None):
        self.client = WeChatWorkClient(webhook)

    def send_weather_message(self, weather_md: str, countdown_md: str, soup_md: str = None) -> bool:
        from datetime import datetime
        today = f"{datetime.now().year}年{datetime.now().month}月{datetime.now().day}日"
        weekday = datetime.now().strftime("%A")
        weekday_cn = {"Monday": "周一", "Tuesday": "周二", "Wednesday": "周三", 
                      "Thursday": "周四", "Friday": "周五", "Saturday": "周六", "Sunday": "周日"}.get(weekday, weekday)
        
        # 组装消息
        lines = [
            f"## 📅 {today} {weekday_cn}",
            "",
            weather_md,
        ]
        
        lines.extend([
            "",
            "---",
            "",
            countdown_md,
        ])
        
        if soup_md:
            lines.extend([
                "",
                "---",
                "",
                "**💭 每日一句**",
                "",
                f"_{soup_md}_",
            ])
        
        full_content = "\n".join(lines)
        
        logger.info(f"发送企业微信天气播报消息: {today}")
        return self.client.send_markdown(full_content)

    def send_text_message(self, content: str) -> bool:
        return self.client.send_text(content)

    def send_custom_message(self, content: str, msg_type: str = "markdown") -> bool:
        if msg_type == "markdown":
            return self.client.send_markdown(content)
        elif msg_type == "text":
            return self.client.send_text(content)
        else:
            raise ValueError(f"不支持的消息类型: {msg_type}")


wechatwork_bot = WeChatWorkBot()
