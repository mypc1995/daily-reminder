# -*- coding: utf-8 -*-
"""
钉钉机器人客户端
支持文本、Markdown、链接、ActionCard 等消息类型
"""
import json
import time as time_module
import hmac
import hashlib
import base64
import logging
import requests
from typing import Dict, Any, List, Optional
from urllib.parse import quote_plus
from config_manager import config
from utils import retry_request

logger = logging.getLogger(__name__)


class DingTalkError(Exception):
    pass


class DingTalkClient:
    def __init__(self, webhook: str = None, secret: str = None):
        self.webhook = webhook or config.dingtalk_webhook
        self.secret = secret or config.dingtalk_secret
        self.timeout = config.timeout
        # 钉钉重试由 retry_request 统一处理，次数/间隔从 config 读取
        self.retry_times = config.retry_times
        self.retry_delay = config.retry_delay

    def _generate_sign(self) -> str:
        if not self.secret:
            return ""
        timestamp = str(round(time_module.time() * 1000))
        string_to_sign = f"{timestamp}\n{self.secret}"
        hmac_code = hmac.new(
            self.secret.encode("utf-8"),
            string_to_sign.encode("utf-8"),
            digestmod=hashlib.sha256,
        ).digest()
        sign = quote_plus(base64.b64encode(hmac_code))
        return f"&timestamp={timestamp}&sign={sign}"

    def _post(self, url: str, data: Dict[str, Any]) -> bool:
        """
        使用公共 retry_request 发送 POST 请求，
        返回 True / 抛出异常（由调用方处理）。
        """
        headers = {"Content-Type": "application/json"}
        result = retry_request(
            method="POST",
            url=url,
            data=json.dumps(data),
            headers=headers,
            timeout=self.timeout,
            retry_times=self.retry_times,
            retry_delay=self.retry_delay,
            success_check=lambda r: r.get("errcode") == 0,
            error_msg_key="errmsg",
        )
        logger.info("钉钉消息发送成功")
        return True

    def send_text(
        self,
        content: str,
        at_mobiles: List[str] = None,
        is_at_all: bool = False,
    ) -> bool:
        url = self.webhook + (self._generate_sign() if self.secret else "")
        data = {
            "msgtype": "text",
            "text": {"content": content},
            "at": {
                "atMobiles": at_mobiles or [],
                "isAtAll": is_at_all,
            },
        }
        return self._post(url, data)

    def send_markdown(
        self,
        title: str,
        content: str,
        at_mobiles: List[str] = None,
        is_at_all: bool = False,
    ) -> bool:
        url = self.webhook + (self._generate_sign() if self.secret else "")
        data = {
            "msgtype": "markdown",
            "markdown": {"title": title, "text": content},
            "at": {
                "atMobiles": at_mobiles or [],
                "isAtAll": is_at_all,
            },
        }
        return self._post(url, data)

    def send_link(
        self,
        title: str,
        text: str,
        message_url: str,
        pic_url: str = "",
    ) -> bool:
        url = self.webhook + (self._generate_sign() if self.secret else "")
        data = {
            "msgtype": "link",
            "link": {
                "title": title,
                "text": text,
                "messageUrl": message_url,
                "picUrl": pic_url,
            },
        }
        return self._post(url, data)

    def send_action_card(
        self,
        title: str,
        text: str,
        single_url: str,
        single_title: str = "详情",
        btn_orientation: str = "0",
        hide_avatar: str = "0",
    ) -> bool:
        url = self.webhook + (self._generate_sign() if self.secret else "")
        data = {
            "msgtype": "actionCard",
            "actionCard": {
                "title": title,
                "text": text,
                "singleTitle": single_title,
                "singleURL": single_url,
                "btnOrientation": btn_orientation,
                "hideAvatar": hide_avatar,
            },
        }
        return self._post(url, data)


class DingTalkBot:
    def __init__(self, webhook: str = None, secret: str = None):
        self.client = DingTalkClient(webhook, secret)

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
        
        logger.info(f"发送钉钉天气播报消息: {today}")
        return self.client.send_markdown(
            title=f"🌤️ {today} 天气播报",
            content=full_content,
        )

    def send_text_message(self, content: str) -> bool:
        return self.client.send_text(content)

    def send_custom_message(self, title: str, content: str, msg_type: str = "markdown") -> bool:
        if msg_type == "markdown":
            return self.client.send_markdown(title, content)
        elif msg_type == "text":
            return self.client.send_text(content)
        else:
            raise ValueError(f"不支持的消息类型: {msg_type}")


dingtalk_bot = DingTalkBot()
