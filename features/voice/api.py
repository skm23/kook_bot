# -*- coding: utf-8 -*-
"""语音链路用到的 KOOK REST 接口。

重要决定：**不新建 aiohttp.ClientSession，也不新建 WebSocket**。

原 ``main1.py`` 自己维护一套 ``Api`` + 一条 WS 网关连接。如果原样塞进 kook_bot，
就会出现"同一个 bot token 挂两条 WS"——KOOK 网关不做分片，同一事件可能只推到其中一条，
表现为时不时收不到进出频道的通知。这里全部复用 khl 已建立的 HTTP 会话
（同一个连接池、同一份 token、同一套限流），事件则走 khl 的事件总线。

所以本模块只做一件事：把"语音需要的几个接口"包成有类型的方法。
"""
from typing import Any, Dict, List, Optional

from loguru import logger


def as_items(data: Any) -> List[Dict]:
    """把 KOOK 的两种列表返回形态统一成 list。

    KOOK 的接口并不统一：``channel-user/get-joined-channel`` 返回
    ``{"items": [...]}``，而 ``channel/user-list`` **直接返回数组**。
    一律按 dict 处理就会踩 ``'list' object has no attribute 'get'``。
    """
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        items = data.get("items")
        if isinstance(items, list):
            return [item for item in items if isinstance(item, dict)]
    return []


def as_dict(data: Any) -> Dict:
    """只接受 dict 返回，其余一律当空。"""
    return data if isinstance(data, dict) else {}


class VoiceApi:
    """基于 khl ``gate.request`` 的轻量封装。"""

    def __init__(self, bot) -> None:
        self._gate = bot.client.gate

    # ------------------------------------------------------------ 基础
    async def _get(self, route: str, **params):
        return await self._gate.request("GET", route, params=params)

    async def _post(self, route: str, payload: Dict):
        return await self._gate.request("POST", route, json=payload)

    # ------------------------------------------------------------ 用户/频道
    async def me(self) -> Dict:
        """机器人自己的资料。"""
        return as_dict(await self._get("user/me"))

    async def user_voice_channel(self, guild_id: str, user_id: str) -> Optional[Dict]:
        """用户当前所在的语音频道（一次请求，替代原实现"遍历全服语音频道"）。"""
        data = await self._get(
            "channel-user/get-joined-channel",
            guild_id=guild_id,
            user_id=user_id,
        )
        items = as_items(data)
        return items[0] if items else None

    async def channel_members(self, channel_id: str) -> List[Dict]:
        """频道成员列表（语音频道就是"当前在麦上的人"，含机器人自己）。

        注意：``channel/user-list`` 返回的是**数组**，不是 ``{"items": [...]}``。
        """
        return as_items(await self._get("channel/user-list", channel_id=channel_id))

    # ------------------------------------------------------------ 语音
    async def join_voice(self, channel_id: str) -> Dict:
        """加入语音频道，返回 RTP 推流参数。"""
        return as_dict(await self._post("voice/join", {"channel_id": channel_id}))

    async def leave_voice(self, channel_id: str) -> None:
        await self._post("voice/leave", {"channel_id": channel_id})

    async def keep_alive(self, channel_id: str) -> None:
        await self._post("voice/keep-alive", {"channel_id": channel_id})

    # ------------------------------------------------------------ 消息
    async def send_card(self, target_id: str, card_json: str) -> str:
        """在频道里发一张卡片（type=10），返回 msg_id。"""
        data = as_dict(await self._post("message/create", {
            "type": 10,
            "target_id": target_id,
            "content": card_json,
        }))
        return data.get("msg_id", "") or ""

    async def update_card(self, msg_id: str, card_json: str) -> None:
        await self._post("message/update", {"msg_id": msg_id, "content": card_json})

    async def delete_message(self, msg_id: str) -> None:
        await self._post("message/delete", {"msg_id": msg_id})

    async def safe_leave(self, channel_id: str) -> None:
        """退出语音频道，失败只记日志（离开流程不该因为一次报错中断）。"""
        try:
            await self.leave_voice(channel_id)
        except Exception as exc:
            logger.warning(f"[voice] /voice/leave 失败: {exc}")
