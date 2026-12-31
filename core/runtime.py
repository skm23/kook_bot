# -*- coding: utf-8 -*-
"""进程级公共操作：重启自己、测内存、算运行时长。

以前这些只散落在两处：

* "拉起一个自己的新进程然后退出" 写在 ``features/admin.py`` 的 ``_spawn_self``；
* "当前进程占多少内存" 写在 ``tools/selftest.py`` 里一段 ctypes。

网页控制台要用同样的两件事，如果照抄一遍就是第三份拷贝，所以收进 core。
这里只做与具体功能无关的进程操作，不 import 任何 ``features``。

注意 ``spawn_self()`` 之后**必须**由调用方 ``os._exit()``：
两个进程同时在线 = 同一个 token 挂两条网关，事件会被随机分走。
"""
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

from loguru import logger

from .config import BASE_DIR

# 进程启动时刻（本模块被 import 的时间，误差几十毫秒，够用来算 uptime）
PROCESS_STARTED_AT = time.time()


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def rss_mb() -> float:
    """当前进程常驻内存（MB）。只在 Windows 上有效，其它平台返回 0。"""
    if os.name != "nt":
        return 0.0
    try:
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.K32GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_ProcessMemoryCounters), wintypes.DWORD,
        ]
        kernel32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
        handle = kernel32.GetCurrentProcess()
        if not kernel32.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return 0.0
        return counters.WorkingSetSize / 1024 / 1024
    except Exception:
        return 0.0


def uptime_text(seconds: float) -> str:
    """秒数 -> ``1 天 2 小时 3 分`` 这种给人看的形式。"""
    total = max(0, int(seconds))
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days} 天 {hours} 小时 {minutes} 分"
    if hours:
        return f"{hours} 小时 {minutes} 分 {secs} 秒"
    if minutes:
        return f"{minutes} 分 {secs} 秒"
    return f"{secs} 秒"


def spawn_self() -> None:
    """用新进程重启机器人（脱离当前进程组，父进程随后马上退出）。"""
    script = os.path.abspath(sys.argv[0])
    argv = [sys.executable, script]
    kwargs = {"cwd": str(BASE_DIR), "close_fds": True}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    logger.info(f"🔄 拉起新进程: {' '.join(argv)}（工作目录 {BASE_DIR}）")
    subprocess.Popen(argv, **kwargs)


async def go_offline(bot) -> None:
    """通知 KOOK 自己的状态为离线（失败只记日志，不阻断退出流程）。"""
    try:
        await bot.client.offline()
    except Exception as exc:
        logger.warning(f"[runtime] 下线通知失败: {exc}")
