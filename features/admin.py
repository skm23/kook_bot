# -*- coding: utf-8 -*-
"""管理员操作：``/stop``、``/restart``。

来源：原 ``main.py`` 的两个命令。

隔离/正确性上的改动：
* **重启不再留双实例。** 原来是 ``os.system("python main.py")`` 且本进程不退出：
  ``os.system`` 会阻塞在子进程（一个长期运行的机器人）上，结果新旧两个 bot 同时在线——
  同一条消息回两遍、内存直接翻倍。现在用 ``subprocess.Popen`` 拉起脱离的进程后
  ``os._exit``，保证任何时刻只有一个实例。
* 管理员名单只从配置来（``ADMIN_USER_IDS``），不再散落在代码里。
"""
import os
import subprocess
import sys

from khl import Message
from loguru import logger

from core.config import BASE_DIR
from core.ui import Theme, reply, section_card

# 卡片底部按钮：点一下等于发对应命令（具体路由见 core/buttons.py）
BUTTONS = (
    ("🛑 关闭机器人", "/stop"),
    ("🔄 重启机器人", "/restart"),
)


async def _say(msg, content, **kwargs):
    """本模块统一的回复出口：自动带上按钮。"""
    return await reply(
        msg, content, buttons=BUTTONS, **kwargs
    )


def _check_admin(ctx, msg: Message) -> bool:
    return ctx.is_admin(msg.author_id)


def _spawn_self() -> None:
    """用新进程重启机器人（脱离当前进程组，父进程马上去世）。"""
    script = os.path.abspath(sys.argv[0])
    argv = [sys.executable, script]
    kwargs = {"cwd": str(BASE_DIR), "close_fds": True}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    logger.info(f"🔄 拉起新进程: {' '.join(argv)}（工作目录 {BASE_DIR}）")
    subprocess.Popen(argv, **kwargs)


def setup(ctx) -> None:
    bot = ctx.bot

    @bot.command(name="stop", prefixes=["/"], desc="关闭机器人")
    async def cmd_stop(msg: Message, *args):
        if not _check_admin(ctx, msg):
            await _say(msg, section_card("⚠ 权限不足，请联系管理员", Theme.WARNING))
            return

        logger.info(f"🛑 收到来自 {msg.author.username} 的关闭请求")
        try:
            await _say(msg, section_card("✅ 正在关闭机器人...", Theme.SUCCESS))
        except Exception:
            pass
        try:
            await bot.client.offline()
        except Exception as exc:
            logger.warning(f"[admin] 下线失败: {exc}")
        os._exit(1)

    @bot.command(name="restart", prefixes=["/"], desc="重启机器人")
    async def cmd_restart(msg: Message, *args):
        if not _check_admin(ctx, msg):
            await _say(msg, section_card("⚠ 权限不足，请联系管理员", Theme.WARNING))
            return

        logger.info(f"🔄 收到来自 {msg.author.username} 的重启请求")
        try:
            await _say(msg, section_card("✅ 正在重启机器人...", Theme.SUCCESS))
        except Exception:
            pass
        try:
            await bot.client.offline()
        except Exception as exc:
            logger.warning(f"[admin] 下线失败: {exc}")

        _spawn_self()
        os._exit(0)   # 关键：本进程必须退出，否则会出现两个 bot 同时在线

    ctx.help.add("管理员", [
        "• `/stop` - 关闭机器人",
        "• `/restart` - 重启机器人",
    ], admin_only=True)
