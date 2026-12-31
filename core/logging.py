# -*- coding: utf-8 -*-
"""日志初始化。

原来是在 main.py 里内联做的两件事，现在收敛到这里：
* 控制台切 UTF-8：Windows 默认 GBK 代码页下中文日志会花屏/乱码；
* 文件日志带轮转：原来是 ``logger.add("log\\kook_bot.log")`` 无限追加，长期跑会把磁盘写满。

另外这里负责**接管标准库 logging**：khl 内部用的是 ``logging.getLogger('khl.xxx')``，
命令执行时抛的异常、网关断开的原因都只写进那里。如果不桥接到 loguru，
表现就是"机器人不回应、控制台什么也没有"——这类问题几乎无法排查。
"""
import logging
import sys

from loguru import logger

from .config import LOG_DIR, Settings

LOG_FORMAT = "{time:YYYY-MM-DD HH:mm:ss} | {level: <7} | {name}:{function}:{line} | {message}"

_configured = False

# 需要接管的标准库 logger（其余保持不动，避免干扰第三方库自身行为）
_STDLIB_LOGGERS = ("khl", "aiohttp", "asyncio", "websockets")


class _InterceptHandler(logging.Handler):
    """把标准库 logging 的记录转给 loguru。"""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        frame, depth = logging.currentframe(), 2
        while frame is not None and frame.f_code.co_filename == logging.__file__:
            frame = frame.f_back
            depth += 1

        logger.opt(depth=depth, exception=record.exc_info).log(level, record.getMessage())


def _install_stdlib_bridge() -> None:
    """让 khl / aiohttp 的日志也进 loguru。"""
    handler = _InterceptHandler()
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.DEBUG)
    for name in _STDLIB_LOGGERS:
        lib_logger = logging.getLogger(name)
        lib_logger.handlers = [handler]
        lib_logger.propagate = False
        lib_logger.setLevel(logging.DEBUG)


def setup_logging(settings: Settings) -> None:
    """配置控制台编码、控制台级别、文件日志与标准库桥接（重复调用只生效一次）。"""
    global _configured

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # 某些重定向环境下没有 reconfigure
            pass

    if _configured:
        return
    _configured = True

    level = settings.log_level or "INFO"

    # 换掉 loguru 的默认 sink，按配置的级别输出到控制台
    logger.remove()
    logger.add(sys.stderr, level=level, format=LOG_FORMAT, backtrace=False, diagnose=False)

    _install_stdlib_bridge()

    if not settings.log_to_file:
        logger.info("文件日志已关闭（config/setting.json 的 loguru_create = 0）")
        return

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        logger.add(
            str(LOG_DIR / "kook_bot.log"),
            encoding="utf-8",
            level="DEBUG",
            rotation="10 MB",
            retention="7 days",
            format=LOG_FORMAT,
            backtrace=False,
            diagnose=False,
        )
    except Exception as exc:
        logger.warning(f"文件日志开启失败（{exc}），仅输出到控制台")
