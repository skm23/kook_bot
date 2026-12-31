# KOOK Bot 项目说明

基于 [khl-py](https://github.com/khl-py/khl.py) 的 KOOK 机器人：猜数字、分组统计、骗子酒馆、
哈希计算、网络工具、**语音频道进出播报**（原 `main1.py` 的功能），以及一个自带的**网页控制台**。

## 快速开始

```powershell
# 依赖（语音播报还需要系统装好 ffmpeg 并加入 PATH）
.venv\Scripts\python.exe -m pip install aiohttp edge-tts khl-py loguru comtypes

# 配置
#   config/.env          BOT_TOKEN / ADMIN_USER_IDS ...
#   config/setting.json  loguru_create / use_admin_user_ids

.venv\Scripts\python.exe main.py            # 启动（自带网页控制台 http://127.0.0.1:8720/）
.venv\Scripts\python.exe tools\selftest.py  # 离线自检（不连网关，验证装配是否正常）
.venv\Scripts\python.exe tools\webconsole_probe.py  # 网页控制台自检（假 bot 打全部接口）
```

> 本项目是"脚本目录"形式，不进 site-packages，所以**不要**用 `pip install -e .`；
> 依赖清单写在 `pyproject.toml`（`comtypes` 只在 Windows 上需要，仅 `VOICE_TTS_ENGINE=local` 时用到）。

> 配置已统一到 `config/`：`config/.env`（密钥）+ `config/setting.json`（开关）。
> 旧的 `config1/` 已合并进 `config/` 并整体移到 `_legacy_backup/config1/`，
> 只有在需要还原时才用得上（`core/config.py` 仍保留 `config1/.env` 与根目录 `.env` 作为回退路径）。

> 运行日志写在 `log/kook_bot.log`（10MB 轮转、保留 7 天）。`log/` 和 `*.log` 已在
> `.gitignore` 里，不会进 git；如果此前被跟踪过，要 `git rm -r --cached log` 才会真正移除。

## 项目结构

```
kook_bot/
├── main.py                 # 入口：读配置 → 建 Bot → 装配功能 → 启网页控制台 → 连网关
├── core/                   # 内核：与具体功能无关
│   ├── config.py           # 配置读取（唯一入口，路径不依赖工作目录）
│   ├── logging.py          # 控制台 UTF-8 + loguru 格式 + 文件轮转 + 标准库 logging 桥接
│   ├── ui.py               # 卡片构造 / 统一回复 / 命令异常兜底 / 按钮布局
│   ├── help.py             # 帮助中心（各功能自行登记条目）
│   ├── context.py          # Context：功能模块唯一可见的依赖包（含 services 服务槽）
│   ├── buttons.py          # 卡片按钮路由：把点击事件还原成一条命令
│   ├── audit.py            # 命令使用审计日志
│   └── runtime.py          # 进程级操作：RSS 内存 / 运行时长 / 重启自己 / 下线通知
├── features/               # 功能：一个模块 = 一个功能（状态 + 命令 + 事件）
│   ├── __init__.py         # FEATURES 清单与装配/收尾
│   ├── guess.py            # 猜数字
│   ├── group.py            # 分组统计
│   ├── tavern.py           # 骗子酒馆
│   ├── hashtool.py         # 哈希计算
│   ├── net.py              # ping / time
│   ├── greeting.py         # 欢迎新成员 + @ 彩蛋
│   ├── admin.py            # /stop /restart
│   ├── help.py             # !help
│   └── voice/              # 语音频道播报
│       ├── __init__.py     # /log /unlog /vol + 三个事件
│       ├── api.py          # 复用 khl 的 HTTP 会话调 KOOK 接口
│       ├── audio.py        # PCM 常量 / 静音块 / 音量缩放 / LRU 缓存
│       ├── tts.py          # 合成后端路由（edge / local）+ ffmpeg 解码
│       ├── local_tts.py    # 本地 Windows SAPI 合成（单线程 COM，复用对象）
│       ├── stream.py       # 常驻 ffmpeg RTP 推流
│       ├── panel.py        # 音量面板卡片 JSON
│       └── session.py      # 一次语音监听的状态机（事件队列 / 保活 / 播报）
├── webconsole/             # 网页控制台（本机 HTTP 服务，不是 KOOK 功能）
│   ├── __init__.py         # start_console(ctx) 入口
│   ├── server.py           # aiohttp 路由：状态 / 日志 / 语音 / 发消息 / 重启关闭
│   ├── logs.py             # 有界日志缓冲（文件尾补历史 + loguru sink 收实时）
│   └── static/             # 前端三件套：index.html / style.css / app.js
├── tools/selftest.py       # 离线自检：配置/依赖/装配/命令注册/内存
├── tools/dispatch_test.py  # 离线投递测试：假消息 → 命令 → 回复，不联网
├── tools/button_test.py    # 离线按钮测试：模拟 message_btn_click 看回复与按钮
├── tools/webconsole_probe.py # 离线自检网页控制台：假 bot 打全部接口
├── tools/live_probe.py     # 联网自检：真的连网关，自发命令看能不能回
├── tools/tts_bench.py      # 量 edge / local 两种合成的出声延迟，并能列本机音色
└── _legacy_backup/         # 重构前的 main.py、func 模块与旧 config1/ 备份
```

## 排查"没反应"

机器人启动成功但输入命令没反应，按这三层逐步缩小范围（每层都有现成脚本）：

1. **装配层**：`.venv\Scripts\python.exe tools\selftest.py`
   看功能是否 9/9、命令是否 26 条、依赖是否 OK。
2. **命令层**：`.venv\Scripts\python.exe tools\dispatch_test.py`
   假造一条 `!help` 消息投进去，看有没有回复。这一层不联网，
   能排除"命令没注册 / 前缀对不上 / 解析崩了"。
3. **网关层**：`.venv\Scripts\python.exe tools\live_probe.py "!help"`
   真的连上网关，让机器人给自己发一条命令，看事件能不能推回来、
   命令能不能执行、回复能不能发出去。它会打印机器人身份、所在服务器与文本频道。

日志方面：`core/logging.py` 把标准库 `logging` 桥接到了 loguru
（khl 内部用的是标准库 logging，网关断线重连、消息处理异常都只写在那里，
不桥接就表现为"启动成功然后一片安静"）。
控制台级别由 `config/.env` 的 `LOG_LEVEL` 控制（默认 `INFO`，排查时设 `DEBUG`），
文件日志始终记 `DEBUG`。
日志行统一格式（控制台、文件、网页控制台三处逐字一致）：

```
2027-01-01 01:10:58 | INFO    | features.voice.session:speak:188 | [voice] 播报：小明 进入了语音频道。（合成 0.18s，推流 2.90s，音频 2.92s）
```

## 功能隔离约定

这是本次重构的核心规则，加新功能请照做：

1. **一个功能一个模块**，放 `features/<name>.py`，自带状态、命令、事件；
   对外只暴露 `setup(ctx)`，需要收尾再加 `shutdown(ctx)`。
2. **功能之间不互相 import**。要共享的东西放进 `core`，通过 `Context` 传进来
   （目前有 `bot`、`settings`、`help`，以及给外部组件用的 `services`）。
3. **不在 `main.py` 写业务逻辑**，也不在 `main.py` 放跨功能的全局状态。
4. **状态跟着功能走**：谁的状态谁管理，删除对局/退出频道时自己清理干净。
5. **单点故障不扩散**：`install_all()` 对每个功能单独 try/except，
   某个功能（比如缺依赖的语音）装配失败，其它功能照常上线。
6. 新功能上线三件事：写模块 → 加进 `features/__init__.py` 的 `FEATURES` →
   在 `setup` 里 `ctx.help.add(...)` 登记帮助。

## 命令一览

| 功能 | 命令 |
| --- | --- |
| 猜数字 | `/猜数字` `/新游戏` `/猜 50` `/提示` `/结束` `/排行榜` |
| 分组统计 | `/分组` `/start` `/j` `/end 3` `/status` |
| 骗子酒馆 | `/骗子酒馆` `/创建游戏` `/加入游戏` `/开始游戏` `/质疑`，私信 `出牌 A 3`、`状态` |
| 哈希 | `/hash hello ALG sha256 OUT base64 HMAC k`、`/hashhelp` |
| 工具 | `/ping` `/time` |
| 语音播报 | `/log`（别名 `/加入`）`/unlog` `/vol` `/vol 60` `/vol +5` |
| 管理员 | `/stop` `/restart`（仅 `ADMIN_USER_IDS`） |
| 帮助 | `!help` / `！help`（`/help` 属于别的机器人） |

## 卡片按钮：点一下等于发一条命令

每张功能卡片底部都挂了一行按钮，用户既能打字也能点按钮，两条路径共用同一套解析/权限/兜底逻辑。

- **约定：按钮的 `value` 就是一条命令文本**（如 `/猜 50`、`!help`）。点击后 KOOK 推
  `message_btn_click`，`core/buttons.py` 把 value 还原成一条 `PublicMessage` 再投进
  `bot.command.handle`，所以功能模块**不需要为按钮写回调**。
- 模块里只需要一个 `BUTTONS` 元组 + `_say()` 出口（在 `from core.ui import` 之后定义），
  所有回复统一走 `await _say(msg, 卡片)` 就自动带按钮：

  ```python
  BUTTONS = (("📡 测延迟", "/ping"), ("🕐 当前时间", "/time"))

  async def _say(msg, content, **kwargs):
      return await reply(msg, content, buttons=BUTTONS, **kwargs)
  ```

- **一行最多 4 个按钮**（KOOK 实测：第 5 个会让整张卡片被拒，报
  `40000 卡片消息json没有通过验证或者不存在`）。超过 4 个会自动拆成两行，并按行数均分
  （5 个 → 3+2，而不是 4+1），见 `core.ui.action_rows` 与 `MAX_BUTTONS_PER_ROW / MAX_BUTTON_ROWS`
  （最多 2 行，再多只保留前 8 个）。
- 例外：**带参数的 `/vol +5` 这类按钮不经过命令系统**，由 `features/voice` 自己原地刷新音量面板
  （`core/buttons._is_owned`）；卡片上光秃秃的 `/vol` 按钮仍然是普通命令。
- 语音频道里的音量面板按钮用的也是同一机制，只是走的是语音模块的 `on_panel_button`。
- 私聊（channel_type 非 `GROUP`）里的按钮点击暂不路由——`command.handle` 依赖公会频道上下文。
- **事件字段位置坑**：`message_btn_click` 是"系统消息"，外层是
  `channel_type='PERSON' / target_id=<机器人 id> / author_id='1'`，这些都没用；
  真正要用的 `value` / `user_id` / `target_id`(频道) / `guild_id` / `user_info`(点击者资料)
  全在 `event.body` 里。少读一个 `body.guild_id`，合成消息就没有公会，`/log` 会误报
  「只能在服务器的文字频道里使用该命令」——`tools/button_test.py` 现在会先断言这几个字段。

离线验证：`python tools/button_test.py`（构造 `message_btn_click` 事件，检查"回复了没有、按钮挂上没有"）。

## 卡片可见性：默认"只有发指令的人能看到"

`core.ui.reply()` 默认 `temp=True` → 走 KOOK 的**临时消息**，只有发指令 / 点按钮的那个人能看到，
频道里不会刷屏。实现上用的是 `PublicMessage.reply(is_temp=True)`（khl 会把
`temp_target_id` 自动填成 `author_id`）；**不要自己传 `temp_target_id=`**，那个值会被
`reply()` 里的默认空串覆盖，消息照样公开。

- 默认私密：`!help`、`/hash*`、`/ping`、`/time`、`/stop` `/restart`、`/vol` 及其报错卡片、系统错误卡片。
- 显式 `temp=False`（全频道可见）的功能：
  | 模块 | 为什么公开 |
  | --- | --- |
  | 猜数字 `guess` | 公开玩法，别人要看进度和结果 |
  | 分组统计 `group` | 名单、分组结果要大家一起看 |
  | 骗子酒馆 `tavern` | 多人对局，创建/加入/开始/质疑都要全场可见 |
  | 语音 `/log` `/unlog` 通知 | 让大家知道机器人进了/退了语音频道 |
  | 被 @ 时的彩蛋 | 本来就该公开 |
- 音量面板（`/log` 后出现在语音频道聊天栏的那张卡）是 `channel.send` 发的**公开**消息，
  所有人都能看到、都能点，不受 `temp` 影响。
- 私聊（`PrivateChannel`）不支持临时消息，`reply()` 会自动按普通消息发。
- 发送失败会**逐级降级**：临时+引用 → 临时不带引用 → 普通 → 普通不带引用。
  （第一个最容易失败：引用一条已被删除的消息，KOOK 回 `40000 引用不存在或者你没有权限操作`。）
- 临时消息里照样能挂按钮，点按钮仍然走 `core/buttons.py` 的命令路由，回复依旧只对该用户可见。

## 语音播报

- `/log`：机器人加入发命令者**当前所在**的语音频道；
- 有人进频道 → 语音念昵称；离开也念；频道里没人了自动退出；
- 语音频道聊天栏会出现音量面板，点按钮或 `/vol 60` 调整（音量在 Python 侧缩放 PCM，改它不用重启推流）；
- `/unlog`：主动退出。

链路：合成器（`edge-tts` 在线 或 Windows `SAPI` 本地）→ `ffmpeg` 解码成 48k 立体声 PCM →
常驻 `ffmpeg` 按 Opus/RTP 推流。在线方案依赖系统 `ffmpeg` + `pip install edge-tts`，
本地方案依赖 `pip install comtypes`；缺了会在执行 `/log` 时明确提示。

### 空闲后首次播报为什么会慢（以及现在的做法）

"人进来→听见声音"分三段，只有中间一段跟空闲时长强相关：

| 环节 | 耗时 | 与空闲时长 |
| --- | --- | --- |
| KOOK 事件 → 查昵称（`/channel/user-list`） | 0.1~0.4 s | 无关 |
| TTS 合成 | edge 1.3~2.0 s / local 0.17~0.18 s | 无关，每句固定成本 |
| RTP 补包 / 接收端重新缓冲 | 空闲越久越久（最长 2~3 s） | 强相关 |

所以做了两件事（都在 `features/voice/session.py`）：

- **静音保活从"每 1.5 秒喂 0.15 秒"（10% 占空比）改成每 0.2 秒喂 0.2 秒**（近乎连续不断包，
  常量 `RTP_SILENCE_INTERVAL` / `RTP_SILENCE_SECONDS`）。RTP 包不再断流，接收端不会
  "排空再重灌"，挂多久再有人进来都不用重新缓冲。代价实测很小：ffmpeg 编码这段静音约
  2.9% 一个核、流量约 48 kbps，0.2 s 粒度的 `drain()` 中位 0.1 ms。
- **两把锁分开**：`_speak_lock` 只管播报顺序（多人同时进出时不错乱），`_write_lock` 才真正
  串行化对 ffmpeg stdin 的写入，静音保活和播报共用。以前合成那 1~2 秒也握着写锁，会把保活堵死。
- 静音保活单次写失败只记 debug、下一拍重试，不再退出循环；只有 ffmpeg 进程真的退出才停，
  并打一条 warning 提示需要重新 `/log`。
- 每句播报的日志带上三段耗时，方便直接看数字：
  `[voice] 播报：…（合成 0.18s，推流 2.90s，音频 2.92s）`。
- 其余常量：KOOK 语音信令保活 45 s（`VOICE_KEEPALIVE_INTERVAL`）；最后一人离开后等
  1.2 s 再退出（`LEAVE_GRACE`）；进出事件进有界队列（`EVENT_QUEUE_SIZE=64`）由单个 worker 串行处理。

### 换成 Windows 本地语音（出声从 1.5 秒降到 0.2 秒）

在线合成每句都要连微软的语音服务，实测首包 1.6~2.8 秒；人进频道到听见声音的等待
基本就是这一段。改成 Windows 自带的 SAPI 后是进程内合成，实测 0.17~0.18 秒（约 12 倍），
代价是音色是老的 "Microsoft Huihui Desktop"，明显更机械。

```env
VOICE_TTS_ENGINE=local        # edge（默认，音质好）/ local（本机，快）
VOICE_LOCAL_VOICE=            # 留空 = 自动挑中文音色；也可写 Huihui / Kangkang / Yaoyao
VOICE_LOCAL_RATE=0            # SAPI 语速，-10 ~ 10（0 是正常）
```

```powershell
.venv\Scripts\python.exe -m pip install comtypes                    # 本地合成唯一的额外依赖
.venv\Scripts\python.exe tools\tts_bench.py --voices                # 看本机有哪些音色
.venv\Scripts\python.exe tools\tts_bench.py --engine local          # 量出声延迟
.venv\Scripts\python.exe tools\tts_bench.py --engine edge           # 想对比就再跑一次在线
```

音色只列出一两个 .NET 自带的（Huihui / Zira）时，可以在
**设置 → 时间和语言 → 语音 → 添加语音** 装更多中文包（如 Kangkang / Yaoyao）。

几个实现要点（改这块前值得知道）：

- SAPI 是 COM 对象，**只在一条固定线程里创建和调用**（`ThreadPoolExecutor(max_workers=1)`），
  跨线程调用会 `RPC_E_WRONG_THREAD` 或者安静地不出声；
- 输出是 SAPI 默认的 22 kHz / 单声道 WAV，往下仍交给同一个 `ffmpeg` 转 48k 立体声，
  所以缓存、音量缩放、RTP 推流都不用改；
- 合成失败会走 `TtsError`，`/log` 时会回卡片提示，不会静默卡住；
- 两种后端共用同一份 PCM 缓存，切回去时已缓存的句子仍然零延迟；
- 首次调用要初始化 COM + 建 `SpVoice`（约 0.4 秒一次性成本），之后复用同一个对象；
- 默认值仍是 `edge`，切 local 只改配置、重启生效。

**和原 `main1.py` 的关键差异**：不再自建 WebSocket。原来那套自己连 WS 收事件的做法，
如果直接塞进 kook_bot，会出现同一个 bot token 挂两条 WS —— KOOK 网关不做分片，
同一事件可能只推到其中一条，表现为"有时收不到进出频道通知"。
现在命令走 `@bot.command`，进出频道走 `@bot.on_event`，按钮点击走 `MESSAGE_BTN_CLICK` 事件；
HTTP 也复用 khl 已有的会话（同一个连接池/token/限流）。

## 网页控制台

启动 `main.py` 就行，网页服务由主进程一起带起来，不用另开窗口。
浏览器打开 <http://127.0.0.1:8720/>：

| 页面 | 能做什么 |
| --- | --- |
| 概览 | 昵称 / ID / 服务器数、进程内存、线程与协程数、语音状态、命令清单、配置摘要（含当前 TTS 引擎与音色） |
| 实时日志 | 每 1.2 秒增量拉新日志，**每行就是 Python 控制台那一行原文**（`时间 \| 级别 \| 模块:函数:行号 \| 消息`，空格对齐、异常栈也照原样多行）；可按级别、关键词过滤；可暂停、清屏 |
| 语音 | 选服务器 + 语音频道后加入 / 退出；拖音量（不重启推流）；直接输入文字让它播报 |
| 发消息 | 选文字频道发 KMarkdown 消息，临时公告很方便 |
| 运维 | 重启 / 关闭机器人，效果等同 `/restart` `/stop`，但不用在 KOOK 里操作 |

概览每 2 秒刷新一次（`/api/status`），日志每 1.2 秒增量拉一次（`/api/logs?after=<游标>`）。

接口一览（设了 `WEB_TOKEN` 时，除 `/api/info` 外都要带 `X-Console-Token` 头；没设令牌时不做校验，
靠"只监听 127.0.0.1"来隔离，所以非本机监听会被拒绝启动）：

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `/api/info` | 免令牌：返回是否需要令牌（`auth_required`）与版本（令牌弹窗用） |
| GET | `/api/status` | 机器人身份 / 服务器数 / 进程 / 语音会话 / 命令清单 / 配置摘要 |
| GET | `/api/logs?after&limit&level&keyword` | 增量日志 |
| GET | `/api/guilds` | 服务器 → 频道列表（`?refresh=1` 强制刷新缓存） |
| POST | `/api/message` | 向文字频道发消息 |
| POST | `/api/voice/join` `/leave` `/volume` `/speak` | 语音操作（与 `/log` `/unlog` `/vol`、播报共用同一套会话逻辑） |
| POST | `/api/ops/restart` `/stop` | 重启 / 关闭，body 必须 `{"confirm": true}` |

几个设计点，改之前先看这里：

- **默认只听 `127.0.0.1`**。想把 `WEB_HOST` 改成 `0.0.0.0` 让局域网访问时，**必须**同时设
  `WEB_TOKEN`——控制台手里握着"重启 / 关闭机器人"的开关，不能让同一网段的人随手点。
  没设令牌又监听非本机地址时，控制台**拒绝启动**（机器人照常运行，只打一条 error 日志）。
  `WEB_ENABLED=0` 则完全不启动控制台。
- 令牌由前端存在 `localStorage`，每次请求放在 `X-Console-Token` 头里（也接受 `?token=` 查询参数），
  服务端用 `hmac.compare_digest` 比对；重启 / 关闭接口还要求请求体带 `{"confirm": true}`，
  且"已经在重启中"会返回 409，防止连点拉起两个进程。
- 日志不是每秒重读整个文件：启动时从 `log/kook_bot.log` 尾部**倒读**几百行补历史，
  之后靠一个 loguru sink 收实时条目，全部落在有上限的环形缓冲里
  （`WEB_LOG_LINES`，默认 400 条，长时间运行不会涨）。前端用 `?after=<游标>` 只取新增。
- **日志行不做二次排版**：每条记录带一个 `line` 字段，内容就是控制台/文件里的那一整行
  （`core.logging.LOG_FORMAT` 的 `时间 | 级别 | 模块:函数:行号 | 消息`），网页原样显示，
  于是在网页上看到什么，就能在 `log/kook_bot.log` 里 grep 到什么。`level` / `where` / `text`
  只用于过滤和搜索；级别为空的行是异常栈续行，会跟着上一条一起保留（按级别过滤时也不会被丢掉）。
- 它**不属于 `features/`**：没有命令也没有事件，是进程级服务。对接走 `Context.services`——
  语音模块自己登记 `ctx.services["voice"]`，控制台按名字取，双方都不 import 对方；
  `ctx.services["features"]` 是已装配功能清单。
- 重启和 `/restart` 走同一条路径（`core/runtime.spawn_self`）：新进程起来 → 老进程稍等
  0.8 秒把响应写出去后 `os._exit`。别在网页上连点两次；接口里也做了 `confirm` 与 409 的双重拦截。
- aiohttp 中间件必须是模块级函数并带 `@web.middleware`。写成实例方法会被当成旧式中间件，
  调用时按 `(app, handler)` 传参，报 `AttributeError: 'Application' object has no attribute 'path'`。
- 前端三个文件是分开的（`index.html` / `style.css` / `app.js`，原生 JS 无构建步骤），
  所有动态内容用 `textContent` 写入，不拼 HTML。
- 样式表顶部有 `[hidden] { display: none !important; }`：面板和令牌弹窗靠 `hidden` 属性隐藏，
  作者样式里的 `display: flex/grid` 会压掉浏览器默认的 `[hidden]` 规则。

调试：`python tools\webconsole_probe.py` 会用假 bot 把每个接口打一遍（含 401 鉴权、400 参数校验）；
加 `--serve` 则只起服务不退出，改样式时能边看边调；加 `--token xxx` 顺便验证令牌模式。

## 配置项

`config/.env`（旧路径 `config1/.env` 与根目录 `.env` 仍会作为回退被读取）：

```env
BOT_TOKEN=               # 必填
ADMIN_USER_IDS=          # 逗号分隔，留空则 /stop /restart 不可用
WELCOME_CHANNEL_ID=      # 新成员欢迎频道，留空则不启用
LOG_LEVEL=INFO           # 控制台日志级别，排查问题时设 DEBUG（文件日志始终 DEBUG）
# 语音（都可省略，下面是默认值）
VOICE_ENABLED=1
VOICE_TTS_ENGINE=edge                  # edge=在线（音质好，每句 1.5~2 秒）/ local=本机 SAPI（约 0.2 秒）
VOICE_TTS_VOICE=zh-CN-XiaoxiaoNeural   # edge 的音色，也可换 zh-CN-YunxiNeural 等
VOICE_TTS_RATE=+0%                     # +8% 略快，-10% 略慢
VOICE_LOCAL_VOICE=                     # 本地音色关键字，留空=自动挑中文
VOICE_LOCAL_RATE=0                     # 本地语速 -10 ~ 10
VOICE_VOLUME=80                        # 默认音量 0~100（运行时 /vol 可调，范围 0~100、步进 5）
VOICE_CACHE_MB=6                       # PCM 缓存上限（硬上限，1~64）
VOICE_CACHE_ITEMS=32                   # PCM 缓存条数上限（4~200）
# 网页控制台（都可省略，下面是默认值）
WEB_ENABLED=1                          # 0 = 关掉网页控制台
WEB_HOST=127.0.0.1                     # 改成非本机地址时必须同时设 WEB_TOKEN
WEB_PORT=8720
WEB_TOKEN=                             # 访问令牌，留空且只听本机时不校验
WEB_LOG_LINES=400                      # 控制台内存里保留的日志条数
```

`config/setting.json`：

```json
{ "loguru_create": 1, "use_admin_user_ids": 1 }
```

- `loguru_create=0`：不写 `log/kook_bot.log`，只输出到控制台。
- `use_admin_user_ids`：目前只是读进 `Settings.use_admin_filter` 保留着，还**没有接到**校验上——
  管理员判断始终是 `Context.is_admin()`：`ADMIN_USER_IDS` 为空则谁都不是管理员，写了就只认名单里的人。
- 环境变量的优先级高于 `.env`；`.env` 里 `KEY = value  # 注释` 这种带空格和行尾注释的写法都能解析
  （用引号包起来的值按字面取，不再剥离注释）。

## 内存相关的设计取舍

- **PCM 缓存有硬上限**：默认 6MB / 32 条（`VOICE_CACHE_MB`、`VOICE_CACHE_ITEMS`），
  按字节数淘汰，不是只看条数。缓存跨会话保留，是为了下次进人播报不用重新合成；
  它不会随时间增长。机器人退出时整块释放。
- **静音块按毫秒复用**，不再每句现分配（0.2 s 静音块 38KB，只分配一次）。
- **本地 TTS 的 COM 对象只建一份**、固定一条线程复用，不会每句新建 `SpVoice` 或泄漏线程。
- **日志轮转**：10MB 轮转 / 保留 7 天，原来是无限追加。
- **僵尸对局清理**：骗子酒馆等待超 2 小时、进行中超 6 小时的对局会在下次建局时被回收，
  轮盘概率表随对局一起释放（以前是另一个全局字典，按键名前缀扫着删）。
- **猜数字战绩封顶 500 人**（`features/guess.py: MAX_STAT_PLAYERS`），按排行榜口径裁剪。
- **`func/`（tkinter GUI 控制台）已移除**，只在 `_legacy_backup/func/` 里留档，机器人进程不再加载 Tcl/Tk。

## 开发约定

- 日志用 `loguru`，用户可见的错误统一走 `core.ui.reply_error`；
- 命令处理函数加 `@guarded("日志文案", "给用户看的文案")`，异常不会冒到框架；
- 卡片优先用 `core.ui` 里的 `section_card` / `titled_card`，别在每个命令里重抄 `Card(Module.Section(...))`；
- 所有路径从 `core.config.BASE_DIR` 推导，不要写相对路径（换目录启动就废）；
- 进程级操作（重启、内存、退出前下线通知）统一用 `core/runtime.py`，别在功能模块里再抄一份 ctypes / Popen；
- 骗子酒馆的私信逻辑依赖用户开启"允许陌生人私信"，这是平台限制，代码里已在失败时提示。
