# -*- coding: utf-8 -*-
"""网页控制台：本机网页查看机器人状态、日志，并做语音/发消息/重启等操作。

用法（正常不用管，``main.py`` 会自动拉起）::

    .venv\\Scripts\\python.exe main.py
    # 浏览器打开 http://127.0.0.1:8720/
"""
from .server import ConsoleServer, start_console

__all__ = ["ConsoleServer", "start_console"]
