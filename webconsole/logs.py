# -*- coding: utf-8 -*-
"""控制台用的日志缓冲。

网页要"看日志"有两个可用来源，各有毛病：

* 直接读 ``log/kook_bot.log``：文件按 10MB 轮转，读到一半可能正好轮转，
  而且浏览器每一秒都要重读整个文件；
* 只挂 loguru sink：只能看到控制台启动**之后**的日志，用户打开网页时
  上一次启动报了什么错全看不到。

所以这里两者都用：先挂 sink 收集实时日志，启动瞬间再从文件尾部**倒读**
最近若干行补进缓冲，历史与实时接得上，读的却始终只是一小块内存。

每条记录都带一个 ``line`` 字段，内容就是控制台看到的**那一整行**::

    2026-12-31 23:15:51 | INFO    | features.voice:setup:83 | [voice] 语音播报就绪

网页直接原样显示它，不再自己拆成"时间/级别/模块/内容"四列——两边的输出逐字一致，
排查时在网页上看到什么，就能在日志文件里 grep 到什么。

缓冲是有界的（``WEB_LOG_LINES``，默认 400 条），长时间运行不会涨。
"""
import re
import threading
import traceback
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from loguru import logger

# 级别排序：用于"只看 WARNING 以上"这种过滤
LEVEL_ORDER = {
    "TRACE": 0, "DEBUG": 1, "INFO": 2, "SUCCESS": 2,
    "WARNING": 3, "ERROR": 4, "CRITICAL": 5,
}

# core/logging.LOG_FORMAT 的逆解析：
# 2026-12-31 23:10:00 | INFO    | core.config:load_settings:153 | 消息
_FILE_LINE = re.compile(
    r"^(?P<time>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s*\|\s*(?P<level>[A-Z]+)\s*"
    r"\|\s*(?P<where>[^|]*?)\s*\|\s*(?P<text>.*)$"
)

_TAIL_BLOCK = 400 * 1024      # 从文件尾部读多少字节（够几百行）


def _tail_lines(path: Path, limit: int) -> List[str]:
    """读文件最后 ``limit`` 行（只读尾部一块，不整文件加载）。"""
    try:
        with path.open("rb") as file:
            file.seek(0, 2)
            size = file.tell()
            block = min(size, _TAIL_BLOCK)
            file.seek(size - block)
            data = file.read()
    except OSError:
        return []

    lines = data.decode("utf-8", "ignore").splitlines()
    if block < size and lines:
        lines = lines[1:]      # 第一行多半是被截断的半行，丢掉
    return lines[-limit:]


class LogBuffer:
    """有界的日志环形缓冲，给网页做增量拉取。"""

    def __init__(self, capacity: int = 400, file_path: Optional[Path] = None) -> None:
        self._items: "deque[Dict]" = deque(maxlen=max(50, capacity))
        self._lock = threading.Lock()
        self._seq = 0
        self._sink_id: Optional[int] = None
        self._file_path = file_path

    # ------------------------------------------------------------ 生命周期
    def start(self) -> None:
        """补历史 + 挂实时 sink。"""
        self._seed_from_file()
        self._sink_id = logger.add(
            self._sink, level="DEBUG", format="{message}", catch=True, enqueue=False,
        )

    def stop(self) -> None:
        """摘掉 sink（缓冲里的内容保留，进程退出就没了）。"""
        if self._sink_id is not None:
            try:
                logger.remove(self._sink_id)
            except Exception:
                pass
            self._sink_id = None

    # ------------------------------------------------------------ 写入
    def _append(self, level: str, where: str, text: str, stamp: str,
                line: Optional[str] = None) -> None:
        """收录一条日志。

        ``line`` 是**和控制台逐字一致**的那一行（``time | level | where | message``），
        网页直接原样显示它，不再自己拼表格；``level`` / ``where`` / ``text``
        留作过滤和搜索用。历史条目直接把文件里的原文塞进 ``line``，一个字符都不改。
        """
        if line is None:
            line = f"{stamp} | {level:<7} | {where} | {text}"
        with self._lock:
            self._seq += 1
            self._items.append({
                "seq": self._seq,
                "time": stamp,
                "level": level,
                "where": where,
                "text": text,
                "line": line,
            })

    def _seed_from_file(self) -> None:
        """把日志文件尾部的历史补进缓冲（解析不了的行也保留，别丢诊断信息）。"""
        if self._file_path is None or not self._file_path.is_file():
            return
        capacity = self._items.maxlen or 400
        for line in _tail_lines(self._file_path, capacity):
            line = line.rstrip()
            if not line:
                continue
            match = _FILE_LINE.match(line)
            if match:
                self._append(match.group("level"), match.group("where"),
                             match.group("text"), match.group("time"), line=line)
            else:
                # 多行异常栈的续行、或格式不认识的行：原样收着，级别留空（不参与级别过滤）
                self._append("", "", line, "", line=line)

    def _sink(self, message) -> None:
        """loguru sink：直接读 record，不解析格式化后的字符串。"""
        record = message.record
        text = record["message"]
        exception = record.get("exception")
        if exception is not None and getattr(exception, "traceback", None) is not None:
            text += "\n" + "".join(traceback.format_exception(*exception))
        where = f"{record['name']}:{record['function']}:{record['line']}"
        stamp = record["time"].strftime("%Y-%m-%d %H:%M:%S")
        self._append(record["level"].name, where, text, stamp)

    # ------------------------------------------------------------ 读出
    def tail(self, after: int = 0, limit: int = 200, level: str = "",
             keyword: str = "") -> Tuple[List[Dict], int]:
        """取 ``seq > after`` 的条目，返回 (条目列表, 当前最大 seq)。

        返回值里的 ``last`` 是**全局**最大序号，即使这次被过滤光了，
        前端也能把游标推上去，不会反复重拉同一段。
        """
        with self._lock:
            snapshot = list(self._items)
            last = self._seq

        min_level = LEVEL_ORDER.get((level or "").upper(), 0)
        needle = (keyword or "").strip().lower()

        picked = [item for item in snapshot if item["seq"] > after]
        if level:
            # 级别为空的是异常栈续行/无法解析的行，跟着上一条一起留下，否则 ERROR 只剩半条
            picked = [i for i in picked
                      if not i["level"] or LEVEL_ORDER.get(i["level"], 2) >= min_level]
        if needle:
            picked = [i for i in picked
                      if needle in i["line"].lower() or needle in i["text"].lower()
                      or needle in i["where"].lower() or needle in i["level"].lower()]
        return picked[-limit:], last

    @property
    def count(self) -> int:
        return len(self._items)

    @property
    def last_seq(self) -> int:
        return self._seq
