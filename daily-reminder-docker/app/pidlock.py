# -*- coding: utf-8 -*-
"""
发送进程 PID 锁

定时调度（Web 调度线程）、手动推送（Web 按钮）、运维命令（deploy.sh send）
可能同时触发一次发送。这里用文件锁保证同一时刻只有一个发送进程在跑。

锁文件默认写在 /app/.send.pid（容器内 uid 10001 对 /app 有写权限）。
"""
import os
import tempfile
import threading


def default_pid_file() -> str:
    """
    锁文件路径。

    默认放在应用目录下（与历史行为一致），但应用目录不可写时退回临时目录 ——
    同一容器内的所有进程会算出同一个路径，互斥语义不受影响。
    """
    app_dir = os.path.dirname(os.path.abspath(__file__))
    if os.access(app_dir, os.W_OK):
        return os.path.join(app_dir, ".send.pid")
    return os.path.join(tempfile.gettempdir(), "daily-reminder.send.pid")


class PidLockBusy(Exception):
    """已有另一个发送进程在运行"""


class SendPidLock:
    def __init__(self, pid_file: str = None):
        if pid_file is None:
            pid_file = default_pid_file()
        self.pid_file = pid_file
        self.acquired = False
        # 进程内二次保险：同一进程里多线程同时申请时直接失败
        self._thread_lock = threading.Lock()
        self._in_use = False

    @staticmethod
    def _pid_alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            # 进程存在，只是当前用户无权向它发信号
            return True
        except (ValueError, TypeError, OverflowError):
            return False
        return True

    def _read_stale_pid(self):
        try:
            with open(self.pid_file, "r") as f:
                return int(f.read().strip())
        except (ValueError, OSError):
            return None

    def acquire(self) -> "SendPidLock":
        if not self._thread_lock.acquire(blocking=False):
            raise PidLockBusy("本进程内已有发送任务在运行")
        self._in_use = True
        try:
            if os.path.exists(self.pid_file):
                old_pid = self._read_stale_pid()
                if old_pid and self._pid_alive(old_pid):
                    raise PidLockBusy(f"另一个发送进程 (PID {old_pid}) 正在运行")
            with open(self.pid_file, "w") as f:
                f.write(str(os.getpid()))
            self.acquired = True
            return self
        except Exception:
            self._thread_lock.release()
            self._in_use = False
            raise

    def release(self) -> None:
        if self.acquired:
            try:
                os.remove(self.pid_file)
            except OSError:
                pass
            self.acquired = False
        if self._in_use:
            self._in_use = False
            try:
                self._thread_lock.release()
            except RuntimeError:
                pass

    def __enter__(self) -> "SendPidLock":
        return self.acquire()

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.release()
        return False
