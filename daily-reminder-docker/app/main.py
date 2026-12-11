# -*- coding: utf-8 -*-
"""
多平台天气机器人 - 主入口
支持钉钉、企业微信、飞书三平台推送天气 + 节假日倒计时 + 毒鸡汤
"""
import sys
import time
import signal
import logging
from datetime import datetime, date
from typing import Optional

from config_manager import config
from logger import LoggerManager, logger
from weather import WeatherManager
from holiday import holiday_manager
from soup import soup_manager
from time_control import TimeController
from dingtalk import DingTalkBot
from wechatwork import WeChatWorkBot
from feishu import FeishuBot
from guardian import ProcessGuardian, auto_recovery
from pidlock import SendPidLock, PidLockBusy

CHECK_INTERVAL = 60  # 秒，主循环检查间隔


class WeatherBot:
    def __init__(self):
        self.weather_manager = WeatherManager()
        self.time_controller = TimeController()
        self._init_bots()
        self._running = False
        self._scheduler_thread = None

        logger.info("天气机器人初始化完成")

    # ------------------------------------------------------------------ #
    #  Bot 初始化
    # ------------------------------------------------------------------ #

    def _init_bots(self):
        self.bots = {}
        platforms = config.enabled_platforms

        if "dingtalk" in platforms and config.dingtalk_webhook:
            # 每次新建实例：Web 端改完配置 reload 后立即生效，不依赖模块级单例
            self.bots["dingtalk"] = DingTalkBot()
            logger.info("钉钉机器人已启用")

        if "wechatwork" in platforms and config.wechatwork_webhook:
            self.bots["wechatwork"] = WeChatWorkBot()
            logger.info("企业微信机器人已启用")

        if "feishu" in platforms and config.feishu_webhook:
            self.bots["feishu"] = FeishuBot()
            logger.info("飞书机器人已启用")

    # ------------------------------------------------------------------ #
    #  核心发送逻辑（单一入口，main.py 不再自行判断时间）
    # ------------------------------------------------------------------ #

    def _do_send(self) -> bool:
        """
        执行一次完整发送：
          1. 获取天气 / 节假日 / 毒鸡汤
          2. 遍历所有已启用的平台推送
        返回 True 表示至少成功发送一个平台
        """
        cities = config.cities
        if not cities:
            logger.error("未配置城市信息")
            return False

        try:
            logger.info("开始获取天气信息...")
            weather_md = self.weather_manager.get_weather_markdown(cities)
            countdown_md = holiday_manager.get_holiday_info_markdown()
            soup_md = soup_manager.get_soup_markdown()

            success_cnt = 0
            fail_cnt = 0

            for platform, bot in self.bots.items():
                try:
                    logger.info(f"发送 {platform} 消息...")
                    ok = bot.send_weather_message(weather_md, countdown_md, soup_md)
                    if ok:
                        success_cnt += 1
                        logger.info(f"{platform} 消息发送成功")
                    else:
                        fail_cnt += 1
                        logger.error(f"{platform} 消息发送失败")
                except Exception as e:
                    fail_cnt += 1
                    logger.error(f"{platform} 发送异常: {e}")

            if success_cnt > 0:
                logger.info(f"消息发送完成: 成功 {success_cnt} 个, 失败 {fail_cnt} 个")
                return True
            else:
                logger.error("所有平台消息发送失败")
                return False

        except Exception as e:
            logger.error(f"发送消息时发生错误: {e}", exc_info=True)
            auto_recovery.record_error()
            return False

    # ------------------------------------------------------------------ #
    #  定时调度
    # ------------------------------------------------------------------ #

    def start_scheduler(self):
        import threading
        self._running = True
        self._scheduler_thread = threading.Thread(
            target=self._scheduler_loop, daemon=True
        )
        self._scheduler_thread.start()
        logger.info(f"定时调度器已启动，检查间隔: {CHECK_INTERVAL} 秒")

    def stop_scheduler(self):
        self._running = False
        if self._scheduler_thread:
            self._scheduler_thread.join(timeout=10)
        logger.info("定时调度器已停止")

    def _scheduler_loop(self):
        while self._running:
            try:
                # 由 TimeController 统一判断是否需要发送
                if self.time_controller.is_send_time():
                    self._do_send()
            except Exception as e:
                logger.error(f"调度器循环异常: {e}", exc_info=True)
            time.sleep(CHECK_INTERVAL)

    # ------------------------------------------------------------------ #
    #  对外命令
    # ------------------------------------------------------------------ #

    def test_send(self) -> bool:
        logger.info("执行测试发送...")
        return self._do_send()

    def get_status(self) -> dict:
        return {
            "send_time": config.send_time,
            "cities": [c.get("name", "") for c in config.cities],
            "enabled_platforms": config.enabled_platforms,
            "active_bots": list(self.bots.keys()),
            "is_workday": holiday_manager.is_send_day(),
            "next_send_time": self.time_controller.get_next_send_time().isoformat(),
        }


# ====================================================================== #
#  入口
# ====================================================================== #

def main():
    LoggerManager()

    logger.info("=" * 60)
    logger.info("多平台天气机器人启动")
    logger.info("=" * 60)

    # ---- 基础配置检查 ----
    if not config.amap_api_key:
        logger.error("请在 config.json 中设置高德 API 密钥 (amap_api_key)")
        print("错误: 请先在 config.json 中配置高德 API 密钥")
        sys.exit(1)

    if not config.enabled_platforms:
        logger.error("请在 config.json 中设置启用的平台 (enabled_platforms)")
        print("错误: 请先在 config.json 中配置 enabled_platforms")
        sys.exit(1)

    has_valid_platform = any(
        (p == "dingtalk" and config.dingtalk_webhook)
        or (p == "wechatwork" and config.wechatwork_webhook)
        or (p == "feishu" and config.feishu_webhook)
        for p in config.enabled_platforms
    )
    if not has_valid_platform:
        logger.error("未配置任何有效的机器人 Webhook 地址")
        print("错误: 请在 config.json 中配置至少一个平台的 Webhook 地址")
        sys.exit(1)

    bot = WeatherBot()

    # ---- 命令行参数 ----
    if len(sys.argv) > 1:
        cmd = sys.argv[1]
        if cmd == "test":
            success = bot.test_send()
            sys.exit(0 if success else 1)
        elif cmd == "send":
            # 一次性发送模式（运维手动触发 / 宿主机 cron 兜底）
            # PID 锁与 Web 调度线程共用，避免并发重复推送
            try:
                with SendPidLock():
                    success = bot._do_send()
                    sys.exit(0 if success else 1)
            except PidLockBusy as e:
                logger.warning(f"{e}，退出")
                sys.exit(0)
        elif cmd == "status":
            status = bot.get_status()
            print("\n=== 机器人状态 ===")
            for k, v in status.items():
                print(f"{k}: {v}")
            sys.exit(0)
        elif cmd == "daemon":
            logger.info("以守护进程模式启动")
            ProcessGuardian().start()
            sys.exit(0)
        else:
            print(f"未知命令: {cmd}")
            print("可用命令: test, send, status, daemon")
            sys.exit(1)

    # ---- 默认：一次性发送模式（配合 cron 使用） ----
    logger.info("默认一次性发送模式（使用 send 命令更明确）")
    success = bot._do_send()
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
