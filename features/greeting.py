# -*- coding: utf-8 -*-
from khl import EventTypes, Message
from loguru import logger

from core.ui import Theme, reply, section_card

# 卡片底部按钮：点一下等于发对应命令（路由见 core/buttons.py）
BUTTONS = (
    ("📖 查看帮助", "!help"),
)


async def _say(msg, content, **kwargs):
    """本模块统一的回复出口：自动带上按钮，且**对全频道可见**（@ 彩蛋是给大家看的）。"""
    kwargs.setdefault("temp", False)
    return await reply(
        msg, content, buttons=BUTTONS, **kwargs
    )


def setup(ctx) -> None:
    bot = ctx.bot

    @bot.on_message()
    async def reply_when_mentioned(msg: Message):
        """只被 @ 一下时回一句话（彩蛋）。"""
        content = msg.content
        if not isinstance(content, str) or "(met)" not in content:
            return
        content = content.strip()
        try:
            bot_id = await ctx.me_id()
            if not bot_id or content != f"(met){bot_id}(met)":
                return
            await _say(msg, section_card("✅ 收到！", Theme.SUCCESS))
            logger.info(f"📝 用户 {msg.author.username} 召唤了 bot")
        except Exception as exc:
            logger.debug(f"[greeting] 处理 @ 失败: {exc}")
