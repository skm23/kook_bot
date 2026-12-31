# -*- coding: utf-8 -*-
"""功能清单与装配。

每个功能是一个独立模块，自带**状态 + 命令 + 事件**，对外只暴露 ``setup(ctx)``
（需要收尾的再提供 ``shutdown(ctx)``）。模块之间不互相 import，
共享数据一律走 ``core.context.Context``。

新增一个功能只要：
1. 写 ``features/xxx.py``，实现 ``setup(ctx)``；
2. 把 ``"xxx"`` 加进下面的 :data:`FEATURES`。
"""
import importlib
from typing import List

from loguru import logger

# 装配顺序 = 帮助菜单里的分组顺序
FEATURES = (
    "guess",     # 猜数字
    "group",     # 分组统计
    "tavern",    # 骗子酒馆
    "hashtool",  # 哈希计算
    "net",       # ping / time
    "greeting",  # 欢迎新成员 + @ 彩蛋
    "admin",     # /stop /restart
    "help",      # !help
    "voice",     # 语音频道播报（原 main1.py）
)


def _load(name: str):
    return importlib.import_module(f"{__name__}.{name}")


def install_all(ctx) -> List[str]:
    """逐个装配功能，单个功能出错只跳过它自己。

    这是"隔离"最实际的一条：某个功能（比如缺 edge-tts 的语音模块）装配失败，
    其它功能照常上线，而不是整个机器人起不来。
    """
    installed: List[str] = []
    for name in FEATURES:
        try:
            module = _load(name)
        except Exception as exc:
            logger.exception(f"[features] 导入 {name} 失败，已跳过: {exc}")
            continue

        setup = getattr(module, "setup", None)
        if setup is None:
            logger.warning(f"[features] {name} 没有 setup()，已跳过")
            continue

        try:
            setup(ctx)
        except Exception as exc:
            logger.exception(f"[features] 装配 {name} 失败，已跳过: {exc}")
            continue

        installed.append(name)
        logger.debug(f"[features] 已装配 {name}")
    return installed


async def shutdown_all(ctx) -> None:
    """逆序收尾（释放语音推流进程、退出语音频道等）。"""
    for name in reversed(FEATURES):
        try:
            hook = getattr(_load(name), "shutdown", None)
        except Exception:
            continue
        if hook is None:
            continue
        try:
            await hook(ctx)
        except Exception as exc:
            logger.warning(f"[features] 收尾 {name} 失败: {exc}")
