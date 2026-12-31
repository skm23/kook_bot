# -*- coding: utf-8 -*-
"""分组统计（``/start``、``/j``、``/end n``、``/status``）。

来源：原 ``main.py`` 的 4 个命令 + ``func/group_man.py`` 的 ``GroupManager``。

注意：分组是**全服单场**统计（一次只开一场，跨频道共用），这是原有玩法，
没有按频道隔离；状态只在本模块内可见，外部拿不到也不该拿。
"""
import random
from typing import Dict, List

from khl import Message

from core.ui import Theme, guarded, reply, section_card, titled_card

# 卡片底部按钮：点一下等于发对应命令（具体路由见 core/buttons.py）
BUTTONS = (
    ("🚀 开始统计", "/start"),
    ("✋ 我也加入", "/j"),
    ("📋 查看名单", "/status"),
    ("✂️ 分 3 组", "/end 3"),
    ("❓ 玩法", "/分组"),
)


async def _say(msg, content, **kwargs):
    """本模块统一的回复出口：自动带上按钮，且**对全频道可见**（名单/分组要大家一起看）。"""
    kwargs.setdefault("temp", False)
    return await reply(
        msg, content, buttons=BUTTONS, **kwargs
    )


class GroupManager:
    """分组统计状态。"""

    def __init__(self) -> None:
        self.is_collecting = False
        self.participants: set[str] = set()      # 存用户 id
        self.user_names: Dict[str, str] = {}     # id -> 用户名

    def start_collection(self) -> None:
        self.is_collecting = True
        self.participants.clear()
        self.user_names.clear()

    def add_participant(self, user_id: str, username: str) -> None:
        if self.is_collecting:
            self.participants.add(user_id)
            self.user_names[user_id] = username

    def stop_collection(self) -> None:
        self.is_collecting = False

    def get_participant_count(self) -> int:
        return len(self.participants)

    def get_participant_names(self) -> List[str]:
        return [self.user_names[uid] for uid in self.participants]

    def generate_groups(self, group_count: int) -> List[List[str]]:
        """随机分成指定数量的组（前 remainder 组多一人）。"""
        if not self.participants:
            return []

        shuffled = list(self.participants)
        random.shuffle(shuffled)

        total = len(shuffled)
        base = total // group_count
        remainder = total % group_count

        groups: List[List[str]] = []
        start = 0
        for i in range(group_count):
            size = base + (1 if i < remainder else 0)
            end = start + size
            groups.append([self.user_names[uid] for uid in shuffled[start:end]])
            start = end
        return groups


_manager = GroupManager()


async def cmd_start(msg: Message, *args):
    """开始统计。"""
    if _manager.is_collecting:
        await _say(msg, section_card(
            "⚠️ **统计正在进行中**\n"
            "当前已有统计正在进行，请先使用 `/end n` 结束当前统计。"))
        return

    _manager.start_collection()
    await _say(msg, titled_card(
        "🎯 分组统计开始",
        "📋 **统计已开始**\n"
        "现在可以输入 `/j` 报名参加分组。\n"
        "当所有参与者报名完成后，使用 `/end n` 进行分组。\n\n"
        "**使用方法:**\n"
        "• 报名: `/j`\n"
        "• 结束统计: `/end 组数` (例如: `/end 3`)",
        Theme.SUCCESS,
        "💡 提示: 分组结果将随机分配",
    ))


async def cmd_join(msg: Message, *args):
    """报名参加分组。"""
    if not _manager.is_collecting:
        await _say(msg, section_card(
            "❌ **统计未开始**\n请先使用 `/start` 开始统计后再报名。", Theme.DANGER))
        return

    user_id = msg.author.id
    username = msg.author.username

    if user_id in _manager.participants:
        await _say(msg, section_card(
            f"ℹ️ **已经报名**\n{username}，你已经报名过了！", Theme.INFO))
        return

    _manager.add_participant(user_id, username)
    await _say(msg, section_card(
        f"✅ **报名成功**\n"
        f"👤 用户: {username}\n"
        f"📊 当前人数: {_manager.get_participant_count()} 人\n\n"
        f"感谢你的参与！",
        Theme.SUCCESS,
    ))


async def cmd_end(msg: Message, group_count: str, *args):
    """结束统计并按组数分组。"""
    if not _manager.is_collecting:
        await _say(msg, section_card(
            "❌ **统计未开始**\n请先使用 `/start` 开始统计。", Theme.DANGER))
        return

    try:
        n = int(group_count)
        if n <= 0:
            raise ValueError("组数必须大于0")
    except ValueError:
        await _say(msg, section_card(
            "❌ **参数错误**\n请输入有效的组数，例如: `/end 3`", Theme.DANGER))
        return

    total = _manager.get_participant_count()
    if total == 0:
        await _say(msg, section_card(
            "❌ **没有参与者**\n当前没有用户报名，无法进行分组。", Theme.DANGER))
        return

    if n > total:
        await _say(msg, section_card(
            f"❌ **组数过多**\n"
            f"当前有 {total} 人，但要求分成 {n} 组。\n"
            f"组数不能超过参与者数量。",
            Theme.DANGER,
        ))
        return

    groups = _manager.generate_groups(n)
    _manager.stop_collection()

    group_text = ""
    for i, group in enumerate(groups, 1):
        group_text += f"**第 {i} 组** ({len(group)}人):\n"
        group_text += ", ".join(group) + "\n\n"

    await _say(msg, titled_card(
        "🎉 分组完成",
        f"📊 **分组结果**\n"
        f"总人数: {total} 人\n"
        f"组数: {n} 组\n\n"
        f"{group_text}",
        Theme.SUCCESS,
        "🎲 分组结果随机生成，祝大家游戏愉快！",
    ))


async def cmd_status(msg: Message, *args):
    """查看当前统计状态。"""
    if not _manager.is_collecting:
        await _say(msg, section_card(
            "📊 **统计状态**\n当前没有进行中的统计。\n使用 `/start` 开始新的统计。", Theme.INFO))
        return

    names = _manager.get_participant_names()
    await _say(msg, section_card(
        f"📊 **统计进行中**\n"
        f"当前人数: {_manager.get_participant_count()} 人\n"
        f"参与者: {', '.join(names) if names else '暂无'}\n\n"
        f"使用 `/end n` 结束统计并分组。",
        Theme.INFO,
    ))


async def cmd_help(msg: Message, *args):
    """分组帮助。"""
    await _say(msg, titled_card(
        "🤖 分组统计机器人帮助",
        "**📋 功能说明:**\n"
        "这是一个分组统计机器人，用于随机分配参与者到指定数量的组。\n\n"
        "**🎯 使用方法:**\n"
        "• `/start` - 开始统计\n"
        "• `/j` - 报名参加分组\n"
        "• `/end n` - 结束统计并分成n组 (例如: `/end 3`)\n"
        "• `/status` - 查看当前统计状态\n"
        "• `/help` - 显示帮助信息\n\n"
        "**💡 示例:**\n"
        "1. 管理员: `/start`\n"
        "2. 用户A: `/j`\n"
        "3. 用户B: `/j`\n"
        "4. 管理员: `/end 2`",
        Theme.INFO,
        "🎲 分组结果完全随机，确保公平性",
    ))


def setup(ctx) -> None:
    bot = ctx.bot

    bot.command(name="start", prefixes=["/"])(guarded("处理 /start 命令时出错", "处理开始命令时出现错误")(cmd_start))
    bot.command(name="j", prefixes=["/"])(guarded("处理 /j 命令时出错", "处理报名命令时出现错误")(cmd_join))
    bot.command(name="end", prefixes=["/"])(guarded("处理 /end 命令时出错", "处理结束命令时出现错误")(cmd_end))
    bot.command(name="status", prefixes=["/"])(guarded("处理 /status 命令时出错", "处理状态命令时出现错误")(cmd_status))
    bot.command(name="分组", prefixes=["/"])(guarded("处理 /分组 命令时出错", "显示分组帮助时出现错误")(cmd_help))

    ctx.help.add("分组统计", [
        "• `/分组` - 查看分组玩法与全部命令",
        "• `/start`、`/j`、`/end 3`、`/status`",
    ])
