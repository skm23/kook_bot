# -*- coding: utf-8 -*-
import re

from khl import Message
from loguru import logger

_COMMAND_PREFIXES = ("/", "!", ".", "@")
_RE_COMMAND = re.compile(r"^[/!.](\w+)")


def install_command_log(bot) -> None:
    """注册命令审计监听。"""

    @bot.on_message()
    async def log_command_usage(msg: Message):
        content = msg.content
        if not isinstance(content, str):
            return
        content = content.strip()
        if not content or content[0] not in _COMMAND_PREFIXES:
            return

        try:
            if content == "/help":
                # /help 属于别的机器人，只记录不处理
                logger.info(f"📝 用户 {msg.author.username} 执行了其他 bot 的 help 命令")
                return
            if content == "！help":
                logger.info(f"📝 用户 {msg.author.username} 执行了 help 命令")
                return

            match = _RE_COMMAND.match(content)
            name = match.group(1).lower() if match else content[0]
            logger.info(f"📝 用户 {msg.author.username}({msg.author_id}) 执行了 {name} 命令")
        except Exception as exc:
            logger.debug(f"[audit] 记录命令失败: {exc}")
