# -*- coding: utf-8 -*-
"""TTS 延迟对比工具：量 edge-tts（在线）和 local（Windows SAPI）各自多久能出声。

用法::

    python tools/tts_bench.py                 # 两种后端都跑一遍，各 3 句
    python tools/tts_bench.py --engine local  # 只测本地
    python tools/tts_bench.py --voices        # 列出本机 SAPI 音色
    python tools/tts_bench.py --text "..."    # 自定义要念的句子

意义：``speak()`` 的"合成"耗时就是人进频道到听见声音之间那段等待，
``--engine`` 决定它走网络还是走本机。
"""
import argparse
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from features.voice.audio import PcmCache, silence_pcm  # noqa: E402
from features.voice.tts import TtsEngine, TtsError  # noqa: E402

DEFAULT_TEXTS = (
    "小明 进入了语音频道。",
    "小红 进入了语音频道。",
    "有个叫测试玩家的家伙 进入了语音频道。",
)


async def run_engine(engine: str, texts, voice: str, local_voice: str, local_rate: int) -> None:
    print(f"\n=== {engine} ===")
    cache = PcmCache(6 * 1024 * 1024, 32)
    tts = TtsEngine(cache, voice, "+0%", engine=engine,
                    local_voice=local_voice, local_rate=local_rate)
    # 第一次合成之前的时间也算进去：本地后端要初始化 COM + 创建 SpVoice
    warm = time.perf_counter()
    try:
        first_text = texts[0]
        pcm = await tts.get_pcm(first_text)
        cost = time.perf_counter() - warm
        print(f"  首次（含后端初始化）：{cost * 1000:.0f}ms | 音频 {len(pcm) / 192000:.2f}s")
        if engine == "local" and tts.local is not None:
            print(f"  选中音色：{tts.local.voice_desc}")
    except TtsError as exc:
        print(f"  失败：{exc}")
        tts.close()
        return

    for index, text in enumerate(texts, 1):
        started = time.perf_counter()
        pcm = await tts.get_pcm(text)
        cost = time.perf_counter() - started
        hit = "缓存命中" if cost < 0.01 else "重新合成"
        print(f"  第{index}句 {hit}：{cost * 1000:.0f}ms | {len(text)}字 | "
              f"音频 {len(pcm) / 192000:.2f}s")
    tts.close()
    print(f"  PCM 缓存：{tts.cache}，静音块 {len(silence_pcm(0.2)) / 1024:.0f}KB/0.2s")


def list_voices() -> None:
    from features.voice.local_tts import LocalTts

    local = LocalTts()
    local._ensure()          # 同步初始化，只为列举
    for name in local.names():
        print(" ", name)
    local.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="TTS 延迟对比")
    parser.add_argument("--engine", choices=("edge", "local", "both"), default="both")
    parser.add_argument("--voice", default="zh-CN-XiaoxiaoNeural", help="edge-tts 音色")
    parser.add_argument("--local-voice", default="", help="SAPI 音色关键字，如 Huihui")
    parser.add_argument("--local-rate", type=int, default=0, help="SAPI 语速 -10~10")
    parser.add_argument("--text", action="append", help="自定义句子，可多次传")
    parser.add_argument("--voices", action="store_true", help="列出本机 SAPI 音色")
    args = parser.parse_args()

    if args.voices:
        list_voices()
        return 0

    texts = tuple(args.text) if args.text else DEFAULT_TEXTS
    engines = ("edge", "local") if args.engine == "both" else (args.engine,)
    for engine in engines:
        asyncio.run(run_engine(engine, texts, args.voice, args.local_voice, args.local_rate))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
