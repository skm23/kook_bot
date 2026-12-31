# -*- coding: utf-8 -*-
import asyncio
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from typing import List, Tuple

from loguru import logger

# 中文音色关键字：没有显式指定音色时按这个顺序挑
ZH_VOICE_HINTS = ("chinese", "zh-cn", "huihui", "kangkang", "yaoyao", "xiaoxiao")


class LocalTtsError(RuntimeError):
    """本地合成失败。"""


class LocalTts:
    """SAPI 本地合成（线程内 COM，对象复用）。"""

    def __init__(self, voice_hint: str = "", rate: int = 0) -> None:
        self._voice_hint = (voice_hint or "").strip()
        self._rate = max(-10, min(10, int(rate)))
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sapi-tts")
        self._ready = False
        self._voice = None
        self._stream = None
        self._voice_desc = ""

    @property
    def voice_desc(self) -> str:
        """实际选中的音色描述（初始化前为空）。"""
        return self._voice_desc

    # ---------------------------------------------------------- 线程内 COM
    def _ensure(self) -> None:
        """初始化 COM 并创建（复用）SpVoice / SpFileStream，只做一次。"""
        if self._ready:
            return
        try:
            import comtypes            # noqa: F401
            import comtypes.client as cc
        except Exception as exc:
            raise LocalTtsError("缺少 comtypes，请执行：pip install comtypes") from exc

        import comtypes
        comtypes.CoInitialize()

        voice = cc.CreateObject("SAPI.SpVoice")
        voices = list(voice.GetVoices())
        if not voices:
            raise LocalTtsError("系统里没有任何 SAPI 音色")

        chosen = None
        if self._voice_hint:
            hint = self._voice_hint.lower()
            for item in voices:
                if hint in item.GetDescription().lower():
                    chosen = item
                    break
            if chosen is None:
                raise LocalTtsError(
                    f"没有匹配 {self._voice_hint!r} 的音色，可用："
                    + "、".join(v.GetDescription() for v in voices)
                )
        else:
            for item in voices:
                desc = item.GetDescription().lower()
                if any(key in desc for key in ZH_VOICE_HINTS):
                    chosen = item
                    break
        if chosen is None:
            raise LocalTtsError("系统里没有中文音色（设置 → 时间和语言 → 语音 → 添加语音）")

        voice.Voice = chosen
        voice.Rate = self._rate
        voice.Volume = 100          # 音量统一在 Python 侧缩 PCM，这里不掺和
        self._voice = voice
        self._stream = cc.CreateObject("SAPI.SpFileStream")
        self._voice_desc = chosen.GetDescription()
        self._ready = True
        logger.info(f"[tts] 本地 SAPI 就绪：{self._voice_desc}（语速 {self._rate:+d}）")

    def _synth_sync(self, text: str) -> bytes:
        """在 TTS 线程里同步合成一句，返回 WAV 字节。"""
        self._ensure()
        path = os.path.join(
            tempfile.gettempdir(), f"kook_bot_tts_{os.getpid()}_{id(text)}.wav"
        )
        stream = self._stream
        stream.Open(path, 3, False)     # 3 = SSFMCreateForWrite
        try:
            self._voice.AudioOutputStream = stream
            self._voice.Speak(text)
        finally:
            stream.Close()
        try:
            with open(path, "rb") as handle:
                data = handle.read()
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
        if not data:
            raise LocalTtsError("SAPI 没有输出音频")
        return data

    # ---------------------------------------------------------- 对外接口
    async def synth(self, text: str) -> bytes:
        """异步合成一句（内部丢进单线程 COM 线程）。"""
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(self._executor, self._synth_sync, text)
        except LocalTtsError:
            raise
        except Exception as exc:
            raise LocalTtsError(f"本地合成失败: {exc}") from exc

    async def probe(self) -> Tuple[bool, str]:
        """探一下能不能用（不抛异常），返回 (是否可用, 音色或原因)。"""
        loop = asyncio.get_running_loop()

        def check() -> Tuple[bool, str]:
            try:
                self._ensure()
            except Exception as exc:
                return False, str(exc)
            return True, self._voice_desc

        return await loop.run_in_executor(self._executor, check)

    def names(self) -> List[str]:
        """列出本机可用的 SAPI 音色（需要 COM 已初始化）。"""
        self._ensure()
        return [item.GetDescription() for item in self._voice.GetVoices()]

    def close(self) -> None:
        self._executor.shutdown(wait=False)
