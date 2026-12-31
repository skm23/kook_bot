# -*- coding: utf-8 -*-
"""网络与时间小工具（``/ping``、``/time``）。

来源：原 ``main.py`` 的 measure_ping + 两个命令。
原实现里还有一个 ``command_timestamps`` 全局字典（记了又删，没人读），
这里直接去掉——不留无用的跨功能状态。
"""
import asyncio
import datetime
import statistics
import time
from typing import List

import aiohttp
from khl import Message

from core.ui import Theme, guarded, reply, section_card, titled_card

# 卡片底部按钮：点一下等于发对应命令（具体路由见 core/buttons.py）
BUTTONS = (
    ("📡 测延迟", "/ping"),
    ("🕐 当前时间", "/time"),
)


async def _say(msg, content, **kwargs):
    """本模块统一的回复出口：自动带上按钮。"""
    return await reply(
        msg, content, buttons=BUTTONS, **kwargs
    )

PING_TARGET = "https://www.baidu.com"
PING_ROUNDS = 10


async def measure_ping() -> tuple[float, int, int]:
    """连打 10 次 GET，返回 (平均延迟ms, 成功次数, 总次数)。"""
    latencies: List[int] = []

    async with aiohttp.ClientSession() as session:
        for _ in range(PING_ROUNDS):
            try:
                start = time.time()
                async with session.get(PING_TARGET, timeout=10) as response:
                    await response.read()
                latencies.append(round((time.time() - start) * 1000, 2))
                await asyncio.sleep(0.5)
            except (asyncio.TimeoutError, aiohttp.ClientError):
                latencies.append(9999)
            except Exception:
                latencies.append(9999)

    valid = [lat for lat in latencies if lat < 9999]
    if valid:
        return round(statistics.mean(valid), 2), len(valid), len(latencies)
    return 9999, 0, len(latencies)


async def cmd_ping(msg: Message, *args):
    """ping：先测机器人响应，再测到百度网的延迟。"""
    received_at = time.time()

    send_start = time.time()
    await _say(msg, "收到\n等我回国处理")
    send_end = time.time()

    # 响应时间 = 发出这条回复的耗时；总响应时间 = 从收到命令算起的端到端耗时
    response_time = (send_end - send_start) * 1000
    total_time = (send_end - received_at) * 1000

    await _say(msg, section_card(
        f"🏓 **Pong!**\n"
        f"👤 用户: {msg.author.username}\n"
        f"⏰ 响应时间: {response_time:.2f} ms\n"
        f"⏰ 总响应时间: {total_time:.2f} ms\n"
        f"🤖 机器人状态: 正常运行",
        Theme.SECONDARY,
    ))

    await _say(msg, section_card(
        "🔄 正在测量网络延迟...\n"
        "📡 目标: www.baidu.com\n"
        "📦 数据包: 64字节\n"
        "🔢 测试次数: 10次\n"
        "⏳ 请稍候...",
        Theme.SUCCESS,
    ))

    avg_latency, ok_count, total_count = await measure_ping()

    if avg_latency < 50:
        status = "🟢 极佳"
    elif avg_latency < 100:
        status = "🟡 良好"
    elif avg_latency < 200:
        status = "🟠 一般"
    elif avg_latency < 9999:
        status = "🔴 较差"
    else:
        status = "⚫ 连接失败"

    if avg_latency < 9999:
        await _say(msg, titled_card(
            "🏓 Pong 测试结果",
            f"📡 **目标**: www.baidu.com\n"
            f"📦 **数据包**: 64字节\n"
            f"🔢 **测试次数**: {ok_count}/{total_count} 次成功\n"
            f"📊 **平均延迟**: {avg_latency}ms\n"
            f"📈 **网络状态**: {status}",
            Theme.SUCCESS,
            "💡 *延迟越低，网络连接质量越好*",
        ))
    else:
        await _say(msg, titled_card(
            "❌ Ping 测试失败",
            f"📡 **目标**: www.baidu.com\n"
            f"🔢 **测试次数**: {ok_count}/{total_count} 次成功",
            Theme.WARNING,
            "💡 *无法连接到目标服务器，请检查网络连接*",
        ))


async def cmd_time(msg: Message, *args):
    """当前时间。"""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    await _say(msg, section_card(
        f"🕒 **当前时间**\n"
        f"📅 日期时间: {now}\n"
        f"👤 用户: {msg.author.username}",
        Theme.INFO,
    ))


def setup(ctx) -> None:
    bot = ctx.bot
    bot.command(name="ping", prefixes=["/"])(guarded("处理 /ping 命令时出错", "测量延迟时出现错误")(cmd_ping))
    bot.command(name="time", prefixes=["/"])(guarded("处理 /time 命令时出错", "查询当前时间时出现错误")(cmd_time))

    ctx.help.add("工具", [
        "• `/ping` - 网络连接测试与 bot 响应时间",
        "• `/time` - 查看当前时间",
    ])
