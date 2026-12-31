# -*- coding: utf-8 -*-
"""命令使用审计日志（原 main.py 的 ``handle_all_messages``）。

原实现有两个问题：
* 正则没匹配上时 ``command`` 变量未定义，随后 ``logger.info`` 里引用它会抛 ``NameError``；
* 对**每条**消息都先拼日志字符串再判断，属于白跑的开销。

这里改成先做"首字符是否命令前缀"的快判，命中才解析、才记日志。
"""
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
