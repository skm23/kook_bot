# -*- coding: utf-8 -*-
"""猜数字游戏。

来源：原 ``main.py`` 的 6 个命令 + ``func/guess_num.py`` 的两个状态类。
合并后本模块自包含：游戏状态、排行榜、命令注册都在这里，不依赖别的功能。

内存相关的改动：
* ``player_stats`` 原来只增不减（每个来玩过的人永久留一条），现在超过
  :data:`MAX_STAT_PLAYERS` 就按排行榜口径裁剪，只留最靠前的记录。
"""
import random
import time
from typing import Dict, List, Optional

from khl import Message
from khl.card import Card, Module

from core.ui import Theme, guarded, kmd_text, reply, section_card, titled_card

# 排行榜参与统计的人数上限（防止长期运行后 player_stats 无限增长）
MAX_STAT_PLAYERS = 500

# 卡片底部按钮：点一下等于发对应命令（值由 core.buttons 路由回命令系统）
BUTTONS = (
    ("🎮 新一局", "/新游戏"),
    ("🔢 猜 50", "/猜 50"),
    ("💡 要提示", "/提示"),
    ("🏁 结束", "/结束"),
    ("🏆 排行榜", "/排行榜"),
)


async def _say(msg, content, **kwargs):
    """本模块统一的回复出口：自动带上按钮，且**对全频道可见**（猜数字是公开玩法）。"""
    kwargs.setdefault("temp", False)
    return await reply(
        msg, content, buttons=BUTTONS, **kwargs
    )


class GameSession:
    """一局猜数字。"""

    def __init__(self, target_number: int, player_id: str, player_name: str, start_time: float):
        self.target_number = target_number
        self.player_id = player_id
        self.player_name = player_name
        self.start_time = start_time
        self.attempts = 0
        self.guess_history: List[int] = []

    def make_guess(self, guess: int) -> dict:
        """进行猜测并返回结果。"""
        self.attempts += 1
        self.guess_history.append(guess)

        if guess == self.target_number:
            return {"status": "correct", "message": "🎉 恭喜你猜对了！"}
        if guess < self.target_number:
            return {"status": "low", "message": "📈 猜小了，再试试！"}
        return {"status": "high", "message": "📉 猜大了，再试试！"}

    def get_hint(self) -> str:
        """获取提示。"""
        if len(self.guess_history) < 2:
            return "还没有足够的猜测来提供提示"

        last_guess = self.guess_history[-1]
        prev_guess = self.guess_history[-2]
        if abs(last_guess - self.target_number) < abs(prev_guess - self.target_number):
            return "🔥 更接近了！"
        return "❄️ 更远了！"

    def get_time_taken(self) -> float:
        """游戏耗时（秒）。"""
        return time.time() - self.start_time


class GuessManager:
    """猜数字的全部状态（每个频道一局 + 玩家战绩）。"""

    def __init__(self) -> None:
        self.active_games: Dict[str, GameSession] = {}
        self.player_stats: Dict[str, dict] = {}

    def start_game(self, channel_id: str, player_id: str, player_name: str) -> GameSession:
        """开始新游戏（同频道已有对局则先结束）。"""
        if channel_id in self.active_games:
            self.end_game(channel_id)

        self.active_games[channel_id] = GameSession(
            target_number=random.randint(1, 100),
            player_id=player_id,
            player_name=player_name,
            start_time=time.time(),
        )
        return self.active_games[channel_id]

    def end_game(self, channel_id: str) -> None:
        self.active_games.pop(channel_id, None)

    def get_game(self, channel_id: str) -> Optional[GameSession]:
        return self.active_games.get(channel_id)

    def record_win(self, player_id: str, player_name: str, attempts: int, time_taken: float) -> None:
        """记录一次胜利。"""
        if player_id not in self.player_stats:
            self.player_stats[player_id] = {
                "name": player_name,
                "wins": 0,
                "total_attempts": 0,
                "total_games": 0,
                "best_score": float("inf"),
                "best_time": float("inf"),
            }

        stats = self.player_stats[player_id]
        stats["wins"] += 1
        stats["total_attempts"] += attempts
        stats["total_games"] += 1
        if attempts < stats["best_score"]:
            stats["best_score"] = attempts
        if time_taken < stats["best_time"]:
            stats["best_time"] = time_taken

        if len(self.player_stats) > MAX_STAT_PLAYERS:
            self._prune_stats()

    def get_leaderboard(self) -> List[dict]:
        """排行榜（前 10）。"""
        return sorted(
            self.player_stats.values(),
            key=lambda x: (-x["wins"], x["best_score"], x["best_time"]),
        )[:10]

    def _prune_stats(self) -> None:
        """只保留排行榜口径下最靠前的 MAX_STAT_PLAYERS 名玩家。"""
        keep = sorted(
            self.player_stats.items(),
            key=lambda item: (-item[1]["wins"], item[1]["best_score"], item[1]["best_time"]),
        )[:MAX_STAT_PLAYERS]
        self.player_stats = dict(keep)


# 模块内唯一的可变状态（原来放在 func 包里由 main.py 直接引用）
_manager = GuessManager()


# ------------------------------------------------------------------ 命令
async def cmd_guess(msg: Message, number: str, *args):
    """猜数字：没有进行中的对局会自动开一局。"""
    channel_id = msg.ctx.channel.id
    user_id = msg.author.id
    username = msg.author.username

    try:
        guess_num = int(number)
        if guess_num < 1 or guess_num > 100:
            raise ValueError("数字必须在1-100之间")
    except ValueError:
        await _say(msg, section_card(
            "❌ **参数错误**\n请输入1-100之间的整数，例如: `/猜 50`", Theme.DANGER))
        return

    game = _manager.get_game(channel_id)

    if not game:
        # 没有进行中的游戏，自动开始新游戏
        game = _manager.start_game(channel_id, user_id, username)
        await _say(msg, titled_card(
            "🎯 新游戏开始",
            f"👤 玩家: {username}\n"
            f"🎲 数字范围: 1-100\n"
            f"💡 已猜测: {guess_num}\n\n"
            f"游戏已自动开始！请继续猜测。",
            Theme.INFO,
        ))
        result = game.make_guess(guess_num)
        await _send_guess_result(msg, result, game, is_first_guess=True)
        return

    if game.player_id != user_id:
        await _say(msg, section_card(
            f"⏸️ **游戏进行中**\n"
            f"当前 {game.player_name} 正在游戏中。\n"
            f"请等待当前游戏结束或使用 `/新游戏` 开始新游戏。",
            Theme.WARNING,
        ))
        return

    result = game.make_guess(guess_num)
    if result["status"] == "correct":
        time_taken = game.get_time_taken()
        _manager.record_win(user_id, username, game.attempts, time_taken)
        await _send_victory_message(msg, game, time_taken)
    else:
        await _send_guess_result(msg, result, game, is_first_guess=False)


async def cmd_new_game(msg: Message, *args):
    """开始新游戏。"""
    channel_id = msg.ctx.channel.id
    user_id = msg.author.id
    username = msg.author.username

    # 结束现有游戏（如果有）
    if channel_id in _manager.active_games:
        _manager.end_game(channel_id)

    _manager.start_game(channel_id, user_id, username)

    card = Card(
        Module.Header("🎯 新游戏开始"),
        Module.Section(kmd_text(
            f"👤 玩家: {username}\n"
            f"🎲 数字范围: 1-100\n"
            f"⏱️ 计时开始！\n\n"
            f"请使用 `/猜 数字` 开始猜测。"
        )),
        Module.Context(kmd_text("💡 提示: 数字在1到100之间")),
        theme=Theme.SUCCESS,
    )
    await _say(msg, card)


async def cmd_hint(msg: Message, *args):
    """提示：只比较最近两次猜测是近了还是远了。"""
    channel_id = msg.ctx.channel.id
    user_id = msg.author.id

    game = _manager.get_game(channel_id)
    if not game:
        await _say(msg, section_card(
            "❌ **没有进行中的游戏**\n请先使用 `/新游戏` 开始游戏。", Theme.DANGER))
        return

    if game.player_id != user_id:
        await _say(msg, section_card(
            f"🚫 **权限不足**\n只有游戏创建者 {game.player_name} 可以获取提示。", Theme.WARNING))
        return

    await _say(msg, section_card(
        f"💡 **提示**\n"
        f"{game.get_hint()}\n"
        f"📊 已尝试: {game.attempts} 次\n"
        f"📝 最近猜测: {game.guess_history[-1] if game.guess_history else '无'}",
        Theme.INFO,
    ))


async def cmd_end_game(msg: Message, *args):
    """结束游戏并公布答案。"""
    channel_id = msg.ctx.channel.id
    user_id = msg.author.id

    game = _manager.get_game(channel_id)
    if not game:
        await _say(msg, section_card(
            "❌ **没有进行中的游戏**\n当前没有需要结束的游戏。", Theme.DANGER))
        return

    if game.player_id != user_id:
        await _say(msg, section_card(
            f"🚫 **权限不足**\n只有游戏创建者 {game.player_name} 可以结束游戏。", Theme.WARNING))
        return

    _manager.end_game(channel_id)
    await _say(msg, section_card(
        f"🏁 **游戏结束**\n"
        f"正确答案是: **{game.target_number}**\n"
        f"📊 尝试次数: {game.attempts}\n"
        f"⏱️ 游戏时长: {game.get_time_taken():.1f}秒\n\n"
        f"使用 `/新游戏` 开始新游戏！",
        Theme.SECONDARY,
    ))


async def cmd_leaderboard(msg: Message, *args):
    """排行榜。"""
    leaderboard = _manager.get_leaderboard()
    if not leaderboard:
        await _say(msg, section_card(
            "📊 **排行榜**\n暂无游戏记录。\n快来成为第一个获胜者吧！", Theme.INFO))
        return

    lines = ""
    for i, player in enumerate(leaderboard, 1):
        lines += (
            f"**{i}. {player['name']}**\n"
            f"   🏆 胜利: {player['wins']}次 | "
            f"🎯 最佳: {player['best_score']}次 | "
            f"⏱️ 最快: {player['best_time']:.1f}秒\n"
        )

    await _say(msg, titled_card(
        "🏆 猜数字排行榜",
        f"📊 **顶尖玩家**\n\n{lines}",
        Theme.SUCCESS,
        "💡 排名依据: 胜利次数 → 最少尝试 → 最快时间",
    ))


async def cmd_help(msg: Message, *args):
    """猜数字帮助。"""
    await _say(msg, titled_card(
        "🤖 猜数字游戏帮助",
        "**🎯 游戏规则:**\n"
        "猜出1-100之间的随机数字，尽量用最少的次数！\n\n"
        "**🕹️ 可用命令:**\n"
        "• `/新游戏` - 开始新游戏\n"
        "• `/猜 数字` - 猜测数字 (例如: `/猜 50`)\n"
        "• `/提示` - 获取提示\n"
        "• `/结束` - 结束当前游戏\n"
        "• `/排行榜` - 查看排行榜\n"
        "• `/猜数字` - 显示帮助\n\n"
        "**💡 游戏技巧:**\n"
        "• 使用二分法策略\n"
        "• 注意每次猜测的反馈\n"
        "• 合理使用提示功能",
        Theme.INFO,
    ))


# ------------------------------------------------------------------ 内部工具
async def _send_guess_result(msg: Message, result: dict, game: GameSession, *, is_first_guess: bool) -> None:
    emoji = "🎯" if is_first_guess else "🔄"
    card = Card(
        Module.Section(kmd_text(
            f"{emoji} **猜测结果**\n"
            f"{result['message']}\n"
            f"📊 尝试次数: {game.attempts}\n"
            f"📝 历史猜测: {', '.join(map(str, game.guess_history[-5:]))}"
        )),
        Module.Context(kmd_text("💡 使用 `/提示` 获取提示")),
        theme=Theme.INFO,
    )
    await _say(msg, card)


async def _send_victory_message(msg: Message, game: GameSession, time_taken: float) -> None:
    if game.attempts <= 5:
        rating = "🎖️ 天才！"
    elif game.attempts <= 10:
        rating = "🏅 很棒！"
    elif game.attempts <= 15:
        rating = "🥉 不错！"
    else:
        rating = "📝 继续努力！"

    await _say(msg, titled_card(
        "🎉 恭喜获胜！",
        f"👑 **胜利者:** {game.player_name}\n"
        f"✅ **正确答案:** {game.target_number}\n"
        f"📊 **尝试次数:** {game.attempts}次\n"
        f"⏱️ **用时:** {time_taken:.1f}秒\n"
        f"🏆 **评价:** {rating}\n\n"
        f"使用 `/新游戏` 再玩一次！",
        Theme.SUCCESS,
    ))


# ------------------------------------------------------------------ 装配
def setup(ctx) -> None:
    bot = ctx.bot

    bot.command(name="猜", prefixes=["/"])(guarded("处理 /猜 命令时出错", "处理猜测命令时出现错误")(cmd_guess))
    bot.command(name="新游戏", prefixes=["/"])(guarded("处理 /新游戏 命令时出错", "开始新游戏时出现错误")(cmd_new_game))
    bot.command(name="提示", prefixes=["/"])(guarded("处理 /提示 命令时出错", "获取提示时出现错误")(cmd_hint))
    bot.command(name="结束", prefixes=["/"])(guarded("处理 /结束 命令时出错", "结束游戏时出现错误")(cmd_end_game))
    bot.command(name="排行榜", prefixes=["/"])(guarded("处理 /排行榜 命令时出错", "显示排行榜时出现错误")(cmd_leaderboard))
    bot.command(name="猜数字", prefixes=["/"])(guarded("处理 /猜数字 命令时出错", "显示猜数字帮助时出现错误")(cmd_help))

    ctx.help.add("猜数字", [
        "• `/猜数字` - 查看猜数字玩法与全部命令",
        "• `/新游戏`、`/猜 50`、`/提示`、`/结束`、`/排行榜`",
    ])
