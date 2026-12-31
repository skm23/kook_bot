# -*- coding: utf-8 -*-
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
