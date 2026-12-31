# -*- coding: utf-8 -*-
"""网页控制台的服务端（本地 HTTP）。

放在 ``webconsole/`` 而不是 ``features/`` 的原因：它不是一个 KOOK 功能
（没有命令、没有事件），而是一个进程级服务。功能模块的组织约定照旧，
两边靠 ``Context.services`` 对接：语音模块登记 ``ctx.services["voice"]``，
这里按名字取，谁都不用 import 对方。

安全模型（这个控制台能重启、关闭机器人，必须先想清楚谁能打开）：

1. 默认只监听 ``127.0.0.1``——只有本机能访问；
2. 一旦 ``WEB_HOST`` 改成非回环地址，就必须配 ``WEB_TOKEN``，否则**拒绝启动**；
3. 令牌由前端存在 localStorage，每次请求放在 ``X-Console-Token`` 头里，
   用 ``hmac.compare_digest`` 比较，不走明文相等判断；
4. 重启/关闭接口要求请求体带 ``{"confirm": true}``，避免手滑或跨站表单直接打到。

接口一览（全部返回 JSON，除首页三个静态文件）::

    GET  /                    控制台页面
    GET  /style.css /app.js   前端资源
    GET  /api/info            是否需要令牌（唯一免令牌接口）
    GET  /api/status          机器人/进程/语音/配置总览
    GET  /api/logs?after=N    增量拉日志
    GET  /api/guilds          服务器与频道（供下拉框）
    POST /api/message         往文字频道发消息
    POST /api/voice/join      加入语音频道
    POST /api/voice/leave     退出语音频道
    POST /api/voice/volume    调音量（绝对值或增量）
    POST /api/voice/speak     播报一段文字
    POST /api/ops/restart     重启机器人
    POST /api/ops/stop        关闭机器人
"""
import asyncio
import hmac
import json
import os
import platform
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from aiohttp import web
from khl import Message
from loguru import logger

from core.config import LOG_DIR
from core.runtime import PROCESS_STARTED_AT, go_offline, rss_mb, spawn_self, uptime_text

from .logs import LogBuffer

STATIC_DIR = Path(__file__).resolve().parent / "static"

# KOOK 频道类型：1 文字 / 2 语音 / 3 分组（分类）
CHANNEL_TYPES = {1: "文字", 2: "语音", 3: "分组"}
_GUILD_CACHE_TTL = 60          # 服务器列表缓存秒数
_CHANNEL_CACHE_TTL = 60        # 频道列表缓存秒数
_DELAY_BEFORE_EXIT = 0.8       # 先让 HTTP 响应写出去，再动进程


def _json(data: Any, status: int = 200) -> web.Response:
    """统一 JSON 响应（``ensure_ascii=False``，中文能直接在网页/日志里看）。"""
    return web.Response(
        text=json.dumps(data, ensure_ascii=False, default=str),
        status=status,
        content_type="application/json",
        charset="utf-8",
    )


@web.middleware
async def console_guard(request: web.Request, handler):
    """全局鉴权 + 统一异常出口。

    必须是模块级函数并带 ``@web.middleware``：aiohttp 3.x 靠
    ``__middleware_version__`` 区分新旧写法，写成实例方法会被当成"旧式中间件"，
    调用时就变成 ``(app, handler)`` 参数不匹配（报 ``Application has no attribute path``）。
    """
    server = request.app.get("console")
    if server is None:                      # 理论上不会发生，兜底走原 handler
        return await handler(request)
    return await server.guarded(request, handler)


class ConsoleServer:
    """一台 aiohttp 服务，把机器人内部状态暴露给本地网页。"""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.bot = ctx.bot
        self.cfg = ctx.settings.web
        self.logs = LogBuffer(self.cfg.log_lines, LOG_DIR / "kook_bot.log")

        self._runner: Optional[web.AppRunner] = None
        self._site: Optional[web.TCPSite] = None
        self._started_at = time.time()
        self._last_message_at = 0.0
        self._guilds: Dict[str, Any] = {"at": 0.0, "items": []}
        self._channels: Dict[str, Dict[str, Any]] = {}
        self._restarting = False

        self.app = web.Application(middlewares=[console_guard])
        self.app["console"] = self
        self._add_routes()

    # ------------------------------------------------------------ 启动/关闭
    async def start(self) -> None:
        if not self.cfg.loopback and not self.cfg.token:
            raise RuntimeError(
                f"WEB_HOST={self.cfg.host} 不是本机地址，但没有配置 WEB_TOKEN；"
                f"拒绝把无密码的控制台暴露到网络上"
            )

        self.logs.start()
        self._register_activity_hook()

        self._runner = web.AppRunner(self.app, access_log=None)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self.cfg.host, self.cfg.port)
        await self._site.start()

        host = "127.0.0.1" if self.cfg.host in ("0.0.0.0", "::") else self.cfg.host
        logger.success(
            f"🖥️ 网页控制台已启动：http://{host}:{self.cfg.port}/"
            + ("（需要访问令牌）" if self.cfg.token else "")
        )

    async def stop(self) -> None:
        if self._site is not None:
            try:
                await self._site.stop()
            except Exception as exc:
                logger.debug(f"[web] 停止监听失败（忽略）: {exc}")
            self._site = None
        if self._runner is not None:
            try:
                await self._runner.cleanup()
            except Exception as exc:
                logger.debug(f"[web] 清理 runner 失败（忽略）: {exc}")
            self._runner = None
        self.logs.stop()
        logger.info("[web] 网页控制台已关闭")

    def _register_activity_hook(self) -> None:
        """顺手记一下"最后一条消息时间"，用来判断机器人是不是还活着。

        注意 ``@bot.on_message()`` 会做签名校验：处理函数必须只有一个参数，
        且类型注解必须是 ``RawMessage`` 的子类（这里用 ``Message``）。
        写成无注解的 ``_touch(msg)`` 会在注册时抛
        ``TypeError: handler must have one and only one param``。
        """
        @self.bot.on_message()
        async def _touch(msg: Message) -> None:
            self._last_message_at = time.time()

    # ------------------------------------------------------------ 中间件
    async def guarded(self, request: web.Request, handler):
        """鉴权 + 统一异常出口（由 :func:`console_guard` 调进来）。"""
        if request.path.startswith("/api/") and request.path != "/api/info":
            if not self._authorized(request):
                return _json({"ok": False, "error": "访问令牌缺失或不正确"}, status=401)
        try:
            return await handler(request)
        except web.HTTPException:
            raise
        except Exception as exc:
            logger.opt(exception=True).warning(
                f"[web] {request.method} {request.path} 出错: {type(exc).__name__}: {exc}"
            )
            return _json({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, status=500)

    def _authorized(self, request: web.Request) -> bool:
        if not self.cfg.token:
            return True         # 只监听本机时不设令牌
        supplied = (request.headers.get("X-Console-Token")
                    or request.query.get("token") or "")
        return hmac.compare_digest(supplied, self.cfg.token)

    # ------------------------------------------------------------ 路由
    def _add_routes(self) -> None:
        router = self.app.router
        router.add_get("/", self.page_index)
        router.add_get("/style.css", self.page_style)
        router.add_get("/app.js", self.page_script)

        router.add_get("/api/info", self.api_info)
        router.add_get("/api/status", self.api_status)
        router.add_get("/api/logs", self.api_logs)
        router.add_get("/api/guilds", self.api_guilds)

        router.add_post("/api/message", self.api_message)
        router.add_post("/api/voice/join", self.api_voice_join)
        router.add_post("/api/voice/leave", self.api_voice_leave)
        router.add_post("/api/voice/volume", self.api_voice_volume)
        router.add_post("/api/voice/speak", self.api_voice_speak)
        router.add_post("/api/ops/restart", self.api_ops_restart)
        router.add_post("/api/ops/stop", self.api_ops_stop)

    # ------------------------------------------------------------ 静态页面
    async def page_index(self, request: web.Request) -> web.Response:
        return web.FileResponse(STATIC_DIR / "index.html")

    async def page_style(self, request: web.Request) -> web.Response:
        return web.FileResponse(STATIC_DIR / "style.css")

    async def page_script(self, request: web.Request) -> web.Response:
        return web.FileResponse(STATIC_DIR / "app.js")

    # ------------------------------------------------------------ 只读接口
    async def api_info(self, request: web.Request) -> web.Response:
        """唯一免令牌接口：只告诉前端"要不要密码"，不泄露任何机器人信息。"""
        return _json({
            "ok": True,
            "auth_required": bool(self.cfg.token),
            "version": "1.0",
        })

    def _tts_label(self) -> str:
        """控制台"语音音色"一栏显示什么：在线给 edge 音色，本地给 SAPI 音色。"""
        cfg = self.ctx.settings.voice
        if cfg.tts_engine == "local":
            voice = self._voice()
            if voice is not None and voice.tts.local is not None and voice.tts.local.voice_desc:
                return voice.tts.local.voice_desc
            return cfg.local_voice or "Windows 中文音色（自动）"
        return cfg.voice

    async def api_status(self, request: web.Request) -> web.Response:
        guilds = await self._fetch_guilds()
        commands = sorted(iter(self.bot.command))
        now = time.time()

        me = None
        try:
            me = self.bot.client.me       # 已加载则直接取，不发请求
        except Exception:
            me = None

        return _json({
            "ok": True,
            "server_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "bot": {
                "id": getattr(me, "id", "") or "",
                "name": (getattr(me, "username", "") or getattr(me, "nickname", "") or ""),
                "avatar": getattr(me, "avatar", "") or "",
                "online": me is not None,
                "guilds": len(guilds),
            },
            "uptime": {
                "seconds": round(now - PROCESS_STARTED_AT, 1),
                "text": uptime_text(now - PROCESS_STARTED_AT),
            },
            "process": {
                "pid": os.getpid(),
                "rss_mb": round(rss_mb(), 1),
                "threads": threading.active_count(),
                "tasks": len(asyncio.all_tasks()),
                "python": platform.python_version(),
                "platform": sys.platform,
            },
            "features": self.ctx.services.get("features", []),
            "commands": commands,
            "voice": self._voice_state(),
            "logs": {"buffered": self.logs.count, "last": self.logs.last_seq},
            "config": {
                "web_host": self.cfg.host,
                "web_port": self.cfg.port,
                "auth": bool(self.cfg.token),
                "log_level": self.ctx.settings.log_level,
                "admin_count": len(self.ctx.settings.admin_ids),
                "tts_engine": self.ctx.settings.voice.tts_engine,
                "tts_voice": self._tts_label(),
                "voice_enabled": self.ctx.settings.voice.enabled,
            },
            "activity": {
                "console_started_at": datetime.fromtimestamp(self._started_at).strftime("%H:%M:%S"),
                "last_message_at": self._last_message_at,
            },
        })

    async def api_logs(self, request: web.Request) -> web.Response:
        try:
            after = int(request.query.get("after", 0) or 0)
        except ValueError:
            after = 0
        try:
            limit = min(int(request.query.get("limit", 200) or 200), 500)
        except ValueError:
            limit = 200

        items, last = self.logs.tail(
            after=after,
            limit=limit,
            level=request.query.get("level", ""),
            keyword=request.query.get("keyword", ""),
        )
        return _json({
            "ok": True,
            "items": items,
            "last": last,
            "buffered": self.logs.count,
        })

    async def api_guilds(self, request: web.Request) -> web.Response:
        """服务器 + 频道列表（下拉框用），带 60 秒缓存。"""
        guilds = await self._fetch_guilds(force=request.query.get("refresh") == "1")
        result: List[Dict] = []
        for guild in guilds:
            guild_id = str(guild.get("id") or "")
            if not guild_id:
                continue
            try:
                channels = await self._fetch_channels(guild_id)
            except Exception as exc:
                logger.warning(f"[web] 读取 {guild_id} 的频道列表失败: {exc}")
                channels = []
            result.append({
                "id": guild_id,
                "name": guild.get("name") or guild_id,
                "icon": guild.get("icon") or "",
                "channels": [
                    {
                        "id": str(channel.get("id") or ""),
                        "name": channel.get("name") or "",
                        "type": channel.get("type"),
                        "type_name": CHANNEL_TYPES.get(channel.get("type"), "其它"),
                    }
                    for channel in channels if channel.get("id")
                ],
            })
        return _json({"ok": True, "guilds": result})

    # ------------------------------------------------------------ 写接口
    async def api_message(self, request: web.Request) -> web.Response:
        payload = await self._payload(request)
        channel_id = str(payload.get("channel_id") or "").strip()
        content = str(payload.get("content") or "")
        if not channel_id:
            return _json({"ok": False, "error": "缺少 channel_id"}, status=400)
        if not content.strip():
            return _json({"ok": False, "error": "消息内容为空"}, status=400)

        data = await self.bot.client.gate.request(
            "POST", "message/create",
            json={"type": 9, "target_id": channel_id, "content": content},
        )
        msg_id = data.get("msg_id", "") if isinstance(data, dict) else ""
        logger.info(f"[web] 控制台向频道 {channel_id} 发送消息（{len(content)} 字）")
        return _json({"ok": True, "msg_id": msg_id})

    async def api_voice_join(self, request: web.Request) -> web.Response:
        voice = self._voice()
        if voice is None:
            return _json({"ok": False, "error": "语音模块未启用（VOICE_ENABLED=0 或装配失败）"}, status=400)

        payload = await self._payload(request)
        channel_id = str(payload.get("channel_id") or "").strip()
        guild_id = str(payload.get("guild_id") or "").strip()
        if not channel_id:
            return _json({"ok": False, "error": "缺少 channel_id"}, status=400)

        members = await voice.api.channel_members(channel_id)
        await voice.join(channel_id, guild_id, members)
        await voice.send_panel()
        try:
            await voice.speak("网页控制台已连接到语音频道。")
        except Exception as exc:
            logger.warning(f"[web] 加入后的提示播报失败: {exc}")

        logger.info(f"[web] 控制台让机器人加入语音频道 {channel_id}")
        return _json({"ok": True, "channel_id": voice.channel_id, "volume": voice.volume})

    async def api_voice_leave(self, request: web.Request) -> web.Response:
        voice = self._voice()
        if voice is None:
            return _json({"ok": False, "error": "语音模块未启用"}, status=400)
        await voice.leave()
        logger.info("[web] 控制台让机器人退出语音频道")
        return _json({"ok": True})

    async def api_voice_volume(self, request: web.Request) -> web.Response:
        voice = self._voice()
        if voice is None:
            return _json({"ok": False, "error": "语音模块未启用"}, status=400)

        payload = await self._payload(request)
        try:
            if payload.get("delta") is not None:
                target = voice.volume + int(payload["delta"])
            elif payload.get("value") is not None:
                target = int(payload["value"])
            else:
                return _json({"ok": False, "error": "需要 value 或 delta"}, status=400)
        except (TypeError, ValueError):
            return _json({"ok": False, "error": "音量必须是整数"}, status=400)

        volume = await voice.set_volume(target)
        logger.info(f"[web] 控制台把音量调成 {volume}%")
        return _json({"ok": True, "volume": volume})

    async def api_voice_speak(self, request: web.Request) -> web.Response:
        voice = self._voice()
        if voice is None:
            return _json({"ok": False, "error": "语音模块未启用"}, status=400)
        if not voice.active:
            return _json({"ok": False, "error": "机器人当前不在语音频道"}, status=400)

        payload = await self._payload(request)
        text = str(payload.get("text") or "").strip()
        if not text:
            return _json({"ok": False, "error": "播报内容为空"}, status=400)
        if len(text) > 300:
            return _json({"ok": False, "error": "播报内容请控制在 300 字以内"}, status=400)

        await voice.speak(text)
        return _json({"ok": True, "text": text})

    async def api_ops_restart(self, request: web.Request) -> web.Response:
        payload = await self._payload(request)
        if not payload.get("confirm"):
            return _json({"ok": False, "error": "需要 confirm=true 才会重启"}, status=400)
        if self._restarting:
            return _json({"ok": False, "error": "已经在重启中"}, status=409)

        self._restarting = True
        logger.warning("[web] 收到网页控制台的重启请求")
        asyncio.create_task(self._restart_soon())
        return _json({"ok": True, "message": "正在重启机器人，稍后刷新页面"})

    async def api_ops_stop(self, request: web.Request) -> web.Response:
        payload = await self._payload(request)
        if not payload.get("confirm"):
            return _json({"ok": False, "error": "需要 confirm=true 才会关闭"}, status=400)

        logger.warning("[web] 收到网页控制台的关闭请求")
        asyncio.create_task(self._stop_soon())
        return _json({"ok": True, "message": "正在关闭机器人"})

    # ------------------------------------------------------------ 内部工具
    async def _restart_soon(self) -> None:
        await asyncio.sleep(_DELAY_BEFORE_EXIT)     # 先把上面的响应发出去
        await go_offline(self.bot)
        spawn_self()
        os._exit(0)      # 本进程必须退出，否则两个 bot 同时在线

    async def _stop_soon(self) -> None:
        await asyncio.sleep(_DELAY_BEFORE_EXIT)
        await go_offline(self.bot)
        os._exit(1)

    async def _payload(self, request: web.Request) -> Dict:
        try:
            data = await request.json()
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    def _voice(self):
        """取语音会话；没装配（VOICE_ENABLED=0 / 缺依赖）时为 None。"""
        return self.ctx.services.get("voice")

    def _voice_state(self) -> Dict:
        voice = self._voice()
        if voice is None:
            return {"available": False, "enabled": self.ctx.settings.voice.enabled}

        cache = voice.tts.cache
        return {
            "available": True,
            "enabled": True,
            "active": voice.active,
            "channel_id": voice.channel_id,
            "guild_id": voice.guild_id,
            "volume": voice.volume,
            "step": voice.cfg.volume_step,
            "min": voice.cfg.min_volume,
            "max": voice.cfg.max_volume,
            "members": [{"id": uid, "name": name} for uid, name in voice.names.items()],
            "cache": {"count": cache.count, "kb": round(cache.size_bytes / 1024, 1)},
        }

    async def _fetch_guilds(self, force: bool = False) -> List[Dict]:
        now = time.time()
        if not force and self._guilds["items"] and now - self._guilds["at"] < _GUILD_CACHE_TTL:
            return self._guilds["items"]
        try:
            data = await self.bot.client.gate.request(
                "GET", "guild/list", params={"page": 1, "page_size": 50},
            )
        except Exception as exc:
            logger.warning(f"[web] 读取服务器列表失败: {exc}")
            return self._guilds["items"]
        items = data.get("items", []) if isinstance(data, dict) else []
        self._guilds = {"at": now, "items": items}
        return items

    async def _fetch_channels(self, guild_id: str) -> List[Dict]:
        now = time.time()
        cached = self._channels.get(guild_id)
        if cached and now - cached["at"] < _CHANNEL_CACHE_TTL:
            return cached["items"]
        data = await self.bot.client.gate.request(
            "GET", "channel/list", params={"guild_id": guild_id},
        )
        items = data.get("items", []) if isinstance(data, dict) else []
        self._channels[guild_id] = {"at": now, "items": items}
        return items


async def start_console(ctx) -> Optional[ConsoleServer]:
    """按配置启动网页控制台；关闭或失败返回 None（机器人照常跑）。"""
    cfg = ctx.settings.web
    if not cfg.enabled:
        logger.info("[web] 网页控制台已关闭（WEB_ENABLED=0）")
        return None

    server = ConsoleServer(ctx)
    try:
        await server.start()
    except Exception as exc:
        logger.error(f"[web] 网页控制台启动失败: {type(exc).__name__}: {exc}")
        await server.stop()
        return None
    return server
