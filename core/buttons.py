# -*- coding: utf-8 -*-
from typing import Optional

from khl import Bot, Event, EventTypes, Message, PublicMessage
from loguru import logger

_OWNED_PREFIXES = ("/vol",)


def _is_owned(value: str) -> bool:
    # 只有带参数的 ``/vol +5`` 才归语音模块；光秃秃的 ``/vol`` 仍当作普通命令
    return any(value.startswith(prefix + " ") for prefix in _OWNED_PREFIXES)

# KOOK 消息类型：9 = kmarkdown 文本
_MSG_TYPE_TEXT = 9


async def _event_to_message(bot, event: Event, content: str) -> Optional[Message]:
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
