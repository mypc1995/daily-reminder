# -*- coding: utf-8 -*-
"""
公共工具模块
包含各模块共用的重试请求逻辑
"""
import time as time_module
import json
import logging
import requests
from typing import Dict, Any, Optional, Callable

logger = logging.getLogger(__name__)


def retry_request(
    method: str,
    url: str,
    params: Dict[str, Any] = None,
    data: str = None,
    headers: Dict[str, str] = None,
    timeout: int = 10,
    retry_times: int = 3,
    retry_delay: int = 5,
    success_check: Callable[[Dict], bool] = None,
    error_msg_key: str = "errmsg",
    error_code_key: str = "errcode",
    success_code: Any = 0,
) -> Dict:
    """
    通用 HTTP 重试请求函数。

    :param method: 'GET' 或 'POST'
    :param url: 请求 URL
    :param params: GET 参数
    :param data: POST body（字符串）
    :param headers: 请求头
    :param timeout: 超时时间（秒）
    :param retry_times: 重试次数
    :param retry_delay: 重试间隔（秒）
    :param success_check: 自定义成功判断函数，返回 bool；为 None 时用 error_code_key/success_code 判断
    :param error_msg_key: 响应 JSON 中错误信息的 key
    :param error_code_key: 响应 JSON 中错误码的 key
    :param success_code: 视为成功响应的错误码值
    :return: 响应 JSON dict
    :raises: requests.exceptions.RequestException / ValueError
    """
    last_error = None
    method = method.upper()

    for attempt in range(retry_times):
        try:
            logger.info(f"HTTP {method} 请求 (尝试 {attempt + 1}/{retry_times}): {url}")

            if method == "GET":
                response = requests.get(url, params=params, headers=headers, timeout=timeout)
            else:
                response = requests.post(url, data=data, headers=headers, timeout=timeout)

            response.raise_for_status()
            result = response.json()

            if success_check is not None:
                if success_check(result):
                    return result
                else:
                    error_msg = result.get(error_msg_key, "未知错误")
                    last_error = ValueError(f"API返回错误: {error_msg}")
                    logger.warning(f"API错误 (尝试 {attempt + 1}/{retry_times}): {error_msg}")
            else:
                # 默认：errcode == success_code 视为成功
                if result.get(error_code_key) == success_code:
                    return result
                else:
                    error_msg = result.get(error_msg_key, "未知错误")
                    last_error = ValueError(f"API返回错误: {error_msg}")
                    logger.warning(f"API错误 (尝试 {attempt + 1}/{retry_times}): {error_msg}")

        except requests.exceptions.Timeout:
            last_error = TimeoutError("请求超时")
            logger.warning(f"请求超时 (尝试 {attempt + 1}/{retry_times})")
        except requests.exceptions.RequestException as e:
            last_error = e
            logger.warning(f"网络请求失败 (尝试 {attempt + 1}/{retry_times}): {e}")
        except json.JSONDecodeError as e:
            last_error = e
            logger.error(f"JSON解析失败: {e}")
            # JSON解析失败也需要重试，continue确保进入下一次循环

        if attempt < retry_times - 1:
            time_module.sleep(retry_delay)

    raise last_error or ValueError("未知错误")
