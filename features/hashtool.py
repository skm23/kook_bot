# -*- coding: utf-8 -*-
"""哈希计算（``/hash``、``/hashhelp``）。

来源：原 ``func/hash_calculator.py`` + ``main.py`` 的两个命令。

隔离/内存上的改动：
原来的 ``HashCalculator`` 是模块级**单例**，算法、编码、大小写、HMAC 密钥全挂在
``self`` 上——两个请求交错时参数会互相串（现在恰好没有 await 点，但这属于
"能跑但结构上不安全"的共享可变状态）。这里改成无状态函数，
每次调用自己算一遍参数对象，算完即弃。
"""
import base64
import binascii
import hashlib
import hmac
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from khl import Message

from core.ui import Theme, guarded, reply, titled_card

# 卡片底部按钮：点一下等于发对应命令（具体路由见 core/buttons.py）
BUTTONS = (
    ("🔐 参数帮助", "/hashhelp"),
    ("🔒 MD5", "/hash hello"),
    ("🔐 SHA256", "/hash hello ALG sha256"),
    ("📦 Base64", "/hash hello OUT base64"),
)


async def _say(msg, content, **kwargs):
    """本模块统一的回复出口：自动带上按钮。"""
    return await reply(
        msg, content, buttons=BUTTONS, **kwargs
    )

ALGORITHMS = {
    "md5": hashlib.md5,
    "sha1": hashlib.sha1,
    "sha224": hashlib.sha224,
    "sha256": hashlib.sha256,
    "sha384": hashlib.sha384,
    "sha512": hashlib.sha512,
    "sha3_224": hashlib.sha3_224,
    "sha3_256": hashlib.sha3_256,
    "sha3_384": hashlib.sha3_384,
    "sha3_512": hashlib.sha3_512,
}

_PARAM_KEYS = ("ALG", "OUT", "HMAC", "SEP", "COD")


@dataclass(frozen=True)
class HashOptions:
    """一次计算的全部参数（不可变，用完即丢）。"""

    algorithm: str = "md5"
    output_format: str = "HEX"   # HEX / BASE64
    output_case: str = "upper"   # upper / lower（仅 HEX 有意义）
    hmac_key: Optional[str] = None
    separator: str = ""
    encoding: str = "utf-8"


@dataclass(frozen=True)
class ParseResult:
    values: Tuple[str, ...] = ()
    options: HashOptions = HashOptions()
    error: str = ""


def parse_command(command: str) -> ParseResult:
    """解析 ``/hash value... [ALG x] [OUT x] [HMAC key] [SEP x] [COD x]``。"""
    parts = (command or "").split()
    if not parts or parts[0].lstrip("/").lower() != "hash":
        return ParseResult(error="命令格式错误，必须以 /hash 开头")

    values: List[str] = []
    i = 1
    while i < len(parts) and parts[i].upper() not in _PARAM_KEYS:
        values.append(parts[i])
        i += 1

    if not values and i >= len(parts):
        return ParseResult(error="必须提供至少一个要加密的数据或者参数")

    algorithm = "md5"
    output_format = "HEX"
    output_case = "upper"
    hmac_key: Optional[str] = None
    separator = ""
    encoding = "utf-8"

    while i < len(parts):
        param = parts[i].upper()
        if i + 1 >= len(parts):
            if param == "HMAC":
                hmac_key = "secret"     # 光写个 HMAC 就用默认密钥
            i += 1
            continue

        value = parts[i + 1]
        if value.upper() in _PARAM_KEYS:   # 下一个 token 已经是别的参数，当前参数取默认
            if param == "HMAC":
                hmac_key = "secret"
            i += 1
            continue

        if param == "ALG":
            if value.lower() not in ALGORITHMS:
                return ParseResult(error=f'不支持的算法: {value}. 支持的算法: {", ".join(ALGORITHMS.keys())}')
            algorithm = value.lower()
        elif param == "OUT":
            fmt = value.upper()
            if fmt == "BASE64":
                output_format = "BASE64"
            elif fmt == "LOWER":
                output_format, output_case = "HEX", "lower"
            elif fmt == "UPPER":
                output_format, output_case = "HEX", "upper"
            else:
                output_format = "HEX"
        elif param == "HMAC":
            hmac_key = value or "secret"
        elif param == "SEP":
            separator = value or ""
        elif param == "COD":
            encoding = value or "utf-8"

        i += 2

    options = HashOptions(
        algorithm=algorithm,
        output_format=output_format,
        output_case=output_case,
        hmac_key=hmac_key,
        separator=separator,
        encoding=encoding,
    )
    return ParseResult(values=tuple(values), options=options)


def _hash_one(data: str, options: HashOptions) -> str:
    try:
        if options.encoding == "hex":
            data_bytes = bytes.fromhex(data)
        elif options.encoding == "base64":
            data_bytes = base64.b64decode(data)
        else:
            data_bytes = data.encode(options.encoding)

        hash_func = ALGORITHMS[options.algorithm]
        if options.hmac_key:
            digest = hmac.new(options.hmac_key.encode(options.encoding), data_bytes, hash_func).digest()
        else:
            digest = hash_func(data_bytes).digest()

        if options.output_format == "BASE64":
            result = base64.b64encode(digest).decode("ascii")
        else:
            result = binascii.hexlify(digest).decode("ascii")
            result = result.lower() if options.output_case == "lower" else result.upper()
        return result
    except Exception as exc:
        return f"计算错误: {exc}"


def calculate(command: str) -> str:
    """执行一次完整的哈希计算，返回给用户看的文本。"""
    parsed = parse_command(command)
    if parsed.error:
        return parsed.error

    options = parsed.options
    results = [_hash_one(value, options) for value in parsed.values]
    final = options.separator.join(results)

    lines = [f"算法: {options.algorithm.upper()}"]
    if options.hmac_key:
        lines.append(f"HMAC密钥: {options.hmac_key}")
    lines.append(f"输出格式: {options.output_format}")
    if options.output_format == "HEX":
        lines.append(f"大小写: {options.output_case}")
    lines.append(f"编码: {options.encoding}")
    if options.separator:
        lines.append(f"分隔符: {repr(options.separator)}")
    lines.append(f"\n结果: {final}")
    return "\n".join(lines)


async def cmd_hash(msg: Message, *args):
    """处理 /hash。"""
    await _say(msg, titled_card("哈希计算结果", calculate(msg.content), Theme.SUCCESS))


async def cmd_hash_help(msg: Message, *args):
    """哈希帮助。"""
    await _say(msg, titled_card(
        "🔐 哈希计算帮助",
        "命令格式:\n"
        "/hash value1 [value2] [ALG alg_name] [OUT format] \n[HMAC key] [SEP sep] [COD encoding]\n\n"
        "参数说明:\n"
        "- value: 要加密的数据（必需，可多个）\n"
        "- ALG: 哈希算法（可选，默认 md5）\n"
        "支持: md5, sha1, sha224, sha256, sha384, sha512, sha3_224, sha3_256, sha3_384, sha3_512\n"
        "- OUT: 输出格式（可选，默认 HEX + 大写）\n"
        "HEX - 十六进制\n"
        "BASE64 - Base64 编码\n"
        "LOWER - 十六进制小写\n"
        "UPPER - 十六进制大写\n"
        "- HMAC: 安全密钥（可选，无则不使用 HMAC）\n"
        "若提供空值则默认为 secret\n"
        "- SEP: 分隔符（可选，多个结果时使用）\n"
        "若提供空值则不使用分隔符\n"
        "- COD: 编码方式（可选，默认 utf-8）\n"
        "支持: utf-8, hex, base64 等\n\n"
        "使用示例:\n"
        "/hash hello\n"
        "/hash hello ALG sha256\n"
        "/hash hello world ALG sha256 OUT base64\n"
        "/hash secret HMAC mykey\n"
        "/hash hello ALG sha256 OUT lower HMAC mypassword SEP | COD utf-8\n",
        Theme.INFO,
    ))


def setup(ctx) -> None:
    bot = ctx.bot
    bot.command(name="hash", prefixes=["/"])(guarded("处理 /hash 命令时出错", "/hash 命令出错")(cmd_hash))
    bot.command(name="hashhelp", prefixes=["/"])(guarded("处理 /hashhelp 命令时出错", "显示哈希帮助时出现错误")(cmd_hash_help))

    ctx.help.add("哈希计算", [
        "• `/hashhelp` - 查看哈希计算参数与示例",
        "• `/hash hello ALG sha256`",
    ])
