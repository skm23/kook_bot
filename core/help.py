# -*- coding: utf-8 -*-
"""帮助中心。

原 ``!help`` 命令把所有功能的手册硬写在 main.py 里，加一个功能就要回来改这段文案，
属于典型的"没隔离"。现在每个功能在 setup 时通过 ``ctx.help.add(...)`` 登记自己的条目，
``features/help.py`` 只负责渲染。
"""
from typing import List, Sequence, Tuple


class HelpCenter:
    """按功能分组的帮助条目集合。"""

    def __init__(self) -> None:
        self._sections: List[Tuple[str, List[str], bool]] = []

    def add(self, title: str, lines: Sequence[str], *, admin_only: bool = False) -> None:
        """登记一个帮助分组。

        :param title: 分组标题，如"猜数字"
        :param lines: 该分组下的命令说明（每条一行，已是 markdown 文本）
        :param admin_only: 仅管理员可见
        """
        self._sections.append((title, list(lines), admin_only))

    def render(self, *, is_admin: bool = False) -> str:
        """渲染成一段 kmarkdown 文本。"""
        blocks: List[str] = ["** 可用命令:**"]
        for title, lines, admin_only in self._sections:
            if admin_only and not is_admin:
                continue
            if not lines:
                continue
            blocks.append(f"\n**{title}**")
            blocks.extend(lines)
        return "\n".join(blocks)

    def __len__(self) -> int:
        return len(self._sections)
