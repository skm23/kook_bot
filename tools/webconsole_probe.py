# -*- coding: utf-8 -*-
"""网页控制台离线自检：不连 KOOK 网关，用假 bot 把接口全打一遍。

和 ``tools/selftest.py``（装配）、``tools/dispatch_test.py``（命令）、
``tools/live_probe.py``（网关）是同一族工具：每层一个脚本，出问题先定位到层。

用法::

    python tools/webconsole_probe.py          # 起服务 → 打接口 → 断言 → 退出
    python tools/webconsole_probe.py --serve  # 只起服务不退出，浏览器手动看页面

``--serve`` 会打印真实端口，方便先看界面再改样式。
"""
import argparse
import asyncio
import dataclasses
import json
import re
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aiohttp import ClientSession            # noqa: E402
from loguru import logger                   # noqa: E402

from core.config import load_settings       # noqa: E402
from core.context import Context            # noqa: E402
from core.help import HelpCenter            # noqa: E402
from webconsole.server import ConsoleServer  # noqa: E402

FAILS = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'✓' if ok else '✗'} {name}{('  ' + detail) if detail else ''}")
    if not ok:
        FAILS.append(name)


def free_port() -> int:
    """拿一个当前空闲的端口，避免和真正跑着的机器人抢 8720。"""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# ---------------------------------------------------------------- 假对象
class FakeGate:
    """替身：只回控制台用到的几个接口。"""

    def __init__(self) -> None:
        self.calls = []

    async def request(self, method, route, **params):
        self.calls.append((method, route))
        if route == "guild/list":
            return {"items": [{"id": "100", "name": "测试服务器", "icon": ""}]}
        if route == "channel/list":
            return {"items": [
                {"id": "200", "name": "闲聊", "type": 1},
                {"id": "201", "name": "语音房", "type": 2},
            ]}
        if route == "message/create":
            return {"msg_id": "fake-msg-id"}
        return {}


class FakeMe:
    id = "999"
    username = "测试机器人"
    avatar = ""


class FakeClient:
    def __init__(self) -> None:
        self.gate = FakeGate()

    @property
    def me(self):
        return FakeMe()


class FakeBot:
    def __init__(self) -> None:
        self.client = FakeClient()
        self.command = {"log": None, "unlog": None, "vol": None, "ping": None}

    def on_message(self, *args, **kwargs):
        def deco(func):
            return func
        return deco


class FakeVoiceApi:
    async def channel_members(self, channel_id):
        return [{"id": "1", "nickname": "阿伟"}, {"id": "999", "nickname": "测试机器人"}]


class FakeCache:
    count = 2
    size_bytes = 1024 * 340


class FakeTts:
    cache = FakeCache()


class FakeVoiceCfg:
    volume_step = 5
    min_volume = 0
    max_volume = 100


class FakeVoice:
    """替身语音会话：只实现控制台真正调用的那几个方法。"""

    def __init__(self) -> None:
        self.api = FakeVoiceApi()
        self.tts = FakeTts()
        self.cfg = FakeVoiceCfg()
        self.volume = 80
        self.channel_id = "201"
        self.guild_id = "100"
        self.names = {"1": "阿伟"}
        self.active = True
        self.spoken = []

    async def join(self, channel_id, guild_id, members=None):
        self.channel_id = channel_id
        self.guild_id = guild_id
        self.active = True

    async def leave(self):
        self.active = False
        self.channel_id = ""

    async def send_panel(self):
        return None

    async def speak(self, text):
        self.spoken.append(text)

    async def set_volume(self, value):
        self.volume = max(self.cfg.min_volume, min(self.cfg.max_volume, int(value)))
        return self.volume


def build_ctx(token_web: str = ""):
    settings = load_settings()
    web = dataclasses.replace(settings.web, host="127.0.0.1", port=free_port(),
                              token=token_web, log_lines=200)
    settings = dataclasses.replace(settings, web=web)
    ctx = Context(bot=FakeBot(), settings=settings, help=HelpCenter())
    ctx.services["features"] = ["voice", "net", "help"]
    ctx.services["voice"] = FakeVoice()
    return ctx


# ---------------------------------------------------------------- 断言
async def run_checks(base: str, token: str = "") -> None:
    headers = {"X-Console-Token": token} if token else {}

    async with ClientSession() as session:
        async def get(path, **kwargs):
            kwargs.setdefault("headers", headers)
            async with session.get(base + path, **kwargs) as res:
                body = await res.text()
                return res.status, res.headers.get("Content-Type", ""), body

        async def post(path, payload=None, **kwargs):
            kwargs.setdefault("headers", headers)
            async with session.post(base + path, json=payload or {}, **kwargs) as res:
                return res.status, await res.text()

        status, ctype, body = await get("/")
        check("首页 200", status == 200, f"content-type={ctype}")
        check("首页含控制台标题", "KOOK 机器人控制台" in body)

        status, ctype, body = await get("/style.css")
        check("样式表 200", status == 200, f"content-type={ctype}")

        status, ctype, body = await get("/app.js")
        check("脚本 200", status == 200, f"content-type={ctype}")

        status, _, body = await get("/api/info")
        info = json.loads(body)
        check("/api/info 免令牌可访问", status == 200)
        check("/api/info 报告鉴权状态", info["auth_required"] == bool(token))

        status, _, body = await get("/api/status")
        data = json.loads(body)
        check("/api/status 200", status == 200)
        check("状态里有机器人名", data["bot"]["name"] == "测试机器人")
        check("状态里有服务器数量", data["bot"]["guilds"] == 1, str(data["bot"]["guilds"]))
        check("状态里有语音会话", data["voice"]["available"] and data["voice"]["active"])
        check("状态里有命令列表", "log" in data["commands"], str(data["commands"]))
        check("状态里有进程内存字段", "rss_mb" in data["process"])

        status, _, body = await get("/api/guilds")
        guilds = json.loads(body)["guilds"]
        check("/api/guilds 200", status == 200)
        types = [channel["type_name"] for channel in guilds[0]["channels"]]
        check("频道类型已翻译", types == ["文字", "语音"], str(types))

        status, body = await post("/api/message", {"channel_id": "200", "content": "来自控制台的测试"})
        check("发消息 200", status == 200, body[:80])
        check("发消息返回 msg_id", json.loads(body)["msg_id"] == "fake-msg-id")

        status, body = await post("/api/message", {"channel_id": "", "content": "x"})
        check("缺频道参数返回 400", status == 400)

        status, body = await post("/api/voice/volume", {"value": 60})
        check("设置音量 200", status == 200 and json.loads(body)["volume"] == 60)

        status, body = await post("/api/voice/volume", {"delta": 5})
        check("增量音量 200", status == 200 and json.loads(body)["volume"] == 65)

        status, body = await post("/api/voice/volume", {"value": "abc"})
        check("非法音量返回 400", status == 400)

        status, body = await post("/api/voice/speak", {"text": "测试播报"})
        check("播报 200", status == 200)

        status, body = await post("/api/voice/join", {"channel_id": "201", "guild_id": "100"})
        check("加入语音 200", status == 200)

        status, body = await post("/api/voice/leave", {})
        check("退出语音 200", status == 200)

        status, body = await post("/api/ops/restart", {})
        check("重启必须带 confirm（400）", status == 400)

        status, body = await post("/api/ops/stop", {})
        check("关闭必须带 confirm（400）", status == 400)

        logger.info("[webconsole-probe] 打一条日志用于验证日志接口")
        await asyncio.sleep(0.2)
        status, _, body = await get("/api/logs?after=0&limit=50")
        logs = json.loads(body)
        check("/api/logs 200", status == 200)
        check("日志接口有内容", bool(logs["items"]), f"{len(logs['items'])} 条")
        check("日志条目字段齐全",
              all({"seq", "time", "level", "where", "text", "line"} <= set(item)
                  for item in logs["items"]))
        check("日志行与控制台格式一致",
              re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \| [A-Z]+ *\| .+ \| ",
                       logs["items"][-1]["line"]) is not None,
              logs["items"][-1]["line"][:70])

        status, _, body = await get("/api/logs?after=0&level=ERROR")
        check("日志级别过滤生效", json.loads(body)["items"].__len__() <= logs["items"].__len__())


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--serve", action="store_true", help="起服务后不退出，浏览器手动看")
    parser.add_argument("--token", default="", help="给控制台加一个访问令牌，顺便验证 401")
    args = parser.parse_args()

    logger.remove()
    logger.add(sys.stderr, level="INFO", format="  {level: <7} {message}")

    ctx = build_ctx(token_web=args.token)
    server = ConsoleServer(ctx)
    await server.start()
    base = f"http://127.0.0.1:{ctx.settings.web.port}"

    print(f"\n控制台地址: {base}/" + (f"?token={args.token}" if args.token else ""))
    if args.token:
        print(f"访问令牌  : {args.token}")

    if args.serve:
        print("\n--serve 模式：按 Ctrl+C 结束\n")
        try:
            while True:
                await asyncio.sleep(3600)
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            await server.stop()
        return 0

    print("\n== 接口自检 ==")
    try:
        await run_checks(base, token=args.token)
        if args.token:
            async with ClientSession() as session:
                async with session.get(base + "/api/status") as res:
                    check("无令牌访问被拒（401）", res.status == 401, str(res.status))
    finally:
        await server.stop()

    if FAILS:
        print(f"\n✗ 有 {len(FAILS)} 项未通过: {', '.join(FAILS)}")
        return 1
    print("\n✓ 网页控制台自检通过")
    return 0


if __name__ == "__main__":
    try:
        code = asyncio.run(main())
    except KeyboardInterrupt:
        code = 0
    raise SystemExit(code)
