# -*- coding: utf-8 -*-
"""音频基础：PCM 常量、静音块、音量缩放、PCM 缓存。

参数来自原 ``main1.py``：48kHz / 立体声 / 16bit 小端，这是 KOOK RTP 语音通道的要求。

内存上的三处改动（对应 ``main1.py`` 的原始实现）：
1. **缓存按字节数封顶**。原来 ``PCM_CACHE`` 只限"30 条"，但一条 1.5 秒的句子就有
   288 KB，30 条能顶到 8~9 MB，长句多的话更高。现在同时限条数和总字节（默认 6 MB）。
2. **静音块复用**。原来每次播报都 ``b"\\x00" * n`` 现分配一次 57 KB，现在按毫秒缓存。
3. **LRU 用 OrderedDict 而不是 list**，命中时 ``move_to_end`` 是 O(1)，
   原来用 ``list.remove`` 是 O(n) 且从 list 里删元素不释放底层列表容量。
"""
from array import array
from collections import OrderedDict
from typing import Dict, Optional

SAMPLE_RATE = 48000      # KOOK 语音固定 48kHz
CHANNELS = 2             # 立体声
SAMPLE_WIDTH = 2         # s16le，每采样 2 字节
BYTES_PER_SECOND = SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH   # 192000 B/s

# 毫秒 -> 静音字节（懒生成，用不到就不占内存）
_SILENCE_CACHE: Dict[int, bytes] = {}


def silence_pcm(seconds: float) -> bytes:
    """指定时长的静音 PCM（同一时长只会分配一次）。"""
    ms = max(1, int(round(seconds * 1000)))
    data = _SILENCE_CACHE.get(ms)
    if data is None:
        data = b"\x00" * (BYTES_PER_SECOND * ms // 1000)
        _SILENCE_CACHE[ms] = data
    return data


def scale_pcm(pcm: bytes, percent: int) -> bytes:
    """按百分比缩放采样值。

    用整数定点（``k = percent * 1024 / 100``，取值时 ``s * k >> 10``）：
    比 ``int(s * percent / 100)`` 的浮点运算快一倍多，长句播报的 CPU 抖动也小。
    """
    if percent >= 100:
        return pcm
    factor = max(0, percent) * 1024 // 100
    if factor == 0:
        return b"\x00" * len(pcm)
    samples = array("h")
    samples.frombytes(pcm)
    return array("h", (value * factor >> 10 for value in samples)).tobytes()


class PcmCache:
    """按"字节数 + 条数"双上限的 LRU 缓存（键是我要播报的文本）。"""

    def __init__(self, max_bytes: int, max_items: int) -> None:
        self._data: "OrderedDict[str, bytes]" = OrderedDict()
        self._bytes = 0
        self._max_bytes = max(0, max_bytes)
        self._max_items = max(1, max_items)

    def get(self, key: str) -> Optional[bytes]:
        pcm = self._data.get(key)
        if pcm is not None:
            self._data.move_to_end(key)
        return pcm

    def put(self, key: str, pcm: bytes) -> None:
        if not pcm or len(pcm) > self._max_bytes:
            return      # 单条就超上限：不缓存，直接播完丢掉
        old = self._data.pop(key, None)
        if old is not None:
            self._bytes -= len(old)
        self._data[key] = pcm
        self._bytes += len(pcm)
        while self._data and (self._bytes > self._max_bytes or len(self._data) > self._max_items):
            _, dropped = self._data.popitem(last=False)
            self._bytes -= len(dropped)

    def clear(self) -> None:
        self._data.clear()
        self._bytes = 0

    @property
    def size_bytes(self) -> int:
        return self._bytes

    @property
    def count(self) -> int:
        return len(self._data)

    def __repr__(self) -> str:
        return f"<PcmCache {self.count}条 / {self._bytes / 1024:.0f}KB / 上限 {self._max_bytes / 1024:.0f}KB>"
