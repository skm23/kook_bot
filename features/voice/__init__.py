# -*- coding: utf-8 -*-
"""语音频道播报（原 ``main1.py`` 的完整功能，融入 kook_bot）。

功能与原来一致：
* ``/log``：机器人加入发命令者当前所在的语音频道；
* 有人进频道 → 语音念昵称；有人离开 → 也念；
* 频道里没人了 → 自动退出；
* 语音频道聊天栏里有音量面板，按钮或 ``/vol 60`` 都能调；
* ``/unlog`` 主动退出。

**最大的结构改动：不再自建 WebSocket。**
原 ``main1.py`` 自己连了一条 KOOK WS 收事件。直接搬进 kook_bot 会出现"同一个 bot token
挂两条 WS"——KOOK 网关不做分片，同一事件可能只推到其中一条，表现为时不时收不到进出频道
通知。所以这里改成复用 khl 的事件总线：

===========  =========================================
原 WS 事件     现在的来源
===========  =========================================
文字命令        ``@bot.command``
joined_channel ``@bot.on_event(EventTypes.JOINED_CHANNEL)``
exited_channel ``@bot.on_event(EventTypes.EXITED_CHANNEL)``
message_btn_click ``@bot.on_event(EventTypes.MESSAGE_BTN_CLICK)``
===========  =========================================
"""
from typing import Optional

from khl import EventTypes, Message, PublicMessage
from loguru import logger

from core.config import VoiceSettings
from core.ui import Theme, guarded, reply, section_card

from .api import VoiceApi
from .audio import PcmCache
from .session import VoiceSession
from .tts import TtsEngine, dependency_status

# 卡片底部按钮：点一下等于发对应命令（具体路由见 core/buttons.py）
BUTTONS = (
    ("🔊 加入语音", "/log"),
    ("🔇 退出语音", "/unlog"),
    ("🎚️ 音量", "/vol"),
)


async def _say(msg, content, **kwargs):
    """本模块统一的回复出口：自动带上按钮。

    默认 **仅发指令的人可见**（临时消息）；"已加入/已退出语音频道"这类需要
    全频道知道的通知在调用处显式传 ``temp=False``。
    """
    return await reply(
        msg, content, buttons=BUTTONS, **kwargs
    )

_SESSION: Optional[VoiceSession] = None


def _volume_arg(content: str) -> str:
    """从 ``/vol +5`` 里取出 ``+5``。"""
    parts = (content or "").split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


def setup(ctx) -> None:
    global _SESSION

    cfg: VoiceSettings = ctx.settings.voice
    if not cfg.enabled:
        logger.info("[voice] 语音播报已关闭（VOICE_ENABLED=0）")
        return

    bot = ctx.bot
    api = VoiceApi(bot)
    tts = TtsEngine(PcmCache(cfg.cache_max_bytes, cfg.cache_max_items), cfg.voice, cfg.rate)
    session = VoiceSession(api, tts, cfg)
    _SESSION = session
    # 登记给外部组件（网页控制台）用：它按名字取会话，不需要 import 本模块
    ctx.services["voice"] = session

    ready, hint = dependency_status()
    if ready:
        logger.info(f"[voice] 语音播报就绪（音色 {cfg.voice}，音量 {cfg.volume}%）")
    else:
        logger.warning(f"[voice] {hint} —— 命令仍可注册，执行 /log 时会提示缺失项")

    async def _apply_volume(arg: str) -> Optional[int]:
        """``60`` / ``+5`` / ``-5`` → 设置后的音量；非法返回 None。"""
        text = arg.strip().replace("％", "").replace("%", "")
        try:
            value = int(text)
        except ValueError:
            return None
        target = session.volume + value if text[:1] in "+-" else value
        return await session.set_volume(target)

    # ---------------------------------------------------------- 命令
    @bot.command(name="log", prefixes=["/"], aliases=["加入"], desc="机器人进入你的语音频道并播报进出")
    @guarded("处理 /log 命令时出错", "加入语音频道时出现错误")
    async def cmd_log(msg: Message, *args):
        if not isinstance(msg, PublicMessage):
            await _say(msg, section_card("❌ **只能在服务器的文字频道里使用该命令。**", Theme.DANGER))
            return

        guild = getattr(msg.ctx, "guild", None)
        guild_id = getattr(guild, "id", "") or ""
        if not guild_id:
            await _say(msg, section_card("❌ **只能在服务器的文字频道里使用该命令。**", Theme.DANGER))
            return

        channel = await api.user_voice_channel(guild_id, msg.author_id)
        if not channel:
            await _say(msg, section_card(
                "❌ **你当前不在任何语音频道**\n请先进入一个语音频道，再发 `/log`。", Theme.DANGER))
            return

        ok, hint = dependency_status()
        if not ok:
            await _say(msg, section_card(
                f"⚠️ **语音播报依赖未就绪**\n{hint}", Theme.WARNING))
            return

        channel_id = str(channel.get("id"))
        channel_name = channel.get("name") or channel_id

        if session.channel_id == channel_id and session.active:
            await _say(msg, section_card(
                f"🔊 **已经在你所在的语音频道** `#{channel_name}`\n进人/离开都会播报。", Theme.INFO))
            return

        members = await api.channel_members(channel_id)
        await session.join(channel_id, guild_id, members)

        await _say(msg, section_card(
            f"🔊 **已加入语音频道** `#{channel_name}`\n"
            f"进人/离开都会语音播报。\n"
            f"发 `/unlog` 可让机器人退出。",
            Theme.SUCCESS,
        ), temp=False)          # 加入通知对全频道可见，别人也知道机器人在语音里
        await session.send_panel()
        await session.speak("已进入语音频道。")

    @bot.command(name="unlog", prefixes=["/"], desc="机器人退出语音频道")
    @guarded("处理 /unlog 命令时出错", "退出语音频道时出现错误")
    async def cmd_unlog(msg: Message, *args):
        if session.active:
            await session.leave()
            await _say(msg, section_card("✅ 已退出语音频道。", Theme.SUCCESS), temp=False)
        else:
            await _say(msg, section_card("ℹ️ 当前不在语音频道。", Theme.INFO))

    @bot.command(name="vol", prefixes=["/"], desc="调节播报音量")
    @guarded("处理 /vol 命令时出错", "调节音量时出现错误")
    async def cmd_vol(msg: Message, *args):
        arg = _volume_arg(msg.content)
        if not arg:
            if session.active:
                await session.refresh_panel()
                await _say(msg, section_card("🔊 音量面板已刷新，请到语音频道聊天栏查看。", Theme.INFO))
            else:
                await _say(msg, section_card(
                    f"🔊 **当前音量** `{session.volume}%`\n"
                    f"（机器人不在语音频道时，面板只在频道内可见）\n"
                    f"用法：`/vol 60`、`/vol +5`、`/vol -5`",
                    Theme.INFO,
                ))
            return

        volume = await _apply_volume(arg)
        if volume is None:
            await _say(msg, section_card(
                "❌ **参数错误**\n例如：`/vol 60`、`/vol +5`、`/vol -5`", Theme.DANGER))
            return
        await _say(msg, section_card(f"🔊 音量已设为 **{volume}%**", Theme.SUCCESS))

    # ---------------------------------------------------------- 事件
    @bot.on_event(EventTypes.JOINED_CHANNEL)
    async def on_joined_channel(bot, event):
        body = event.body or {}
        if not session.active or str(body.get("channel_id")) != session.channel_id:
            return
        session.post_event("join", body.get("user_id") or "")

    @bot.on_event(EventTypes.EXITED_CHANNEL)
    async def on_exited_channel(bot, event):
        body = event.body or {}
        if not session.active or str(body.get("channel_id")) != session.channel_id:
            return
        session.post_event("leave", body.get("user_id") or "")

    @bot.on_event(EventTypes.MESSAGE_BTN_CLICK)
    async def on_panel_button(bot, event):
        body = event.body or {}
        value = str(body.get("value") or "").strip()
        if not value.startswith("/vol"):
            return

        # 只处理我们自己那张音量面板上的按钮，别的卡片的 /vol 值一律不认
        panel_id = session.panel_msg_id
        msg_id = str(body.get("msg_id") or "")
        if panel_id and msg_id and msg_id != panel_id:
            return

        arg = _volume_arg(value)
        if not arg:
            return
        try:
            await _apply_volume(arg)
        except Exception as exc:
            logger.warning(f"[vol] 按钮调音量失败: {exc}")
        else:
            logger.info(f"[vol] 按钮调音量 -> {session.volume}%")

    # ---------------------------------------------------------- 帮助
    ctx.help.add("语音播报", [
        "• `/log`（或 `/加入`） - 机器人进入你所在的语音频道，进人/离开会语音播报",
        "• `/unlog` - 让机器人退出语音频道",
        "• `/vol` - 音量面板；`/vol 60`、`/vol +5`、`/vol -5`",
    ])


async def shutdown(ctx) -> None:
    """退出时不赖在语音频道里，同时回收推流进程和缓存。"""
    if _SESSION is not None:
        await _SESSION.close()
