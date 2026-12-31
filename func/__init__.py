# -*- coding: utf-8 -*-
"""本地调试工具包。

业务功能已经全部迁到 ``features/``，这里只保留与机器人业务无关的桌面小工具。

``tkinter`` 改成按需导入：原来 ``from func import GUIConsole`` 会在机器人启动时就加载
Tcl/Tk（十来个 MB 常驻内存），而机器人本身根本用不到它。
"""
from typing import TYPE_CHECKING

__all__ = ["GUIConsole"]

if TYPE_CHECKING:      # 仅供类型检查/IDE 补全，运行时不导入
    from .gui_console import GUIConsole


def __getattr__(name: str):
    """真正的懒加载入口（PEP 562）。"""
    if name == "GUIConsole":
        from .gui_console import GUIConsole as _cls
        return _cls
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
