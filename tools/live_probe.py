# -*- coding: utf-8 -*-
"""联网自检：真的连上 KOOK 网关，发一条 /ping 并观察"消息→命令→回复"全链路。

它会做三件事（都是只读或无害的）：
1. 拉取机器人身份、所在服务器、文本频道列表；
2. 连上网关后，**自己发一条 /ping**，看能不能收到网关推回来的消息、命令能否执行；
3. 结束后直接退出进程（不停留）。

用法：``.venv\\Scripts\\python.exe tools\\live_probe.py``
"""
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from khl import Bot, Message
from loguru import logger

import features
from core.audit import install_command_log
from core.config import load_settings
from core.context import Context
from core.help import HelpCenter

RECEIVED = []
REPLIED = []

# 要测的命令：可在命令行追加，例如 ``python tools/live_probe.py "!help" "/status"``
COMMANDS = sys.argv[1:] or ["!help"]


async def pick_text_channel(bot):
    """找一个当前机器人有权访问的文本频道。"""
    data = await bot.client.gate.request("GET", "guild/list")
    guilds = data.get("items", []) if isinstance(data, dict) else []
    logger.info(f"所在服务器：{[(g['id'], g['name']) for g in guilds]}")
    for guild in guilds:
        channel_data = await bot.client.gate.request("GET", "channel/list", params={"guild_id": guild["id"]})
        channels = channel_data.get("items", []) if isinstance(channel_data, dict) else []
        texts = [(c["id"], c["name"]) for c in channels if c.get("type") == 1]
        logger.info(f"  {guild['name']} 文本频道：{texts}")
        if texts:
            # 优先用带"测试"字样的频道，避免往欢迎频道之类的公共频道发测试消息
            for item in texts:
                if "测试" in item[1]:
                    return guild["id"], item
            return guild["id"], texts[0]
    return None, None


async def main() -> int:
    settings = load_settings()
    bot = Bot(token=settings.token)
    ctx = Context(bot=bot, settings=settings, help=HelpCenter())
    install_command_log(bot)
    features.install_all(ctx)

    # 关键：正式运行时机器人自己的消息会被过滤，测不出"能不能收到"，
    # 这里临时放开，用于观察网关推送是否到达。
    bot.client.ignore_self_msg = False

    @bot.on_message()
    async def probe(msg: Message):
        RECEIVED.append(msg.content)
        logger.info(f"[probe] 收到消息 type={msg.type} 内容={msg.content!r}")

    me = await bot.client.fetch_me(force_update=True)
    logger.success(f"机器人身份：{me.id} / {getattr(me, 'username', '')}")

    guild_id, channel = await pick_text_channel(bot)
    if not channel:
        logger.error("没有可用的文本频道，无法测试（请先把机器人邀请进服务器并给频道权限）")
        return 2
    channel_id, channel_name = channel
    logger.info(f"测试目标频道：{channel_name}({channel_id})")

    starter = asyncio.create_task(bot.start())
    await asyncio.sleep(3)  # 等 websocket 建立

    logger.info(f"→ 发送测试命令: {COMMANDS}")
    try:
        target_channel = await bot.client.fetch_public_channel(channel_id)
        for text in COMMANDS:
            await bot.client.send(target_channel, text)
            await asyncio.sleep(2.0)
    except Exception as exc:
        logger.error(f"发送失败（多半是频道权限）: {type(exc).__name__}: {exc}")

    await asyncio.sleep(10)
    logger.info(f"结果：收到 {len(RECEIVED)} 条消息，其中能触发命令的见上面的日志")
    starter.cancel()
    return 0 if RECEIVED else 1


if __name__ == "__main__":
    code = asyncio.run(main())
    sys.stdout.flush()
    os._exit(code)  # 直接退出，留下未收尾的 websocket 不用处理
