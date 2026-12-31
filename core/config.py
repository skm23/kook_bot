# -*- coding: utf-8 -*-
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple

# ---------------------------------------------------------------- 路径
BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = BASE_DIR / "config"
LEGACY_CONFIG_DIR = BASE_DIR / "config1"
LOG_DIR = BASE_DIR / "log"

_ENV_CANDIDATES: Tuple[Path, ...] = (
    CONFIG_DIR / ".env",
    LEGACY_CONFIG_DIR / ".env",
    BASE_DIR / ".env",
)
_SETTING_CANDIDATES: Tuple[Path, ...] = (
    CONFIG_DIR / "setting.json",
    LEGACY_CONFIG_DIR / "setting.json",
)

# ---------------------------------------------------------------- 默认值
DEFAULT_WELCOME_CHANNEL = "7125355179539829"   # 原 main.py 里硬编码的欢迎频道
DEFAULT_TTS_VOICE = "zh-CN-XiaoxiaoNeural"     # edge-tts 中文女声
DEFAULT_TTS_RATE = "+0%"                       # "+8%" 略快，"-10%" 略慢
DEFAULT_VOLUME = 80
DEFAULT_CACHE_MB = 6.0
DEFAULT_WEB_HOST = "127.0.0.1"                 # 只监听本机，别人连不上
DEFAULT_WEB_PORT = 8720
DEFAULT_WEB_LOG_LINES = 400                    # 控制台内存里保留的日志条数
_LOG_LEVELS = ("TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR")
_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def _unquote(raw: str) -> str:
    """去掉值两端的引号和行尾注释：``'abc'  # 注释`` -> ``abc``。"""
    value = raw.strip()
    if not value:
        return ""
    if value[0] in "'\"":
        quote = value[0]
        end = value.find(quote, 1)
        if end != -1:
            return value[1:end].strip()
    for marker in (" #", "\t#", "  #"):
        pos = value.find(marker)
        if pos != -1:
            value = value[:pos]
    return value.strip()


def read_env_file(path: Path) -> Dict[str, str]:
    """解析 ``KEY=VALUE`` 形式的 .env（支持引号、行尾注释、UTF-8 BOM）。

    自己解析而不是依赖 python-dotenv：依赖更少，而且 ``dotenv`` 包版本差异
    对"引号后面跟注释"的处理并不一致，这里的行为是确定的。
    """
    values: Dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return values

    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, raw = line.partition("=")
        key = key.strip()
        if key:
            values[key] = _unquote(raw)
    return values


def _first_existing(candidates: Iterable[Path]) -> Optional[Path]:
    for path in candidates:
        if path.is_file():
            return path
    return None


def _as_flag(value, default: int = 1) -> bool:
    try:
        return int(value) == 1
    except (TypeError, ValueError):
        return default == 1


def _as_int(value, default: int, low: Optional[int] = None, high: Optional[int] = None) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    if low is not None:
        number = max(low, number)
    if high is not None:
        number = min(high, number)
    return number


def _as_float(value, default: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


@dataclass(frozen=True)
class VoiceSettings:
    """语音播报相关配置（原 main1.py 顶部那一堆常量）。"""

    enabled: bool = True
    # 合成后端：edge = edge-tts 在线（音质好，每句 1~2 秒）；local = Windows SAPI（<0.1 秒，音色机械）
    tts_engine: str = "edge"
    voice: str = DEFAULT_TTS_VOICE
    rate: str = DEFAULT_TTS_RATE
    local_voice: str = ""      # 本地音色关键字（如 Huihui / Kangkang），空 = 自动挑中文
    local_rate: int = 0        # SAPI 语速 -10~10
    volume: int = DEFAULT_VOLUME
    min_volume: int = 0
    max_volume: int = 100
    volume_step: int = 5
    # PCM 缓存上限：字节数才是真正的内存占用，条数只是辅助
    cache_max_bytes: int = int(DEFAULT_CACHE_MB * 1024 * 1024)
    cache_max_items: int = 32


@dataclass(frozen=True)
class WebSettings:
    """网页控制台配置（``WEB_*``）。

    安全默认：只监听 ``127.0.0.1``，不设令牌；一旦 ``WEB_HOST`` 改成非本机地址，
    就必须同时给 ``WEB_TOKEN``，否则控制台拒绝启动——它手里握着"重启/关闭机器人"
    这种开关，不能让同一个局域网里的人随手点。
    """

    enabled: bool = True
    host: str = DEFAULT_WEB_HOST
    port: int = DEFAULT_WEB_PORT
    token: str = ""
    log_lines: int = DEFAULT_WEB_LOG_LINES

    @property
    def loopback(self) -> bool:
        """是否只监听本机回环地址。"""
        return self.host.lower() in _LOOPBACK_HOSTS


@dataclass(frozen=True)
class Settings:
    """整个项目的配置快照。"""

    token: str = ""
    admin_ids: Tuple[str, ...] = ()
    use_admin_filter: bool = True
    log_to_file: bool = True
    log_level: str = "INFO"
    welcome_channel_id: str = DEFAULT_WELCOME_CHANNEL
    voice: VoiceSettings = field(default_factory=VoiceSettings)
    web: WebSettings = field(default_factory=WebSettings)
    env_file: str = ""
    setting_file: str = ""
    notes: Tuple[str, ...] = ()


def load_settings() -> Settings:
    """读 .env + setting.json + 环境变量，返回不可变配置。"""
    notes: list[str] = []

    env_path = _first_existing(_ENV_CANDIDATES)
    raw_env: Dict[str, str] = read_env_file(env_path) if env_path else {}
    if env_path is None:
        notes.append("没有找到 .env 文件，只使用系统环境变量")
    elif env_path.parent == LEGACY_CONFIG_DIR:
        notes.append(f"密钥读取自历史目录 {env_path.name}（{LEGACY_CONFIG_DIR.name}/），建议合并到 config/.env")

    setting_path = _first_existing(_SETTING_CANDIDATES)
    raw_setting: Dict[str, object] = {}
    if setting_path is not None:
        try:
            loaded = json.loads(setting_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                raw_setting = loaded
        except Exception as exc:  # 配置坏了不应该让机器人起不来
            notes.append(f"setting.json 解析失败（{exc}），使用默认开关")

    def pick(key: str, default: str = "") -> str:
        """环境变量优先，其次 .env，最后默认值。"""
        value = os.environ.get(key)
        if value is None or not value.strip():
            value = raw_env.get(key, default)
        return (value or "").strip()

    token = pick("BOT_TOKEN")
    admin_ids = tuple(uid for uid in (x.strip() for x in pick("ADMIN_USER_IDS").split(",")) if uid)
    log_level = pick("LOG_LEVEL", "INFO").upper()
    if log_level not in _LOG_LEVELS:
        log_level = "INFO"

    voice = VoiceSettings(
        enabled=_as_flag(pick("VOICE_ENABLED", "1")),
        tts_engine=(pick("VOICE_TTS_ENGINE", "edge") or "edge").lower(),
        voice=pick("VOICE_TTS_VOICE", DEFAULT_TTS_VOICE),
        rate=pick("VOICE_TTS_RATE", DEFAULT_TTS_RATE),
        local_voice=pick("VOICE_LOCAL_VOICE"),
        local_rate=_as_int(pick("VOICE_LOCAL_RATE", "0"), 0, -10, 10),
        volume=_as_int(pick("VOICE_VOLUME", str(DEFAULT_VOLUME)), DEFAULT_VOLUME, 0, 100),
        cache_max_bytes=int(_as_float(pick("VOICE_CACHE_MB", str(DEFAULT_CACHE_MB)), DEFAULT_CACHE_MB, 1.0, 64.0) * 1024 * 1024),
        cache_max_items=_as_int(pick("VOICE_CACHE_ITEMS", "32"), 32, 4, 200),
    )

    web = WebSettings(
        enabled=_as_flag(pick("WEB_ENABLED", "1")),
        host=pick("WEB_HOST", DEFAULT_WEB_HOST) or DEFAULT_WEB_HOST,
        port=_as_int(pick("WEB_PORT", str(DEFAULT_WEB_PORT)), DEFAULT_WEB_PORT, 1024, 65535),
        token=pick("WEB_TOKEN"),
        log_lines=_as_int(pick("WEB_LOG_LINES", str(DEFAULT_WEB_LOG_LINES)), DEFAULT_WEB_LOG_LINES, 100, 5000),
    )

    if not token:
        notes.append("没有配置 BOT_TOKEN")
    if not admin_ids:
        notes.append("没有配置 ADMIN_USER_IDS，管理员命令（/stop、/restart）将不可用")
    if web.enabled and not web.loopback and not web.token:
        notes.append(f"WEB_HOST={web.host} 但没有配置 WEB_TOKEN，网页控制台将拒绝启动")
    if voice.tts_engine not in ("edge", "local"):
        notes.append(f"VOICE_TTS_ENGINE={voice.tts_engine} 不认识（只支持 edge / local），按 edge 处理")
    if voice.tts_engine == "local" and os.name != "nt":
        notes.append("VOICE_TTS_ENGINE=local 依赖 Windows SAPI，当前系统不支持")

    return Settings(
        token=token,
        admin_ids=admin_ids,
        use_admin_filter=_as_flag(raw_setting.get("use_admin_user_ids", 1)),
        log_to_file=_as_flag(raw_setting.get("loguru_create", 1)),
        log_level=log_level,
        welcome_channel_id=pick("WELCOME_CHANNEL_ID", DEFAULT_WELCOME_CHANNEL),
        voice=voice,
        web=web,
        env_file=str(env_path) if env_path else "",
        setting_file=str(setting_path) if setting_path else "",
        notes=tuple(notes),
    )
