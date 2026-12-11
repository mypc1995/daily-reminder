# -*- coding: utf-8 -*-
"""
飞书机器人客户端
支持文本、富文本、Post、图片、分享会话、卡片等消息类型
"""
import json
import logging
import requests
from typing import Dict, Any, List, Optional
from config_manager import config
from utils import retry_request

logger = logging.getLogger(__name__)


class FeishuError(Exception):
    pass


class FeishuClient:
    def __init__(self, webhook: str = None):
        self.webhook = webhook or config.feishu_webhook
        self.timeout = config.timeout
        self.retry_times = config.retry_times
        self.retry_delay = config.retry_delay

    def _post(self, data: Dict[str, Any]) -> bool:
        headers = {"Content-Type": "application/json; charset=utf-8"}
        retry_request(
            method="POST",
            url=self.webhook,
            data=json.dumps(data),
            headers=headers,
            timeout=self.timeout,
            retry_times=self.retry_times,
            retry_delay=self.retry_delay,
            success_check=lambda r: r.get("code") == 0,
            error_msg_key="msg",
        )
        logger.info("飞书消息发送成功")
        return True

    def send_text(self, content: str, at_all: bool = False) -> bool:
        data = {
            "msg_type": "text",
            "content": {"text": content},
        }
        return self._post(data)

    def send_rich_text(self, title: str, content: list) -> bool:
        data = {
            "msg_type": "rich_text",
            "content": {
                "title": title,
                "elements": content,
            },
        }
        return self._post(data)

    def send_post(self, title: str, content: dict) -> bool:
        data = {
            "msg_type": "post",
            "content": {
                "post": {
                    "zh_cn": {
                        "title": title,
                        "content": content,
                    }
                }
            },
        }
        return self._post(data)

    def send_image(self, image_key: str) -> bool:
        data = {
            "msg_type": "image",
            "content": {"image_key": image_key},
        }
        return self._post(data)

    def send_share_chat(self, share_chat_id: str) -> bool:
        data = {
            "msg_type": "share_chat",
            "content": {"share_chat_id": share_chat_id},
        }
        return self._post(data)

    def send_interactive(self, card: dict) -> bool:
        data = {
            "msg_type": "interactive",
            "card": card,
        }
        return self._post(data)


class FeishuBot:
    def __init__(self, webhook: str = None):
        self.client = FeishuClient(webhook)

    def send_weather_message(self, weather_md: str, countdown_md: str, soup_md: str = None) -> bool:
        from datetime import datetime
        today = datetime.now().strftime("%Y年%m月%d日")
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
        
        logger.info(f"发送飞书天气播报消息: {today}")
        return self.client.send_text(full_content)

    def send_weather_rich_text(self, weather_md: str, countdown_md: str) -> bool:
        from datetime import datetime
        today = datetime.now().strftime("%Y年%m月%d日")
        content = [
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": f"## {today} 天气播报",
                },
            },
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": weather_md,
                },
            },
            {"tag": "hr"},
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": countdown_md,
                },
            },
        ]
        logger.info(f"发送飞书富文本天气播报消息: {today}")
        return self.client.send_rich_text(f"{today} 天气播报", content)

    def send_text_message(self, content: str) -> bool:
        return self.client.send_text(content)

    def send_custom_message(self, content: str, msg_type: str = "text") -> bool:
        if msg_type == "text":
            return self.client.send_text(content)
        elif msg_type == "rich_text":
            return self.client.send_rich_text(
                "通知",
                [{"tag": "div", "text": {"tag": "lark_md", "content": content}}],
            )
        else:
            raise ValueError(f"不支持的消息类型: {msg_type}")


feishu_bot = FeishuBot()
