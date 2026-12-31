# -*- coding: utf-8 -*-
"""卡片/消息构造与统一的错误回复。

原来这套 ``Card(Module.Section(Element.Text(..., type=KMD)))`` 在每个命令里各抄一遍
（main.py 里有 40+ 处），错误处理也写了两份 ``send_error_message``（后者覆盖前者）。
集中到这里之后，功能模块只描述"要说什么"，不再重复卡片样板。
"""
import functools
import math
from typing import Any, Iterable, List, Optional, Tuple, Union

from khl import Message, PublicMessage
from khl.card import Card, CardMessage, Element, Module, Types
from loguru import logger

KMD = Types.Text.KMD
Theme = Types.Theme

# KOOK 实测：一行 action-group 最多 4 个按钮，第 5 个就会整张卡片被拒
# （``40000 卡片消息json没有通过验证或者不存在``）。
# 超过 4 个时自动拆成多行，一张卡片最多两行。
MAX_BUTTONS_PER_ROW = 4
MAX_BUTTON_ROWS = 2

ButtonSpec = Iterable[Tuple[str, str]]   # [(按钮文字, 命令), ...]


def kmd_text(content: str) -> Element.Text:
    """kmarkdown 文本元素。"""
    return Element.Text(content, type=KMD)


def section_card(content: str, theme: Any = None) -> Card:
    """一张只有一个 section 的卡片（最常用的形态）。"""
    return Card(Module.Section(kmd_text(content)), theme=theme)


def titled_card(title: str, content: str, theme: Any = None, context: str = "") -> Card:
    """标题 + 正文（+ 底部小字）的卡片。"""
    modules = [Module.Header(title), Module.Section(kmd_text(content))]
    if context:
        modules.append(Module.Context(kmd_text(context)))
    return Card(*modules, theme=theme)


def to_content(content: Union[str, Card, CardMessage, None]):
    """把 Card / Card 列表统一成 khl 能直接发的形态。"""
    if isinstance(content, Card):
        return CardMessage(content)
    if isinstance(content, CardMessage):
        return content
    if isinstance(content, (list, tuple)) and content and all(isinstance(c, Card) for c in content):
        return CardMessage(*content)
    return "" if content is None else content


def button(label: str, command: str) -> Element.Button:
    """一个"点了就等于发这条命令"的按钮。"""
    return Element.Button(label, command, click=Types.Click.RETURN_VAL)


def action_rows(spec: Optional[ButtonSpec]) -> List[Module.ActionGroup]:
    """把 ``[(文字, 命令), ...]`` 变成若干行按钮（每行最多 4 个、最多 2 行）。

    多于 4 个时按行数均分，避免出现 "4 + 1" 这种一行挤满一行只剩一个的难看布局。
    """
    items = [(label, command) for label, command in (spec or []) if label and command]
    if not items:
        return []

    rows = max(1, math.ceil(len(items) / MAX_BUTTONS_PER_ROW))
    if rows > MAX_BUTTON_ROWS:      # 按钮太多就只留前两行能放下的数量
        items = items[:MAX_BUTTONS_PER_ROW * MAX_BUTTON_ROWS]
        rows = MAX_BUTTON_ROWS
    per_row = math.ceil(len(items) / rows)

    return [
        Module.ActionGroup(*[button(label, command) for label, command in items[i:i + per_row]])
        for i in range(0, len(items), per_row)
    ]


def action_row(spec: Optional[ButtonSpec]) -> Optional[Module.ActionGroup]:
    """只取第一行按钮（保留旧接口，新代码用 :func:`action_rows`）。"""
    rows = action_rows(spec)
    return rows[0] if rows else None


def with_buttons(content, buttons: Optional[ButtonSpec]):
    """在卡片末尾追加按钮行；纯文本内容会被包成一张单 section 卡片。"""
    rows = action_rows(buttons)
    if not rows:
        return content
    if isinstance(content, Card):
        return Card(*content._modules, *rows, theme=content.theme)
    if isinstance(content, CardMessage):
        cards = list(content)
        if not cards or not isinstance(cards[-1], Card):
            return content
        last = cards[-1]
        return CardMessage(*cards[:-1], Card(*last._modules, *rows, theme=last.theme))
    if isinstance(content, str):
        return Card(Module.Section(kmd_text(content)), *rows)
    return content


async def reply(msg: Message, content, *, temp: bool = True, buttons: Optional[ButtonSpec] = None) -> None:
    """统一回复入口：str / Card / Card 列表都能直接传。

    ``temp=True``（默认）表示"仅发指令的人可见"——KOOK 的临时消息。
    khl 的 ``PublicMessage.reply(is_temp=True)`` 会把 ``temp_target_id`` 自动填成
    ``author_id``；注意不要自己传 ``temp_target_id=``，那个值会被 reply() 内部的
    默认空串覆盖掉（实测传了等于没传，消息照样是公开的）。
    只有确实需要全频道看到的功能（猜数字、分组统计、骗子酒馆、进/出语音通知）
    才在模块里显式 ``temp=False``。

    ``buttons`` 传 ``[(按钮文字, 命令), ...]``，会挂到卡片末尾（详见 ``core.buttons``）。

    带引用回复（khl 默认 ``use_quote=True``）时，如果被引用的消息已被删除、
    或机器人无权引用，KOOK 会直接回 ``40000 引用不存在或者你没有权限操作``，
    整条回复就发不出去了。这里按"临时+引用 → 临时不带引用 → 普通 → 普通不带引用"
    逐级降级，任何一种发成功就结束。
    """
    payload = to_content(with_buttons(content, buttons))
    is_public = isinstance(msg, PublicMessage)

    attempts = []
    if temp and is_public:                      # 公会频道才支持临时消息
        attempts.append({"is_temp": True})
        attempts.append({"is_temp": True, "use_quote": False})
    attempts.append({})
    attempts.append({"use_quote": False})

    last_exc = None
    for kwargs in attempts:
        try:
            await msg.reply(payload, **kwargs)
            return
        except Exception as exc:
            last_exc = exc
            logger.debug(f"[ui] 发送失败（{kwargs or '普通消息'}）: {exc}，换下一种方式重试")
    raise last_exc


async def reply_error(msg: Message, error_text: str) -> None:
    """统一的系统错误卡片（文案与原实现保持一致）。"""
    await reply(msg, section_card(f"⚠️ **系统错误**\n{error_text}，请稍后重试。", Theme.WARNING))


def guarded(log_text: str, user_text: str = "命令执行出现错误"):
    """命令级异常兜底：记日志 + 回一张统一的错误卡片。

    用 ``functools.wraps`` 保留原签名——khl 是通过 ``inspect.signature`` 决定哪些参数
    由框架注入（Message）、哪些从命令行解析，包装后照样能拿到 ``(msg, *args)``。
    """

    def decorator(func):
        @functools.wraps(func)
        async def wrapper(msg: Message, *args, **kwargs):
            try:
                return await func(msg, *args, **kwargs)
            except Exception as exc:
                # 带上完整 traceback：只打一句异常信息几乎无法定位是哪个接口返回了怪结构
                logger.opt(exception=True).warning(f"{log_text}: {type(exc).__name__}: {exc}")
                try:
                    await reply_error(msg, user_text)
                except Exception as inner:
                    logger.warning(f"{log_text}（错误提示也发送失败）: {inner}")

        return wrapper

    return decorator
