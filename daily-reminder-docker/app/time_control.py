# -*- coding: utf-8 -*-
"""
时间控制模块
单一职责：判断当前时刻是否到达发送时间
节假日判断委托给 holiday_manager
"""
import logging
from datetime import datetime, date, timedelta
from config_manager import config
from holiday import holiday_manager

logger = logging.getLogger(__name__)


class TimeController:
    """
    时间控制器（无独立线程，由调用方轮询或调度）
    """

    def __init__(self, send_time: str = None):
        self.send_time_str = send_time or config.send_time
        self._parse_send_time()
        # 防止同一天重复发送
        self.last_send_date: date | None = None

    def _parse_send_time(self) -> None:
        try:
            parts = self.send_time_str.split(":")
            self.send_hour: int = int(parts[0])
            self.send_minute: int = int(parts[1])
        except (ValueError, IndexError):
            logger.warning(f"发送时间配置错误: {self.send_time_str}，使用默认值09:00")
            self.send_hour = 9
            self.send_minute = 0

    # ------------------------------------------------------------------ #
    #  对外接口
    # ------------------------------------------------------------------ #

    def is_send_time(self, check_datetime: datetime = None) -> bool:
        """
        判断当前时刻是否应该触发发送（单次，不阻塞）
        返回 True 表示：
          1. 今天是工作日/调休工作日
          2. 当前时刻恰好是配置的 send_time
          3. 今天还没有发送过
        """
        if check_datetime is None:
            check_datetime = datetime.now()
        check_date = check_datetime.date()

        # ① 节假日 / 周末判断
        if not holiday_manager.is_send_day(check_date):
            logger.debug(f"{check_date} 是非发送日，跳过")
            self.last_send_date = check_date  # 标记已处理，避免反复判断
            return False

        # ② 是否到达当天发送时刻
        if (
            check_datetime.hour != self.send_hour
            or check_datetime.minute != self.send_minute
        ):
            return False

        # ③ 今天是否已发送
        if self.last_send_date == check_date:
            logger.debug(f"今日 {check_date} 已发送，跳过")
            return False

        self.last_send_date = check_date
        logger.info(f"到达发送时间: {check_datetime.strftime('%Y-%m-%d %H:%M:%S')}")
        return True

    def get_next_send_time(self) -> datetime:
        """计算下一次发送时间点（用于状态展示）"""
        now = datetime.now()
        target = now.replace(
            hour=self.send_hour, minute=self.send_minute, second=0, microsecond=0
        )
        if now >= target:
            target += timedelta(days=1)

        # 跳过非工作日
        from datetime import time as dt_time
        while not holiday_manager.is_send_day(target.date()):
            target += timedelta(days=1)
            target = target.replace(hour=self.send_hour, minute=self.send_minute, second=0, microsecond=0)
        return target
