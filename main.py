#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import asyncio

from loguru import logger

import features
import webconsole
from core.audit import install_command_log
from core.buttons import install_button_router
from core.config import load_settings
from core.context import Context
from core.help import HelpCenter
from core.logging import setup_logging


async def verify_token(bot) -> bool:
    """验证 token 是否可用，并顺便确认网关要用的 HTTP 通道是通的。"""
    try:
        me = await bot.client.fetch_me(force_update=True)
        who = getattr(me, "username", "") or getattr(me, "nickname", "") or me.id
        logger.success(f"Token 有效，机器人身份：{who}（id={me.id}）")
    except Exception as exc:
        logger.error(f"Token 校验失败: {type(exc).__name__}: {exc}")
        return False

    try:
        data = await bot.client.gate.request("GET", "guild/list")
        items = data.get("items", []) if isinstance(data, dict) else []
        logger.info(f"机器人所在服务器：{len(items)} 个")
        if not items:
            logger.warning("机器人还没有加入任何服务器，请先在 KOOK 里把它邀请进服务器")
    except Exception as exc:
        logger.warning(f"服务器列表读取失败（不影响启动）: {exc}")
    return True


def build_context(settings):
    """建 Bot 并装配全部功能，返回可用的 :class:`Context`。"""
    from khl import Bot

    bot = Bot(token=settings.token)
    ctx = Context(bot=bot, settings=settings, help=HelpCenter())

    install_command_log(bot)
    install_button_router(ctx)
    installed = features.install_all(ctx)
    # 登记给网页控制台看（功能清单不需要反向 import features）
    ctx.services["features"] = installed
    logger.info(f"已装配 {len(installed)}/{len(features.FEATURES)} 个功能：{', '.join(installed)}")
    return ctx


async def run(settings) -> int:
    ctx = build_context(settings)
    bot = ctx.bot

    if not await verify_token(bot):
        logger.error("Token 不可用，已停止启动。请检查 config/.env 里的 BOT_TOKEN")
        return 1

    # 网页控制台先起来：这样连网关的过程、失败原因都能在网页里看到
    console = await webconsole.start_console(ctx)

    logger.success("🎉 启动机器人，正在连接 KOOK 网关...")
    try:
        await bot.start()
    except Exception as exc:
        logger.error(f"网关连接失败: {type(exc).__name__}: {exc}")
        return 1
    else:
        logger.warning("网关连接已断开（bot.start() 返回）")
    finally:
        await features.shutdown_all(ctx)
        if console is not None:
            await console.stop()
    return 0


def main() -> int:
    settings = load_settings()
    setup_logging(settings)

    for note in settings.notes:
        logger.info(f"[配置] {note}")
    if settings.env_file:
        logger.debug(f"[配置] .env = {settings.env_file}")
    if settings.setting_file:
        logger.debug(f"[配置] setting.json = {settings.setting_file}")

    if not settings.token:
        logger.error("未配置 BOT_TOKEN，请在 config/.env（或 config1/.env）里填写")
        return 1

    try:
        return asyncio.run(run(settings))
    except KeyboardInterrupt:
        logger.success("🛑 机器人已手动停止")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
