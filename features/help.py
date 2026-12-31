# -*- coding: utf-8 -*-
"""帮助菜单（``!help`` / ``！help``）。

帮助内容由各功能在 setup 时登记到 :class:`core.help.HelpCenter`，本模块只负责渲染，
所以以后加功能不用再回来改这里的文案。

命令前缀保持原来的 ``!`` 和 ``！``：``/help`` 在这个服务器上属于别的机器人。
"""
from khl import Message

from core.ui import Theme, guarded, reply, titled_card

# 卡片底部按钮：点一下等于发对应命令（具体路由见 core/buttons.py）
BUTTONS = (
    ("🎮 猜数字", "/猜数字"),
    ("👥 分组统计", "/分组"),
    ("🎭 骗子酒馆", "/骗子酒馆"),
    ("🔐 哈希计算", "/hashhelp"),
    ("🔊 语音播报", "/log"),
)


async def _say(msg, content, **kwargs):
    """本模块统一的回复出口：自动带上按钮。"""
    return await reply(
        msg, content, buttons=BUTTONS, **kwargs
    )


def setup(ctx) -> None:
    bot = ctx.bot

    ctx.help.add("基础", [
        "• `!help`（或 `！help`） - 显示本帮助菜单",
    ])

    @bot.command(name="help", prefixes=["!", "！"], desc="显示帮助菜单")
    @guarded("处理 !help 命令时出错", "生成帮助菜单时出现错误")
    async def cmd_help(msg: Message, *args):
        await _say(msg, titled_card(
            "🌈 帮助菜单",
            ctx.help.render(is_admin=ctx.is_admin(msg.author_id)),
            Theme.INFO,
            "💡 命令前缀为 `/`；带「管理员」标记的命令仅 ADMIN_USER_IDS 可用",
        ))
