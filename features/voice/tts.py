# -*- coding: utf-8 -*-
"""文字转语音：edge-tts 在线合成 → ffmpeg 解码成 48k 立体声 s16le PCM。

对应原 ``main1.py`` 的 ``tts_pcm`` / ``tts_to_pcm`` / ``pcm_cache``。

改动：
* ``edge_tts`` 改成**懒加载**（函数内 import）。它依赖链很长（aiohttp、certifi、tabulate…），
  而且没装的时候不应该让整个机器人起不来——现在只在真的要用语音时才 import。
* 合成失败不再返回空 bytes 让上层"静默卡住"，而是抛 :class:`TtsError`，由会话层回消息提示。
* ffmpeg 参数加 ``-nostdin``：避免它去抢标准输入（RTP 推流时尤其重要）。
"""
import asyncio
import shutil
from typing import List, Tuple

from loguru import logger

from .audio import CHANNELS, SAMPLE_RATE, PcmCache


class TtsError(RuntimeError):
    """合成/解码失败。"""


def ffmpeg_path() -> str:
    """找 ffmpeg（找不到返回空串）。"""
    return shutil.which("ffmpeg") or ""


def dependency_status() -> Tuple[bool, str]:
    """检查依赖是否齐全，返回 (是否可用, 缺失说明)。"""
    missing: List[str] = []
    if not ffmpeg_path():
        missing.append("ffmpeg（需要能在 PATH 里直接执行）")
    try:
        import edge_tts  # noqa: F401
    except Exception:
        missing.append("edge-tts（pip install edge-tts）")
    if missing:
        return False, "缺少依赖：" + "、".join(missing)
    return True, ""


class TtsEngine:
    """带缓存的中文语音合成。"""

    def __init__(self, cache: PcmCache, voice: str, rate: str) -> None:
        self._cache = cache
        self._voice = voice
        self._rate = rate

    @property
    def cache(self) -> PcmCache:
        return self._cache

    async def get_pcm(self, text: str) -> bytes:
        """取某个文本的 PCM（命中缓存直接返回）。"""
        cached = self._cache.get(text)
        if cached is not None:
            return cached
        pcm = await self._synthesize(text)
        if pcm:
            self._cache.put(text, pcm)
        return pcm

    async def _synthesize(self, text: str) -> bytes:
        try:
            import edge_tts
        except Exception as exc:  # 没装 edge-tts
            raise TtsError("缺少 edge-tts，请执行：pip install edge-tts") from exc

        mp3 = bytearray()
        try:
            communicate = edge_tts.Communicate(text, voice=self._voice, rate=self._rate)
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    mp3 += chunk["data"]
        except Exception as exc:
            raise TtsError(f"edge-tts 合成失败: {exc}") from exc

        if not mp3:
            raise TtsError("edge-tts 没有返回音频数据")

        return await self._decode(mp3)

    async def _decode(self, mp3: bytearray) -> bytes:
        exe = ffmpeg_path()
        if not exe:
            raise TtsError("找不到 ffmpeg，请先安装并加入 PATH")

        proc = await asyncio.create_subprocess_exec(
            exe, "-hide_banner", "-loglevel", "error", "-nostdin",
            "-i", "pipe:0",
            "-f", "s16le",
            "-ar", str(SAMPLE_RATE),
            "-ac", str(CHANNELS),
            "-acodec", "pcm_s16le",
            "-",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            pcm, err = await proc.communicate(bytes(mp3))
        finally:
            # communicate 已经回收进程；这里只做保险，防止异常路径留僵尸进程
            if proc.returncode is None:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass

        if proc.returncode != 0:
            detail = (err or b"").decode("utf-8", "ignore").strip()[:200]
            raise TtsError(f"ffmpeg 解码失败（code={proc.returncode}）{detail}")
        if not pcm:
            raise TtsError("ffmpeg 解码结果为空")
        logger.debug(f"[tts] 解码完成 {len(pcm) / 1024:.0f}KB（{len(mp3) / 1024:.0f}KB mp3）")
        return pcm
