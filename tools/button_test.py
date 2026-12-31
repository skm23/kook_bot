# -*- coding: utf-8 -*-
"""离线按钮测试：模拟 KOOK 的 message_btn_click 事件，验证"点按钮 = 发命令"。

用法：``.venv\\Scripts\\python.exe tools\\button_test.py``
"""
import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from khl import Bot, Event, EventTypes
from khl.channel import PublicTextChannel

import features
from core.audit import install_command_log
from core.buttons import install_button_router
from core.config import load_settings
from core.context import Context
from core.help import HelpCenter

GUILD = "5075237814762666"        # 5090的总部
CHANNEL = "2046930825629425"      # 测试专用
BOT_ID = "1026571641"
USER = "3384021980"

SENT = []
AUTHOR = {"id": USER, "username": "ROPZ", "nickname": "ZPOR", "identify_num": "9099",
          "online": True, "status": 1, "avatar": "", "vip_avatar": "", "bot": False,
          "is_vip": False, "roles": [],
          "joined_at": 1734787641000, "active_time": 1700000000000,
          "mobile_verified": True, "os": "Websocket"}


def make_click(value: str) -> Event:
    """构造一条 message_btn_click 事件（字段位置照抄真实网关推送）。

    真实事件外层是 ``channel_type='PERSON' / target_id=<机器人 id> / author_id='1'``，
    频道、公会、点击者这些有用信息全在 ``body`` 里。
    """
    body = {
        "value": value, "msg_id": "card-msg-1", "user_id": USER,
        "channel_type": "GROUP", "target_id": CHANNEL,
        "guild_id": GUILD, "user_info": AUTHOR,
    }
    return Event(
        msg_id="click-event-1", type=255, channel_type="PERSON", target_id=BOT_ID,
        author_id="1", content="[系统消息]",
        msg_timestamp=1700000000000, nonce="",
        extra={"type": "message_btn_click", "body": body},
    )


def capture() -> None:
    async def fake_send(self, content, **kwargs):
        # khl 送给频道的是卡片 dict 或卡片列表，这里统一序列化成 JSON 方便检查
        # temp_target_id 有值 = 这条只有该用户自己能看到
        SENT.append({
            "payload": json.dumps(content, ensure_ascii=False, default=str),
            "temp": kwargs.get("temp_target_id") or "",
        })
        return {"msg_id": "fake"}

    PublicTextChannel.send = fake_send


def payload_of(sent) -> str:
    return sent["payload"] if isinstance(sent, dict) else sent


def buttons_of(payload) -> list:
    """从卡片 JSON 里取出按钮的 (文字, 值)，用来确认按钮确实挂上了。"""
    text = payload_of(payload)
    labels = []
    for element in re.findall(r"\{[^{}]*?\"type\":\s*\"button\"[^{}]*?\}", text):
        value = re.search(r"\"value\":\s*\"([^\"]*)\"", element)
        label = re.search(r"\"content\":\s*\"([^\"]*)\"", element)
        labels.append((label.group(1) if label else None, value.group(1) if value else None))
    return labels


def rows_of(payload) -> list:
    """每一行按钮里有几个按钮——KOOK 一行最多 4 个，超了整张卡片会被拒。"""
    text = payload_of(payload)
    return [len(re.findall(r"\"type\":\s*\"button\"", row))
            for row in text.split("\"action-group\"")[1:]]


async def main() -> int:
    settings = load_settings()
    bot = Bot(token=settings.token)
    ctx = Context(bot=bot, settings=settings, help=HelpCenter())
    install_command_log(bot)
    install_button_router(ctx)
    features.install_all(ctx)
    capture()

    handlers = bot._event_index.get(EventTypes.MESSAGE_BTN_CLICK) or []
    if not handlers:
        print("❌ 没有注册按钮事件处理器")
        return 1

    # 先确认"按钮事件 → 合成消息"这条链路没丢字段（/log 依赖 guild_id）
    from core.buttons import _event_to_message
    probe = await _event_to_message(bot, make_click("/ping"), "/ping")
    shape_ok = bool(
        probe is not None
        and getattr(getattr(probe.ctx, "guild", None), "id", "") == GUILD
        and probe.author_id == USER
        and probe.ctx.channel.id == CHANNEL
    )
    print(f"事件还原 -> {'✅' if shape_ok else '❌'} "
          f"guild={(getattr(getattr(probe.ctx, 'guild', None), 'id', '') if probe else '')} "
          f"author={getattr(probe, 'author_id', '')} channel={getattr(getattr(probe, 'ctx', None), 'channel', None) and probe.ctx.channel.id}")
    if not shape_ok:
        print("   ❌ guild_id 等字段没还原出来，/log 会误报“只能在服务器的文字频道里使用该命令”")

    # (按钮值, 期望可见性)：True=全频道可见，False=仅点击者可见，None=不应有任何回复
    cases = [
        ("/猜 50", True),          # 猜数字是公开玩法
        ("/分组", True),           # 名单/分组要大家一起看
        ("/骗子酒馆", True),
        ("/ping", False),          # 工具类仅自己可见
        ("/time", False),
        ("!help", False),
        ("/hash hello", False),
        ("/vol", False),
        ("/vol +5", None),         # 音量面板按钮由语音模块处理，路由不该回
        ("不是命令", None),
    ]
    failed = [] if shape_ok else ["事件还原"]
    for value, expect_public in cases:
        SENT.clear()
        for handler in handlers:
            await handler(bot, make_click(value))
        await asyncio.sleep(0.4)

        replied = bool(SENT)
        if expect_public is None:
            ok = not replied
            detail = "无回复（符合预期）"
        else:
            rows = [n for sent in SENT for n in rows_of(sent)]
            labels = [label for sent in SENT for label in buttons_of(sent)]
            bad_rows = [n for n in rows if n > 4]      # KOOK 一行最多 4 个按钮
            vis = ["公开" if not sent["temp"] else "私密" for sent in SENT]
            got_public = all(not sent["temp"] for sent in SENT)
            ok = replied and bool(labels) and not bad_rows and got_public == expect_public
            detail = (f"回复 {len(SENT)} 条（{vis}），按钮 {len(labels)} 个，分布 {rows}"
                      f"{'' if got_public == expect_public else ' ❌ 可见性不符'}")
            if bad_rows:
                detail += f" ❌ 有行超 4 个 {bad_rows}"
        print(f"{value:<14} -> {'✅' if ok else '❌'} {detail}")
        if not ok:
            failed.append(value)

    print("\n失败项:", failed or "无 —— 按钮链路通畅")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
