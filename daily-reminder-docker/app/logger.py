# -*- coding: utf-8 -*-
import os
import sys
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime
from pathlib import Path
from typing import Optional
from config_manager import config

class ColoredFormatter(logging.Formatter):
    COLORS = {
        'DEBUG': '\033[36m',
        'INFO': '\033[32m',
        'WARNING': '\033[33m',
        'ERROR': '\033[31m',
        'CRITICAL': '\033[35m',
    }
    RESET = '\033[0m'

    def format(self, record):
        if hasattr(sys.stdout, 'isatty') and sys.stdout.isatty():
            color = self.COLORS.get(record.levelname, '')
            record.levelname = f"{color}{record.levelname}{self.RESET}"
        return super().format(record)


class LoggerManager:
    _instance: Optional['LoggerManager'] = None
    _initialized = False

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if not LoggerManager._initialized:
            self._setup_logging()
            LoggerManager._initialized = True

    def _setup_logging(self):
        log_level_str = config.log_level
        log_path = config.log_path
        
        log_level = getattr(logging, log_level_str.upper(), logging.INFO)
        
        log_dir = os.path.dirname(log_path)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
        
        root_logger = logging.getLogger()
        root_logger.setLevel(log_level)
        
        if root_logger.handlers:
            root_logger.handlers.clear()
        
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(log_level)
        console_formatter = ColoredFormatter(
            '%(asctime)s [%(levelname)s] %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        console_handler.setFormatter(console_formatter)
        root_logger.addHandler(console_handler)
        
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding='utf-8'
        )
        file_handler.setLevel(log_level)
        file_formatter = logging.Formatter(
            '%(asctime)s [%(levelname)s] [%(name)s] %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        file_handler.setFormatter(file_formatter)
        root_logger.addHandler(file_handler)
        
        logging.info(f"日志系统初始化完成，日志级别: {log_level_str}")
        logging.info(f"日志文件路径: {os.path.abspath(log_path)}")

    @staticmethod
    def get_logger(name: str) -> logging.Logger:
        return logging.getLogger(name)


def get_logger(name: str) -> logging.Logger:
    return LoggerManager().get_logger(name)


def log_event(event_type: str, description: str, level: str = "INFO"):
    logger = logging.getLogger("event")
    log_func = getattr(logger, level.lower(), logger.info)
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_func(f"[{event_type}] {description}")


def log_error(error_type: str, description: str, exc_info: bool = False):
    logger = logging.getLogger("error")
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if exc_info:
        logger.exception(f"[{error_type}] {description}")
    else:
        logger.error(f"[{error_type}] {description}")


def log_system_status(status: str, details: str = ""):
    logger = logging.getLogger("system")
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    msg = f"[系统状态] {status}"
    if details:
        msg += f" - {details}"
    logger.info(msg)


logger = logging.getLogger(__name__)
