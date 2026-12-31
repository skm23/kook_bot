# -*- coding: utf-8 -*-
"""常驻的 RTP 推流进程（一次语音连接对应一个实例）。

对应原 ``main1.py`` 的 ``start_stream`` / ``stop_stream`` / ``_drain_stderr``。

为什么必须常驻而不是每句起一个 ffmpeg：
RTP 的 SSRC 和序列号要连续，每句新建进程都会让对端重新缓冲，听起来就是"每句开头卡一下"。
所以 join 时启动一次，之后只往 stdin 喂 PCM，leave 时销毁。

相对原实现修复的泄漏点：
* 原来每次 ``start_stream`` 都 ``create_task(_drain_stderr(proc))`` 且从不取消，
  反复进出频道会攒下一堆读旧进程 stderr 的任务；
* 原来 ``stop_stream`` 只 ``kill()`` 不 ``await wait()``，Windows 上会留下未回收的子进程；
  现在取消 stderr 任务 → 关 stdin → kill → wait，完整回收句柄和进程。
"""
import asyncio
from typing import Optional

from loguru import logger

from .audio import CHANNELS, SAMPLE_RATE, silence_pcm
from .tts import ffmpeg_path


class VoiceStream:
    """把 PCM 持续喂给 ffmpeg，由它按 RTP 发给 KOOK 语音服务器。"""

    def __init__(self, rtc: dict) -> None:
        self._rtc = rtc or {}
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._stderr_task: Optional[asyncio.Task] = None

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def start(self) -> None:
        """启动推流进程并先灌 0.3 秒静音（让对端先把流建立起来）。"""
        if self.alive:
            return

        exe = ffmpeg_path()
        if not exe:
            raise RuntimeError("找不到 ffmpeg，请先安装并加入 PATH")

        rtc = self._rtc
        ip = rtc.get("ip")
        port = rtc.get("port")
        if not ip or not port:
            raise RuntimeError(f"语音服务器参数异常: {rtc}")

        ssrc = rtc.get("audio_ssrc", "1111")
        pt = rtc.get("audio_pt", "111")

        # rtcp_mux 为 true 时 RTCP 复用 RTP 端口，不再单独传 rtcpport
        if rtc.get("rtcp_mux"):
            dst = f"rtp://{ip}:{port}"
        else:
            rtcp_port = rtc.get("rtcp_port") or port
            dst = f"rtp://{ip}:{port}?rtcpport={rtcp_port}"

        # 参数与原 main1.py 保持一致（音质/包长都是调过的），只多加了 -nostdin
        cmd = [
            exe, "-hide_banner", "-loglevel", "error", "-nostdin",
            "-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS), "-i", "pipe:0",
            "-map", "0:a:0", "-acodec", "libopus", "-ab", "48k",
            "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS),
            "-application", "voip",
            "-f", "rtp", "-payload_type", str(pt), "-ssrc", str(ssrc), dst,
        ]
        logger.debug(f"[voice] stream cmd = {' '.join(cmd)}")

        self._proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        self._stderr_task = asyncio.create_task(self._drain_stderr(self._proc))
        logger.info(f"[voice] RTP 推流已启动 pid={self._proc.pid} -> {dst}")

        # 预热一段静音，先把 RTP 流建立起来，避免首句卡顿
        try:
            await self.write(silence_pcm(0.5))
        except Exception as exc:
            logger.debug(f"[voice] 预热静音写入失败: {exc}")

    async def write(self, pcm: bytes) -> None:
        """往 ffmpeg stdin 写一段 PCM（调用方负责串行化）。"""
        if not pcm or self._proc is None or self._proc.stdin is None:
            return
        if self._proc.returncode is not None:
            return
        self._proc.stdin.write(pcm)
        await self._proc.stdin.drain()

    async def stop(self) -> None:
        """停止推流并回收进程。"""
        proc, self._proc = self._proc, None

        task, self._stderr_task = self._stderr_task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

        if proc is None:
            return

        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except Exception:
            pass
        try:
            if proc.returncode is None:
                proc.kill()
        except Exception:
            pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except Exception:
            pass
        logger.info(f"[voice] RTP 推流已停止 pid={proc.pid}")

    @staticmethod
    async def _drain_stderr(proc: asyncio.subprocess.Process) -> None:
        """把 ffmpeg 的 stderr 读掉。

        不读的话管道写满会把 ffmpeg 卡死（整个播报就"没声音也不报错"）。
        只记 debug 级别，避免刷屏。
        """
        if proc.stderr is None:
            return
        try:
            while True:
                line = await proc.stderr.readline()
                if not line:
                    break
                text = line.decode("utf-8", "ignore").strip()
                if text:
                    logger.debug(f"[ffmpeg] {text}")
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
