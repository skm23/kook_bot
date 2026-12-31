# -*- coding: utf-8 -*-
"""离线自检：不连 KOOK 网关，只验证"配置读得到、功能装得上、命令注册对了"。

用途：改完代码先跑这个，能立刻发现拼写错误、循环导入、命令重名、依赖缺失，
不用等机器人连上网关才发现。

用法：``python tools/selftest.py``
"""
import ctypes
import sys
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.config import load_settings       # noqa: E402
from features.voice.tts import dependency_status, ffmpeg_path   # noqa: E402
from loguru import logger                   # noqa: E402
from main import build_context              # noqa: E402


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
    """当前进程常驻内存（MB）。仅 Windows 有效，其它平台返回 0。"""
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


def main() -> int:
    logger.remove()      # 自检输出保持干净，只留 INFO 以上
    logger.add(sys.stdout, level="INFO", format="  {level: <7} {message}")

    print("== 配置 ==")
    settings = load_settings()
    print(f"  项目根目录 : {ROOT}")
    print(f"  .env       : {settings.env_file or '未找到'}")
    print(f"  setting.json: {settings.setting_file or '未找到'}")
    print(f"  BOT_TOKEN  : {'已配置（长度 %d）' % len(settings.token) if settings.token else '未配置'}")
    print(f"  ADMIN_IDS  : {settings.admin_ids or '无'}")
    print(f"  欢迎频道    : {settings.welcome_channel_id or '（不启用欢迎）'}")
    voice = settings.voice
    print(f"  语音配置    : enabled={voice.enabled} engine={voice.tts_engine} voice={voice.voice} "
          f"vol={voice.volume}% cache={voice.cache_max_bytes / 1024 / 1024:.1f}MB/{voice.cache_max_items}条")
    if voice.tts_engine == "local":
        print(f"  本地音色    : {voice.local_voice or '自动挑中文'} 语速={voice.local_rate:+d}")
    for note in settings.notes:
        print(f"  ! {note}")

    print("\n== 语音依赖 ==")
    ok, hint = dependency_status(voice.tts_engine)
    print(f"  ffmpeg    : {ffmpeg_path() or '未找到'}")
    print(f"  可用状态   : {'OK' if ok else hint}")

    if not settings.token:
        print("\n没有 BOT_TOKEN，跳过功能装配自检")
        return 1

    before = rss_mb()
    print("\n== 功能装配 ==")
    ctx = build_context(settings)
    after = rss_mb()

    commands = sorted(iter(ctx.bot.command))
    print(f"  命令数量   : {len(commands)}")
    print(f"  命令列表   : {', '.join(commands)}")
    print(f"  帮助分组   : {len(ctx.help)} 个")

    print("\n== 事件与内存 ==")
    print(f"  系统事件处理器: {sum(len(v) for v in ctx.bot._event_index.values())} 个")
    print(f"  装配后 RSS  : {after:.1f} MB（装配前 {before:.1f} MB）")

    missing = [c for c in ("log", "unlog", "vol", "猜", "分组", "hash", "ping") if c not in commands]
    if missing:
        print(f"\n✗ 缺少命令: {', '.join(missing)}")
        return 1
    print("\n✓ 自检通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
