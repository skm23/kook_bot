# -*- coding: utf-8 -*-
"""骗子酒馆（``/创建游戏``、``/加入游戏``、``/开始游戏``、``/质疑`` + 私信出牌）。

来源：原 ``main.py`` 的 700~1481 行 + ``func/Ch_Tavern.py``。

隔离/内存上的改动：
* 原来对局状态在 ``main.py`` 的全局 ``games`` 字典、轮盘概率在 ``func`` 的另一个全局
  ``roulette_state``，两边用 ``f"{channel_id}:{player_id}"`` 字符串拼 key 关联，
  对局结束后要按前缀去扫那个全局字典做清理——典型的"没隔离 + 漏清理"。
  现在轮盘概率直接挂在 :class:`TavernTable` 上，对局删掉时一起回收。
* 对局多了会残留（玩家建了房间不说话就跑），加 ``_prune_stale()``：
  新建房间时顺手清掉等待超 2 小时、进行中超 6 小时的对局。
* 私信出牌监听只在私信频道生效（原实现对所有频道的每条消息都会跑一遍）。
"""
import random
import time
from typing import Dict, List, Optional

from khl import Message, PrivateMessage
from loguru import logger

from core.ui import Theme, guarded, reply, section_card

# 卡片底部按钮：点一下等于发对应命令（具体路由见 core/buttons.py）
BUTTONS = (
    ("🎭 创建对局", "/创建游戏"),
    ("🙋 加入对局", "/加入游戏"),
    ("▶️ 开始", "/开始游戏"),
    ("🤨 质疑", "/质疑"),
    ("📖 规则", "/骗子酒馆"),
)


async def _say(msg, content, **kwargs):
    """本模块统一的回复出口：自动带上按钮，且**对全频道可见**（多人对局，所有人都要看）。"""
    kwargs.setdefault("temp", False)
    return await reply(
        msg, content, buttons=BUTTONS, **kwargs
    )

# 一副牌：A/K/Q 各 6 张 + 大小王 2 张
CARDS = ["A", "K", "Q"] * 6 + ["JOKER"] * 2
HAND_SIZE = 5
MIN_PLAYERS = 2
CHAMBER_SIZE = 6

# 僵尸对局清理阈值（秒）
WAITING_TTL = 2 * 3600
PLAYING_TTL = 6 * 3600


class TavernTable:
    """一局骗子酒馆的全部状态。"""

    def __init__(self, channel_id: str) -> None:
        self.channel_id = channel_id
        self.players: List[dict] = []
        self.status = "waiting"          # waiting / playing
        self.current_index = 0           # 当前轮到第几个玩家
        self.target_card: Optional[str] = None
        self.deck: List[str] = []
        self.discard_pile: List[str] = []
        self.last_declared: Optional[str] = None
        self.last_player: Optional[dict] = None
        self.roulette: Dict[str, int] = {}   # 玩家 id -> 轮盘概率分母（原 roulette_state）
        self.created_at = time.time()
        self.touched_at = time.time()

    # ---------------------------------------------------------------- 玩家
    def find_player(self, user_id: str) -> Optional[dict]:
        for player in self.players:
            if player["id"] == user_id:
                return player
        return None

    def add_player(self, user_id: str, name: str) -> dict:
        player = {
            "id": user_id,
            "name": name,
            "cards": [],
            "alive": True,
            "bullet_chamber": [True] + [False] * (CHAMBER_SIZE - 1),
            "chamber_position": random.randint(0, CHAMBER_SIZE - 1),
        }
        self.players.append(player)
        return player

    @property
    def current_player(self) -> Optional[dict]:
        if not self.players:
            return None
        return self.players[self.current_index % len(self.players)]

    def alive_players(self) -> List[dict]:
        return [p for p in self.players if p["alive"]]

    def next_turn(self) -> dict:
        self.current_index = (self.current_index + 1) % len(self.players)
        return self.players[self.current_index]

    # ---------------------------------------------------------------- 轮盘
    def roulette_denominator(self, player_id: str) -> int:
        """当前中弹概率的分母（越大越安全）。"""
        return self.roulette.setdefault(player_id, CHAMBER_SIZE)

    def roulette_survive(self, player_id: str) -> None:
        """幸存一次，下次中弹概率提高（分母 -1，最小 1）。"""
        self.roulette[player_id] = max(1, self.roulette.get(player_id, CHAMBER_SIZE) - 1)

    # ---------------------------------------------------------------- 发牌
    def reset_deck(self) -> None:
        self.deck = CARDS.copy()
        random.shuffle(self.deck)
        self.discard_pile.clear()
        self.last_declared = None
        self.last_player = None

    def deal(self, players: List[dict]) -> None:
        """给指定玩家发 5 张牌并重新装填弹仓。"""
        self.reset_deck()
        for player in players:
            player["cards"] = [self.deck.pop() for _ in range(min(HAND_SIZE, len(self.deck)))]
            player["bullet_chamber"] = [True] + [False] * (CHAMBER_SIZE - 1)
            player["chamber_position"] = random.randint(0, CHAMBER_SIZE - 1)


# 频道 id -> 对局（本模块私有，外部不可见）
_TABLES: Dict[str, TavernTable] = {}

# 装配期注入，运行期只读
_ctx = None


def _bot():
    return _ctx.bot


def _prune_stale() -> None:
    """清掉长时间没有任何动作的对局，防止 _TABLES 无限增长。"""
    now = time.time()
    stale = [
        cid for cid, table in _TABLES.items()
        if now - table.touched_at > (WAITING_TTL if table.status == "waiting" else PLAYING_TTL)
    ]
    for cid in stale:
        table = _TABLES.pop(cid, None)
        if table is not None:
            logger.info(f"[tavern] 清理僵尸对局 频道={cid} 状态={table.status}")


def _get_table(channel_id: str) -> Optional[TavernTable]:
    table = _TABLES.get(channel_id)
    if table is not None:
        table.touched_at = time.time()
    return table


# ------------------------------------------------------------------ 命令
async def cmd_create_game(msg: Message, *args):
    """创建游戏房间。"""
    channel_id = msg.ctx.channel.id

    _prune_stale()   # 建新房前顺手清理死房

    if channel_id in _TABLES:
        await _say(msg, section_card("当前频道已经有一个游戏正在进行中！", Theme.DANGER))
        return

    _TABLES[channel_id] = TavernTable(channel_id)
    await _say(msg, section_card("游戏已创建！请玩家们输入 `/加入游戏` 加入游戏。", Theme.SUCCESS))


async def cmd_join_game(msg: Message, *args):
    """加入本频道的游戏。"""
    channel_id = msg.ctx.channel.id
    user_id = msg.author.id
    user_name = msg.author.nickname or msg.author.username

    table = _get_table(channel_id)
    if table is None:
        await _say(msg, section_card(
            "当前频道没有正在进行的游戏，请先创建游戏！\n输入 `/创建游戏` 以创建游戏",
            Theme.DANGER), temp=True)
        return

    if table.status != "waiting":
        await _say(msg, section_card("游戏已经开始，无法加入！", Theme.DANGER), temp=True)
        return

    if table.find_player(user_id):
        await _say(msg, section_card(
            f"{user_name} 已经在游戏房间中了！\n请等待游戏开始", Theme.SECONDARY), temp=True)
        return

    table.add_player(user_id, user_name)
    await _say(msg, section_card(
        f"{user_name} 已加入游戏！当前玩家数量：{len(table.players)}\n请等待房主开始游戏",
        Theme.SUCCESS,
    ))


async def cmd_begin_game(msg: Message, *args):
    """开始游戏（至少 2 人）。"""
    channel_id = msg.ctx.channel.id

    table = _get_table(channel_id)
    if table is None:
        await _say(msg, section_card(
            "当前频道没有正在进行的游戏，请先创建游戏！请输入 `/创建游戏` 以创建游戏",
            Theme.DANGER,
        ))
        return

    if table.status != "waiting":
        await _say(msg, section_card("游戏已经开始！\n请等待下一场游戏的开始", Theme.DANGER), temp=True)
        return

    if len(table.players) < MIN_PLAYERS:
        await _say(msg, section_card(
            f"至少需要{MIN_PLAYERS}名玩家才能开始游戏！当前只有{len(table.players)}名玩家。",
            Theme.WARNING,
        ))
        return

    table.status = "playing"
    table.target_card = random.choice(["A", "K", "Q"])
    table.deal(table.players)
    table.current_index = 0

    # 私信发手牌
    for player in table.players:
        try:
            user = await _bot().client.fetch_user(player["id"])
            await user.send(section_card(
                f"你的手牌是: {', '.join(player['cards'])}\n"
                f"目标牌是: {table.target_card}\n"
                f'发送 "状态" 可以随时查看游戏状态。\n'
                f"出牌格式：出牌 牌名 声明数量（例如：出牌 A 3）",
                Theme.INFO,
            ))
        except Exception:
            await _say(msg, section_card(
                f"无法向 {player['name']} 发送私信，请检查隐私设置。", Theme.WARNING))

    first_player = table.current_player
    player_names = ", ".join(p["name"] for p in table.players)
    await _say(msg, section_card(
        f"游戏开始！\n"
        f"玩家: {player_names}\n"
        f"目标牌: {table.target_card}\n"
        f"请{first_player['name']}前往 bot 私信出牌!",
        Theme.SECONDARY,
    ))


async def cmd_challenge(msg: Message, *args):
    """质疑上家是否说谎，失败方进俄罗斯轮盘。"""
    channel_id = msg.ctx.channel.id
    user_id = msg.author.id

    table = _get_table(channel_id)
    if table is None:
        await _say(msg, section_card("当前频道没有正在进行的游戏！", Theme.DANGER))
        return

    if table.status != "playing":
        await _say(msg, section_card("游戏尚未开始！请等待房主开始游戏", Theme.DANGER))
        return

    current_player = table.current_player
    if current_player["id"] != user_id:
        await _say(msg, section_card(f"你不能质疑，还没轮到你！\n请轮到你再质疑", Theme.DANGER))
        return

    if not table.last_declared or not table.last_player:
        await _say(msg, section_card("还没有人出牌，无法质疑！\n请耐心等待", Theme.DANGER))
        return

    last_player = table.last_player
    last_declared = table.last_declared
    table.discard_pile = []
    table.last_declared = None
    table.last_player = None

    # 声明的牌既不是目标牌也不是王 → 说谎
    is_lying = last_declared != table.target_card and last_declared != "JOKER"

    if is_lying:
        roulette_player = last_player
        result_msg = f"{last_player['name']}被揭穿说谎，进行俄罗斯轮盘...\n"
    else:
        roulette_player = current_player
        result_msg = f"{current_player['name']}质疑错误，进行俄罗斯轮盘...\n"

    denominator = table.roulette_denominator(roulette_player["id"])
    if random.random() < 1.0 / denominator:
        roulette_player["alive"] = False
        result_msg += f"Bang! {roulette_player['name']}被淘汰了！"
        theme = Theme.DANGER

        alive = table.alive_players()
        if len(alive) <= 1:
            await _handle_game_end(channel_id, msg, table, alive)
            return
    else:
        table.roulette_survive(roulette_player["id"])
        result_msg += f"Click! {roulette_player['name']}幸存下来！"
        theme = Theme.SUCCESS

    await _say(msg, section_card(result_msg, theme))
    await _deal_cards(msg, table)


async def on_private_play(msg: Message):
    """私信出牌 / 查看状态。

    只在私信里响应：原来挂在全局 ``on_message`` 上，公屏每条消息也要走一遍这套判断。
    """
    if not isinstance(msg, PrivateMessage):
        return

    content = (msg.content or "").strip()
    if not content.startswith(("出牌", "状态", "status")):
        return

    if content in ("状态", "status"):
        await _send_status(msg)
        return

    parts = content.split()
    if len(parts) != 3:
        await _say(msg, section_card(
            '出牌指令格式错误！请使用"出牌 牌名 声明数量"的格式。\n'
            "例如：出牌 A 3\n"
            '发送"状态"可以查看当前游戏状态。',
            Theme.DANGER,
        ))
        return

    card = parts[1]
    try:
        int(parts[2])   # 声明数量必须是数字（游戏逻辑本身不校验数量）
    except ValueError:
        await _say(msg, section_card("声明数量必须是数字！", Theme.DANGER))
        return

    user_id = msg.author.id
    table = None
    for candidate in _TABLES.values():
        if candidate.find_player(user_id):
            table = candidate
            break

    if table is None:
        await _say(msg, section_card("你没有参与任何正在进行的游戏！", Theme.DANGER))
        return

    if table.status != "playing":
        await _say(msg, section_card("游戏尚未开始！请等待房主开始游戏", Theme.DANGER))
        return

    current_player = table.current_player
    if current_player["id"] != user_id:
        await _warn_not_your_turn(table, msg)
        await _say(msg, section_card("还没轮到你出牌！请等待你的回合。", Theme.DANGER))
        return

    if not current_player["cards"]:
        await _say(msg, section_card("你已经没有牌了！", Theme.DANGER))
        return

    if card not in current_player["cards"] and card != "JOKER":
        await _say(msg, section_card("你没有这张牌！", Theme.DANGER))
        return

    if card in current_player["cards"]:
        current_player["cards"].remove(card)
    elif card == "JOKER" and "JOKER" in current_player["cards"]:
        current_player["cards"].remove("JOKER")

    table.discard_pile.append(card)
    table.last_declared = card
    table.last_player = current_player
    table.touched_at = time.time()

    next_player = table.next_turn()

    # 公屏只公布"谁出了牌"，不暴露牌面
    try:
        channel = await _bot().client.fetch_public_channel(table.channel_id)
        await channel.send(section_card(
            f"{current_player['name']}已出牌！\n轮到{next_player['name']}出牌或质疑！",
            Theme.SUCCESS,
        ))
    except Exception as exc:
        logger.debug(f"[tavern] 公屏出牌提示发送失败: {exc}")

    await _say(msg, section_card(
        '你已出牌！\n发送"状态"可以查看当前游戏状态。', Theme.SUCCESS))


# ------------------------------------------------------------------ 内部
async def _warn_not_your_turn(table: TavernTable, msg: Message) -> None:
    """非当前玩家出牌时在公屏提醒一句。"""
    try:
        channel = await _bot().client.fetch_public_channel(table.channel_id)
        await channel.send(section_card(
            f"警告：{msg.author.nickname or msg.author.username}尝试在非其回合时出牌！",
            Theme.DANGER,
        ))
    except Exception as exc:
        logger.debug(f"[tavern] 越权出牌提醒发送失败: {exc}")


async def _send_status(msg: Message) -> None:
    """私信发当前状态。"""
    user_id = msg.author.id
    table = None
    player = None
    for candidate in _TABLES.values():
        player = candidate.find_player(user_id)
        if player:
            table = candidate
            break

    if table is None:
        await _say(msg, section_card("你没有参与任何正在进行的游戏！", Theme.DANGER))
        return

    if table.status != "playing":
        await _say(msg, section_card("游戏尚未开始！请等待房主开始游戏", Theme.DANGER))
        return

    current_player = table.current_player
    alive = table.alive_players()
    await msg.reply(
        f"游戏状态：\n"
        f"目标牌：{table.target_card}\n"
        f"当前回合：{current_player['name']}\n"
        f"你的手牌：{', '.join(player['cards'])}\n"
        f"存活玩家：{', '.join(p['name'] for p in alive)}"
    )


async def _handle_game_end(channel_id: str, msg: Message, table: TavernTable, alive: List[dict]) -> None:
    """结束对局：公布结果 → 私信通知 → 删除对局（轮盘状态随之释放）。"""
    winner = alive[0] if alive else None

    if winner:
        await _say(msg, section_card(f"游戏结束！{winner['name']}获胜！\n", Theme.SUCCESS))
    else:
        await _say(msg, section_card("游戏结束！所有玩家都被淘汰！", Theme.INFO))

    await _notify_result(table, winner)
    _TABLES.pop(channel_id, None)


async def _notify_result(table: TavernTable, winner: Optional[dict]) -> None:
    """私信把结果发给每个参与者。"""
    if winner:
        content = f"游戏结束！{winner['name']}获胜！\n感谢参与游戏。"
    else:
        content = "游戏结束！所有玩家都被淘汰！\n感谢参与游戏。"

    for player in table.players:
        try:
            user = await _bot().client.fetch_user(player["id"])
            await user.send(content)
        except Exception:
            pass    # 对方关了私信：忽略


async def _deal_cards(msg: Message, table: TavernTable) -> None:
    """质疑结束后重新发牌。"""
    alive = table.alive_players()
    table.deal(alive)

    for player in alive:
        try:
            user = await _bot().client.fetch_user(player["id"])
            await user.send(section_card(
                f"重新发牌完成！你的新牌是: {', '.join(player['cards'])}\n"
                f"目标牌是: {table.target_card}\n"
                f'发送"状态"可以随时查看游戏状态。\n'
                f"出牌格式：出牌 牌名 声明数量（例如：出牌 A 3）",
                Theme.SUCCESS,
            ))
        except Exception:
            await _say(msg, section_card(
                f"无法向 {player['name']} 发送私信，请检查隐私设置。", Theme.WARNING))

    # 当前玩家已被淘汰 → 轮到第一个存活玩家
    if not table.current_player["alive"] and alive:
        table.current_index = table.players.index(alive[0])

    next_player = table.current_player
    await _say(msg, section_card(f"重新发牌完成！请{next_player['name']}出牌！", Theme.SUCCESS))


async def cmd_help(msg: Message, *args):
    """骗子酒馆帮助。"""
    await _say(msg, section_card(
        f"骗子酒馆游戏帮助：\n"
        f"`/创建游戏` - 创建新的游戏房间\n"
        f"`/加入游戏` - 加入当前频道的游戏\n"
        f"`/开始游戏` - 开始游戏（至少需要2名玩家）\n"
        f"`/质疑` - 质疑上家是否说谎\n\n"
        f"私信指令（在私信中使用）：\n"
        f"出牌 <牌名> <声明数量> - 出牌（例如：出牌 A 3）\n"
        f"状态 - 查看当前游戏状态\n\n"
        f"游戏规则：\n"
        f"1. 游戏使用20张牌：A、K、Q各6张，大小王2张\n"
        f"2. 每位玩家初始获得5张牌\n"
        f"3. 每轮指定一种牌为目标牌（如A）\n"
        f"4. 玩家轮流出牌并声明牌的数量\n"
        f"5. 其他玩家可以质疑前一位玩家是否说谎\n"
        f"6. 被质疑的玩家进行俄罗斯轮盘，失败者被淘汰\n"
        f"7. 最后存活的玩家获胜\n\n"
        f"特殊规则：\n"
        f"- 大小王可以当作任意牌使用\n"
        f"- 质疑错误也需要进行俄罗斯轮盘\n"
        f"- 游戏过程中会通过私信发送状态更新和结果通知",
        Theme.INFO,
    ))


def setup(ctx) -> None:
    global _ctx
    _ctx = ctx
    bot = ctx.bot

    bot.command(name="创建游戏", prefixes=["/"])(guarded("处理 /创建游戏 命令时出错", "创建游戏时出现错误")(cmd_create_game))
    bot.command(name="加入游戏", prefixes=["/"])(guarded("处理 /加入游戏 命令时出错", "加入游戏时出现错误")(cmd_join_game))
    bot.command(name="开始游戏", prefixes=["/"])(guarded("处理 /开始游戏 命令时出错", "开始游戏时出现错误")(cmd_begin_game))
    bot.command(name="质疑", prefixes=["/"])(guarded("处理 /质疑 命令时出错", "质疑时出现错误")(cmd_challenge))
    bot.command(name="骗子酒馆", prefixes=["/"])(guarded("处理 /骗子酒馆 命令时出错", "显示骗子酒馆帮助时出现错误")(cmd_help))

    # 私信出牌（挂在消息总线上，但内部只处理私信）
    bot.on_message()(on_private_play)

    ctx.help.add("骗子酒馆", [
        "• `/骗子酒馆` - 查看规则与全部命令",
        "• `/创建游戏`、`/加入游戏`、`/开始游戏`、`/质疑`",
        "• 私信 bot 输入 `出牌 A 3` / `状态`",
    ])
