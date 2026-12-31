# -*- coding: utf-8 -*-
"""功能模块拿到的依赖包（跨模块唯一接口）。

约定：``features/`` 下的模块只允许 import ``core`` 和标准库，
不允许 import 其它 ``features`` 模块；需要共享的东西一律通过本 Context 传递。
这样删掉/替换任何一个功能模块都不会牵连别的模块。
"""
from dataclasses import dataclass, field
from typing import Any, Dict

from .config import Settings
from .help import HelpCenter


@dataclass
class Context:
    """机器人实例 + 配置 + 帮助中心 + 供外部（网页控制台等）读取的服务槽。

    ``services`` 是"功能自己登记、外部按名字取"的约定：
    功能模块 ``setup`` 时把需要被外部调用的对象放进来（例如语音会话
    ``ctx.services["voice"] = session``），网页控制台这类外部组件按名字取用，
    双方都不用 import 对方，功能模块之间也仍然互不依赖。
    """

    bot: Any
    settings: Settings
    help: HelpCenter
    services: Dict[str, Any] = field(default_factory=dict)
    _me_id: str = field(default="", init=False, repr=False)

    async def me_id(self) -> str:
        """机器人自己的 user id。

        懒取一次后缓存：原来 main1.py 每次都要打一次 ``/user/me``，
        @ 彩蛋里也是把 id 硬编码在代码里。
        """
        if not self._me_id:
            me = await self.bot.client.fetch_me()
            self._me_id = getattr(me, "id", "") or ""
        return self._me_id

    def is_admin(self, user_id: str) -> bool:
        """是否管理员（配置里没写任何人时一律不是）。"""
        return bool(self.settings.admin_ids) and user_id in self.settings.admin_ids
