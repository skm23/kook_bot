# -*- coding: utf-8 -*-
"""离线"假消息投递"测试：不连网关，验证 消息 → 命令解析 → 回复 的整条链路。

用法：``.venv\\Scripts\\python.exe tools\\dispatch_test.py``
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from khl import Bot, Message
from khl.channel import PublicTextChannel

import features
from core.audit import install_command_log
from core.config import load_settings
from core.context import Context
from core.help import HelpCenter

SENT = []


def _install_capture():
    """拦截频道发送，只记录不联网。"""
    original = PublicTextChannel.send

    async def fake_send(self, content, **kwargs):
        SENT.append(content)
        return {"msg_id": "fake", "msg_timestamp": 0}

    PublicTextChannel.send = fake_send
    return original


def make_bot(settings):
    from khl import Bot

    bot = Bot(token=settings.token)
    ctx = Context(bot=bot, settings=settings, help=HelpCenter())
    install_command_log(bot)
    installed = features.install_all(ctx)
    assert len(installed) == len(features.FEATURES), installed
    return bot


def make_message(bot, content: str) -> Message:
    pkg = {
        "msg_id": "fake-msg-1",
        "type": 1,
        "channel_type": "GROUP",
        "target_id": "9527000000000000",
        "author_id": "3384021980",
        "content": content,
        "msg_timestamp": 1700000000000,
        "nonce": "",
        "extra": {
            "type": 1,
            "guild_id": "9527111111111111",
            "channel_name": "测试频道",
            "author": {
                "id": "3384021980",
                "username": "tester",
                "nickname": "测试员",
                "identify_num": "0001",
                "online": True,
                "bot": False,
                "status": 0,
                "avatar": "",
                "vip_avatar": "",
                "bot_instance_id": "",
                "is_vip": False,
                "roles": [],
                "joined_at": 1700000000000,
                "active_time": 1700000000000,
                "mobile_verified": True,
                "os": "Web",
            },
            "mention": [],
            "mention_all": False,
            "mention_roles": [],
            "mention_here": False,
        },
    }
    return bot.client._make_msg(pkg)


async def main() -> int:
    settings = load_settings()
    bot = make_bot(settings)
    original_send = _install_capture()

    cases = [
        "!help",
        "/ping",
        "/status",
        "/time",
        "/猜 50",
        "/hash hello",
        "/log",
        "/vol",
        "/骗子酒馆",
    ]
    failed = []
    for content in cases:
        SENT.clear()
        msg = make_message(bot, content)
        await bot.command.handle(bot.loop, bot.client, msg, {Message: msg, Bot: bot})
        await asyncio.sleep(0.25)  # 让 ensure_future 派生的任务跑完
        replied = len(SENT)
        print(f"{content:<12} -> {'回复 ' + str(replied) + ' 条' if replied else '❌ 没有任何回复'}")
        if not replied:
            failed.append(content)

    PublicTextChannel.send = original_send
    print("\n失败项:", failed or "无 —— 整条链路通畅")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
