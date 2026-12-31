# -*- coding: utf-8 -*-
"""社交应答：新成员欢迎 + @ 机器人彩蛋。

来源：原 ``main.py`` 的 ``welcome_new_member`` 与 ``reply_when_mentioned``。

原来的问题：
* 欢迎频道 id 和机器人 id 都硬编码在 main.py 里（``7125355179539829``、``1026571641``）；
* ``on_mention`` 挂在全局消息监听上，每条消息都要做一次字符串包含判断。

现在欢迎频道从配置读（``WELCOME_CHANNEL_ID``，留空则整个欢迎功能不生效），
@ 彩蛋用 khl 拿到的机器人 id 拼 ``(met)`` 标签，不再写死。
"""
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
    welcome_channel_id = ctx.settings.welcome_channel_id

    if welcome_channel_id:
        @bot.on_event(EventTypes.JOINED_GUILD)
        async def welcome_new_member(bot, event):
            """有新成员加入服务器，在欢迎频道 @ 他。"""
            try:
                user_id = (event.body or {}).get("user_id")
                if not user_id:
                    return
                channel = await bot.client.fetch_public_channel(welcome_channel_id)
                await channel.send(f"欢迎新成员 (met){user_id}(met) 加入服务器！")
            except Exception as exc:
                logger.warning(f"[greeting] 发送欢迎消息失败: {exc}")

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
