# -*- coding: utf-8 -*-
import asyncio
import shutil
from typing import List, Optional, Tuple

from loguru import logger

from .audio import CHANNELS, SAMPLE_RATE, PcmCache
from .local_tts import LocalTts, LocalTtsError


class TtsError(RuntimeError):
    """合成/解码失败。"""


def ffmpeg_path() -> str:
    """找 ffmpeg（找不到返回空串）。"""
    return shutil.which("ffmpeg") or ""


def dependency_status(engine: str = "edge") -> Tuple[bool, str]:
    """检查依赖是否齐全，返回 (是否可用, 缺失说明)。

    ``engine`` 为 ``local`` 时检查 comtypes（Windows SAPI 方案），
    否则检查 edge-tts（在线合成）。ffmpeg 两种都要。
    """
    missing: List[str] = []
    if not ffmpeg_path():
        missing.append("ffmpeg（需要能在 PATH 里直接执行）")
    if (engine or "edge").lower() == "local":
        try:
            import comtypes  # noqa: F401
        except Exception:
            missing.append("comtypes（pip install comtypes，本地 SAPI 需要）")
    else:
        try:
            import edge_tts  # noqa: F401
        except Exception:
            missing.append("edge-tts（pip install edge-tts）")
    if missing:
        return False, "缺少依赖：" + "、".join(missing)
    return True, ""


class TtsEngine:
    """带缓存的中文语音合成（``edge`` 在线 / ``local`` 本机 SAPI）。"""

    def __init__(
        self,
        cache: PcmCache,
        voice: str,
        rate: str,
        engine: str = "edge",
        local_voice: str = "",
        local_rate: int = 0,
    ) -> None:
        self._cache = cache
        self._voice = voice
        self._rate = rate
        self._engine = (engine or "edge").strip().lower()
        if self._engine not in ("edge", "local"):
            logger.warning(f"[tts] 未知的 VOICE_TTS_ENGINE={engine!r}，回退到 edge")
            self._engine = "edge"
        self._local = (
            LocalTts(local_voice, int(local_rate or 0)) if self._engine == "local" else None
        )

    @property
    def cache(self) -> PcmCache:
        return self._cache

    @property
    def engine(self) -> str:
        return self._engine

    @property
    def local(self) -> Optional[LocalTts]:
        return self._local

    def close(self) -> None:
        if self._local is not None:
            self._local.close()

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
        if self._local is not None:
            return await self._synthesize_local(text)
        return await self._synthesize_edge(text)

    async def _synthesize_local(self, text: str) -> bytes:
        """本机 SAPI：出 WAV，交给 ffmpeg 统一转 48k 立体声。"""
        assert self._local is not None
        try:
            wav = await self._local.synth(text)
        except LocalTtsError as exc:
            raise TtsError(str(exc)) from exc
        return await self._decode(wav)

    async def _synthesize_edge(self, text: str) -> bytes:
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

    async def _decode(self, audio: bytes) -> bytes:
        """任意容器（mp3/wav）→ 48k 立体声 s16le PCM。"""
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
            pcm, err = await proc.communicate(audio)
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
        logger.debug(f"[tts] 解码完成 {len(pcm) / 1024:.0f}KB（源 {len(audio) / 1024:.0f}KB）")
        return pcm
