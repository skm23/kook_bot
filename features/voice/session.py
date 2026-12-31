# -*- coding: utf-8 -*-
import asyncio
import time
from typing import Dict, List, Optional

from loguru import logger

from core.config import VoiceSettings

from .api import VoiceApi
from .audio import scale_pcm, silence_pcm
from .panel import build_vol_card
from .stream import VoiceStream
from .tts import TtsEngine

EVENT_QUEUE_SIZE = 64
VOICE_KEEPALIVE_INTERVAL = 45      # KOOK 语音信令保活间隔（秒）
RTP_SILENCE_INTERVAL = 0.2         # 空闲期喂静音的间隔（秒）
RTP_SILENCE_SECONDS = 0.2          # 每次喂多长的静音（与间隔相当 = 近乎连续不断包）
LEAVE_GRACE = 1.2                  # 最后一人离开后等这句播完再退出（秒）


class VoiceSession:
    """同一时间只监听一个语音频道的会话。"""

    def __init__(self, api: VoiceApi, tts: TtsEngine, cfg: VoiceSettings) -> None:
        self.api = api
        self.tts = tts
        self.cfg = cfg

        self.volume = cfg.volume
        self.channel_id = ""
        self.guild_id = ""
        self.names: Dict[str, str] = {}
        self.panel_msg_id = ""

        self._bot_id = ""
        self._stream: Optional[VoiceStream] = None
        # 两把锁分工：
        # _speak_lock 只保证"谁先谁后"（多个人同时进频道时播报顺序不乱），
        # _write_lock 才真正串行化对 ffmpeg stdin 的写，静音保活和播报共用这把。
        # 分开的原因是：合成一句 TTS 要 1~2 秒（走网络），如果这期间也握着写锁，
        # 静音保活会被堵死，RTP 就断包 2~3 秒 —— 空闲越久，接收端越要重新缓冲，
        # 表现就是"很久没人，第一个进来的人反应特别慢"。
        self._speak_lock = asyncio.Lock()
        self._write_lock = asyncio.Lock()
        self._panel_lock = asyncio.Lock()
        self._ping_task: Optional[asyncio.Task] = None
        self._feed_task: Optional[asyncio.Task] = None
        self._queue: Optional["asyncio.Queue[tuple]" ] = None
        self._worker: Optional[asyncio.Task] = None
        self._leaving = False

    # ------------------------------------------------------------ 查询
    @property
    def active(self) -> bool:
        return bool(self.channel_id) and self._stream is not None

    async def bot_id(self) -> str:
        """机器人自己的 id（缓存）。"""
        if not self._bot_id:
            me = await self.api.me()
            self._bot_id = str(me.get("id", "") or "")
        return self._bot_id

    # ------------------------------------------------------------ 进/出频道
    async def join(self, channel_id: str, guild_id: str, members: Optional[List[Dict]] = None) -> None:
        """加入语音频道并开始监听。失败会抛异常，由命令层回消息。"""
        if self.channel_id == channel_id and self._stream is not None and self._stream.alive:
            return      # 已经在监听同一个频道，不重复 join（重复 join 会让 RTP 参数失效）

        if self.channel_id:
            await self.leave()
            await asyncio.sleep(2)   # 官方提示：退出后间隔 2-3 秒再加入，避免报错

        rtc = await self._join_request(channel_id)

        self.channel_id = channel_id
        self.guild_id = guild_id
        self._stream = VoiceStream(rtc)
        try:
            await self._stream.start()
        except Exception:
            await self.leave()       # 推流起不来就别赖在频道里
            raise

        self._start_tasks()

        bot_id = await self.bot_id()
        if members is None:
            try:
                members = await self.api.channel_members(channel_id)
            except Exception as exc:
                logger.warning(f"[voice] 拉取频道成员失败: {exc}")
                members = []
        # 合并成一个 id -> 昵称 的字典，顺便排除机器人自己
        self.names = {
            str(u.get("id")): (u.get("nickname") or u.get("username") or str(u.get("id")))
            for u in members
            if u.get("id") and str(u.get("id")) != bot_id
        }
        logger.info(f"[voice] 已加入语音频道 {channel_id}，当前 {len(self.names)} 人")

    async def _join_request(self, channel_id: str) -> Dict:
        """请求 /voice/join，失败后按官方建议等 2 秒重试一次。"""
        try:
            return await self.api.join_voice(channel_id)
        except Exception as exc:
            logger.warning(f"[voice] 首次 /voice/join 失败: {exc}，2 秒后重试")
            await asyncio.sleep(2)
            return await self.api.join_voice(channel_id)

    async def leave(self) -> None:
        """退出语音频道并释放所有资源（推流进程、任务、状态）。"""
        if self._leaving:
            return
        self._leaving = True
        try:
            await self._stop_tasks()

            stream, self._stream = self._stream, None
            if stream is not None:
                await stream.stop()

            channel_id, self.channel_id = self.channel_id, ""
            if channel_id:
                await self.api.safe_leave(channel_id)

            # 顺手把音量面板删掉，别在语音频道聊天栏留一张没用的卡片
            panel_id, self.panel_msg_id = self.panel_msg_id, ""
            if panel_id:
                try:
                    await self.api.delete_message(panel_id)
                except Exception as exc:
                    logger.debug(f"[vol] 退出时删除面板失败（忽略）: {exc}")

            self.guild_id = ""
            self.names.clear()
            logger.info(f"[voice] 已退出语音频道；PCM 缓存 {self.tts.cache}")
        finally:
            self._leaving = False

    async def close(self) -> None:
        """机器人关闭时的收尾：退出频道并释放 PCM 缓存 / 合成线程。"""
        await self.leave()
        self.tts.cache.clear()
        self.tts.close()

    # ------------------------------------------------------------ 播报
    async def speak(self, text: str) -> None:
        """串行播报一句（命中缓存直接推流，否则先合成）。"""
        stream = self._stream
        if not self.active or stream is None or not stream.alive:
            return

        async with self._speak_lock:
            # 合成期间只占"顺序锁"，写锁留给静音保活，RTP 不会因为合成而断包
            started = time.perf_counter()
            pcm = await self.tts.get_pcm(text)      # TtsError 交给调用方处理
            synth = time.perf_counter() - started
            if not pcm:
                logger.warning("[voice] 合成结果为空，跳过播报")
                return
            # 等合成这段时间里可能已经被 leave() 换掉/停掉了
            if stream is not self._stream or not stream.alive:
                return

            async with self._write_lock:
                push_started = time.perf_counter()
                await stream.write(scale_pcm(pcm, self.volume))
                await stream.write(silence_pcm(0.3))
                push = time.perf_counter() - push_started

        logger.info(
            f"[voice] 播报：{text}（合成 {synth:.2f}s，推流 {push:.2f}s，"
            f"音频 {len(pcm) / 192000:.1f}s）"
        )

    # ------------------------------------------------------------ 音量面板
    async def send_panel(self) -> None:
        """在语音频道聊天栏发音量面板，记下 msg_id 供原地刷新。"""
        if not self.channel_id:
            return
        content = build_vol_card(self.volume, self.cfg.volume_step, self.cfg.max_volume)
        try:
            self.panel_msg_id = await self.api.send_card(self.channel_id, content)
            logger.info(f"[vol] 音量面板已发送 volume={self.volume}%")
        except Exception as exc:
            logger.warning(f"[vol] 发送音量面板失败: {exc}")

    async def refresh_panel(self) -> None:
        """刷新面板：优先原地 update，失败则删旧重发。"""
        async with self._panel_lock:
            content = build_vol_card(self.volume, self.cfg.volume_step, self.cfg.max_volume)
            if self.panel_msg_id:
                try:
                    await self.api.update_card(self.panel_msg_id, content)
                    logger.debug(f"[vol] 面板已刷新 volume={self.volume}%")
                    return
                except Exception as exc:
                    logger.warning(f"[vol] 面板原地刷新失败（{exc}），改为删除重发")
                    try:
                        await self.api.delete_message(self.panel_msg_id)
                    except Exception as exc2:
                        logger.debug(f"[vol] 删除旧面板失败: {exc2}")
                    self.panel_msg_id = ""
            await self.send_panel()

    async def set_volume(self, value: int) -> int:
        """设置音量（自动钳到上下限），频道内会同步刷新面板。"""
        self.volume = max(self.cfg.min_volume, min(self.cfg.max_volume, int(value)))
        if self.channel_id:
            await self.refresh_panel()
        return self.volume

    # ------------------------------------------------------------ 事件队列
    def post_event(self, kind: str, user_id: str) -> None:
        """投递进人/离开事件（不阻塞 khl 的事件分发）。"""
        queue = self._queue
        if queue is None or not user_id:
            return
        try:
            queue.put_nowait((kind, str(user_id)))
        except asyncio.QueueFull:
            logger.warning("[voice] 事件队列已满，丢弃一条事件")

    async def _event_worker(self) -> None:
        queue = self._queue
        if queue is None:
            return
        while True:
            kind, user_id = await queue.get()
            try:
                if kind == "join":
                    await self._handle_join(user_id)
                elif kind == "leave":
                    await self._handle_leave(user_id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(f"[voice] 处理 {kind} 事件失败: {exc}")
            finally:
                queue.task_done()

    async def _handle_join(self, user_id: str) -> None:
        """有人进频道：念昵称。"""
        if not self.active:
            return
        if user_id == await self.bot_id():
            return
        if user_id in self.names:
            return      # 已经在名单里（重复事件/重连），不重复播报
        name = await self._lookup_name(user_id)
        self.names[user_id] = name
        await self.speak(f"{name} 进入了语音频道。")

    async def _handle_leave(self, user_id: str) -> None:
        """有人离开：念昵称；频道里没人了自动退出。"""
        if not self.active:
            return
        bot_id = await self.bot_id()
        if user_id == bot_id:
            return

        name = self.names.pop(user_id, None) or user_id
        await self.speak(f"{name} 离开了语音频道。")

        try:
            members = await self.api.channel_members(self.channel_id)
        except Exception as exc:
            logger.warning(f"[voice] 拉取频道成员失败: {exc}")
            return
        if any(str(u.get("id")) != bot_id for u in members):
            return      # 还有人，继续留守

        await asyncio.sleep(LEAVE_GRACE)   # 等这句"离开了"播完再掐流
        await self.leave()

    async def _lookup_name(self, user_id: str) -> str:
        """查昵称，查不到就用 id。"""
        cached = self.names.get(user_id)
        if cached:
            return cached
        try:
            members = await self.api.channel_members(self.channel_id)
        except Exception:
            return user_id
        for user in members:
            if str(user.get("id")) == user_id:
                return user.get("nickname") or user.get("username") or user_id
        return user_id

    # ------------------------------------------------------------ 任务管理
    def _start_tasks(self) -> None:
        self._queue = asyncio.Queue(maxsize=EVENT_QUEUE_SIZE)
        self._worker = asyncio.create_task(self._event_worker())
        self._ping_task = asyncio.create_task(self._voice_ping())
        self._feed_task = asyncio.create_task(self._feed_silence())

    async def _stop_tasks(self) -> None:
        for attr in ("_worker", "_ping_task", "_feed_task"):
            task = getattr(self, attr, None)
            setattr(self, attr, None)
            if task is None:
                continue
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self._queue = None

    async def _voice_ping(self) -> None:
        """KOOK 语音信令保活：监听期间每 45 秒一次。"""
        while self.channel_id:
            await asyncio.sleep(VOICE_KEEPALIVE_INTERVAL)
            channel_id = self.channel_id
            if not channel_id:
                break
            try:
                await self.api.keep_alive(channel_id)
            except Exception as exc:
                logger.warning(f"[voice] keep-alive 失败: {exc}")

    async def _feed_silence(self) -> None:
        """RTP 静音保活：空闲时近乎连续地喂静音。

        每 :data:`RTP_SILENCE_INTERVAL` 秒喂 :data:`RTP_SILENCE_SECONDS` 秒静音，
        占空比接近 100%（原来 1.5s 才喂 0.15s，只有 10%）。这样 RTP 包永远不断，
        接收端的 jitter buffer 不会因为长时间空档而"排空再重灌" —— 空闲很久后
        第一个进频道的人就不会先等一段重新缓冲。

        代价很小：实测 ffmpeg 编码同样的静音约占 3% 一个核，流量约 48 kbps。
        """
        silent = silence_pcm(RTP_SILENCE_SECONDS)
        while True:
            await asyncio.sleep(RTP_SILENCE_INTERVAL)
            stream = self._stream
            if stream is None:
                break
            if not stream.alive:
                logger.warning(
                    "[voice] RTP 推流进程已退出，静音保活停止（此时不会再有播报，需要重新 /re）"
                )
                break
            try:
                async with self._write_lock:
                    await stream.write(silent)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # 单次失败绝不能退出循环：保活一旦停掉，RTP 就彻底没包了
                logger.debug(f"[voice] 静音保活写入失败（下一拍重试）: {exc}")
