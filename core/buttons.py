# -*- coding: utf-8 -*-
"""卡片按钮路由：把「点按钮」变成「发一条命令」。

设计要点：**按钮的 value 就是一条命令文本**（例如 ``/猜 50``）。
点击后 KOOK 推送 ``message_btn_click`` 事件，这里把 value 当成一条用户消息
重新投进 ``bot.command``，于是"按钮"和"打字"走完全相同的代码路径：

* 功能模块不需要为按钮写回调，只在卡片末尾挂一行按钮（见 ``core.ui.with_buttons``）；
* 权限、参数解析、错误兜底全部沿用命令本身的那一套，不会出现两套逻辑不一致。

例外：以 ``/vol`` 开头的按钮值由语音模块自己处理——它的面板要在原消息上原地刷新，
不能每点一次就往频道里回一张新卡片。
"""
from typing import Optional

from khl import Bot, Event, EventTypes, Message, PublicMessage
from loguru import logger

# 这些前缀的按钮值由对应功能自己处理，路由不再二次投递
# （音量面板的按钮是 ``/vol +5`` 这种带参数的形式，需要原地刷新面板而不是回卡片；
#  而普通卡片上的 ``/vol`` 按钮仍然交给命令系统）
_OWNED_PREFIXES = ("/vol",)


def _is_owned(value: str) -> bool:
    # 只有带参数的 ``/vol +5`` 才归语音模块；光秃秃的 ``/vol`` 仍当作普通命令
    return any(value.startswith(prefix + " ") for prefix in _OWNED_PREFIXES)

# KOOK 消息类型：9 = kmarkdown 文本
_MSG_TYPE_TEXT = 9


async def _event_to_message(bot, event: Event, content: str) -> Optional[Message]:
    """把按钮点击事件还原成一条"用户消息"，好让命令系统当普通消息处理。

    真实事件长这样（注意字段位置，和普通消息完全不同）：

    * 外层 ``channel_type='PERSON'``、``target_id=<机器人 id>``、``author_id='1'``
      —— 按钮点击是"系统消息"，外层这些字段都没用；
    * 真正可用的信息全在 ``event.body`` 里：``value`` / ``msg_id`` / ``user_id`` /
      ``target_id``(频道 id) / ``channel_type='GROUP'`` / ``guild_id`` / ``user_info``。

    所以 ``guild_id`` 和点击者资料都要先看 body，再看 extra——漏了 body 里的
    ``guild_id`` 会让合成出来的消息没有公会，``/log`` 就会误报
    「只能在服务器的文字频道里使用该命令」。
    """
    body = event.body or {}
    extra = dict(event.extra or {})
    channel_type = str(body.get("channel_type") or extra.get("channel_type") or "GROUP")
    if channel_type != "GROUP":
        logger.debug("[btn] 私聊频道的按钮暂不支持")
        return None

    target_id = str(body.get("target_id") or event.target_id or "")
    user_id = str(body.get("user_id") or event.author_id or "")
    guild_id = str(body.get("guild_id") or extra.get("guild_id") or "")
    if not target_id or not user_id:
        logger.debug(f"[btn] 事件缺少频道或用户信息，忽略: body={body}")
        return None

    author = body.get("user_info")
    if not isinstance(author, dict) or not author.get("id"):
        author = extra.get("author")
    if not isinstance(author, dict) or not author.get("id"):
        # 少数事件不带 author，退一步查一次用户资料
        try:
            user = await bot.client.fetch_user(user_id)
        except Exception as exc:
            logger.debug(f"[btn] 查询点击者资料失败: {exc}")
            return None
        author = {
            "id": user.id,
            "username": getattr(user, "username", "") or "",
            "nickname": getattr(user, "nickname", "") or "",
            "identify_num": getattr(user, "identify_num", "") or "",
            "online": True, "bot": False, "status": 0,
            "avatar": "", "vip_avatar": "", "bot_instance_id": "",
            "is_vip": False, "roles": [],
        }

    pkg = {
        "msg_id": str(body.get("msg_id") or ""),
        "type": _MSG_TYPE_TEXT,
        "channel_type": "GROUP",
        "target_id": target_id,
        "author_id": user_id,
        "content": content,
        "msg_timestamp": int(event.msg_timestamp or 0),
        "nonce": "",
        "extra": {
            "type": _MSG_TYPE_TEXT,
            "guild_id": guild_id,
            "channel_name": str(extra.get("channel_name") or ""),
            "author": author,
            "mention": [],
            "mention_all": False,
            "mention_roles": [],
            "mention_here": False,
        },
    }
    try:
        return PublicMessage(**pkg, _gate_=bot.client.gate)
    except Exception as exc:
        logger.warning(f"[btn] 还原按钮消息失败: {exc}")
        return None


def install_button_router(ctx) -> None:
    """注册全局按钮路由（所有功能共用一份）。"""
    bot = ctx.bot

    @bot.on_event(EventTypes.MESSAGE_BTN_CLICK)
    async def dispatch_button(bot, event):
        body = event.body or {}
        value = str(body.get("value") or "").strip()
        if not value.startswith(("/", "!", "！")):
            return
        if _is_owned(value):
            return  # 音量面板的按钮由语音模块处理

        msg = await _event_to_message(bot, event, value)
        if msg is None:
            return

        logger.info(f"[btn] {msg.author.username}({msg.author_id}) 点了按钮 → {value}")
        await bot.command.handle(bot.loop, bot.client, msg, {Message: msg, Bot: bot})
