# -*- coding: utf-8 -*-
import os
import sys
import time as time_module
import signal
import logging
import subprocess
import threading
from typing import Optional, Callable, List
from datetime import datetime
from config_manager import config
from logger import logger

class ProcessGuardian:
    def __init__(self, main_script: str = None):
        self.main_script = main_script or "main.py"
        self.process: Optional[subprocess.Popen] = None
        self._running = False
        self._monitor_thread: Optional[threading.Thread] = None
        self._restart_count = 0
        self._max_restart_per_hour = 5
        self._restart_timestamps: List[float] = []
        self._lock = threading.Lock()

    def _clean_old_timestamps(self):
        current_time = time_module.time()
        one_hour_ago = current_time - 3600
        self._restart_timestamps = [ts for ts in self._restart_timestamps if ts > one_hour_ago]

    def _can_restart(self) -> bool:
        with self._lock:
            self._clean_old_timestamps()
            return len(self._restart_timestamps) < self._max_restart_per_hour

    def _record_restart(self):
        with self._lock:
            self._restart_timestamps.append(time_module.time())
            self._restart_count += 1

    def start(self):
        if self._running:
            logger.warning("守护进程已在运行中")
            return
        
        logger.info("=" * 50)
        logger.info("钉钉机器人守护进程启动")
        logger.info("=" * 50)
        
        self._running = True
        self._start_monitor_thread()
        
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
        
        self._main_loop()

    def _start_monitor_thread(self):
        self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor_thread.start()
        logger.info("进程监控线程已启动")

    def _monitor_loop(self):
        while self._running:
            if self.process and self.process.poll() is not None:
                exit_code = self.process.returncode
                logger.warning(f"检测到主进程退出，退出码: {exit_code}")
                
                if self._can_restart():
                    logger.info("准备重启主进程...")
                    time_module.sleep(5)
                    self._start_process()
                else:
                    logger.error("重启次数过多，停止自动重启")
                    self._running = False
            
            time_module.sleep(5)

    def _main_loop(self):
        self._start_process()
        
        try:
            while self._running:
                if self.process and self.process.poll() is not None:
                    break
                time_module.sleep(1)
        except KeyboardInterrupt:
            logger.info("接收到键盘中断信号")
        finally:
            self.stop()

    def _start_process(self):
        if not self._can_restart():
            logger.error("达到最大重启次数，停止启动")
            return
        
        try:
            logger.info(f"启动主进程: {self.main_script}")
            
            if hasattr(sys, 'frozen'):
                self.process = subprocess.Popen(
                    [sys.executable, self.main_script],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
                )
            else:
                self.process = subprocess.Popen(
                    [sys.executable, self.main_script],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
                )
            
            self._record_restart()
            logger.info(f"主进程已启动，PID: {self.process.pid}, 重启次数: {self._restart_count}")
            
        except Exception as e:
            logger.error(f"启动主进程失败: {e}")
            if self._can_restart():
                time_module.sleep(5)
                self._start_process()

    def stop(self):
        logger.info("正在停止守护进程...")
        self._running = False
        
        if self.process:
            try:
                self.process.terminate()
                try:
                    self.process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    logger.warning("主进程未响应，强制终止")
                    self.process.kill()
                    self.process.wait()
            except Exception as e:
                logger.error(f"停止主进程失败: {e}")
        
        logger.info("守护进程已停止")
        sys.exit(0)

    def _signal_handler(self, signum, frame):
        logger.info(f"接收到信号: {signum}")
        self.stop()

    def restart(self):
        logger.info("收到重启命令")
        if self.process:
            try:
                self.process.terminate()
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self._start_process()


class AutoRecovery:
    def __init__(self):
        self._error_count = 0
        self._last_error_time: Optional[float] = None
        self._recovery_actions: List[Callable] = []
        self._lock = threading.Lock()

    def register_recovery(self, action: Callable):
        self._recovery_actions.append(action)
        logger.info(f"注册恢复动作: {action.__name__}")

    def record_error(self):
        with self._lock:
            current_time = time_module.time()
            if self._last_error_time and current_time - self._last_error_time < 60:
                self._error_count += 1
            else:
                self._error_count = 1
            self._last_error_time = current_time
            
            logger.warning(f"记录错误，当前错误计数: {self._error_count}")
            
            if self._error_count >= 5:
                self._trigger_recovery()

    def _trigger_recovery(self):
        logger.warning("触发自动恢复机制")
        for action in self._recovery_actions:
            try:
                logger.info(f"执行恢复动作: {action.__name__}")
                action()
            except Exception as e:
                logger.error(f"恢复动作执行失败: {e}")
        
        self._error_count = 0

    def reset(self):
        with self._lock:
            self._error_count = 0


auto_recovery = AutoRecovery()
