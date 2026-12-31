# -*- coding: utf-8 -*-
import os

from khl import Message
from loguru import logger

from core.runtime import go_offline, spawn_self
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
        await go_offline(bot)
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
        await go_offline(bot)

        spawn_self()
        os._exit(0)   # 关键：本进程必须退出，否则会出现两个 bot 同时在线

    ctx.help.add("管理员", [
        "• `/stop` - 关闭机器人",
        "• `/restart` - 重启机器人",
    ], admin_only=True)
