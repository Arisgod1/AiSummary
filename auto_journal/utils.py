"""通用工具：时间、格式化、HTTP、原子写、PNG 编码、日志、JSON 解析。"""
from __future__ import annotations

import hashlib
import json
import logging
import logging.handlers
import math
import os
import random
import re
import struct
import time
import zlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

try:  # requests 是可选的；缺失时回退 urllib
    import requests as _requests
except Exception:  # pragma: no cover
    _requests = None

import urllib.error
import urllib.parse
import urllib.request

LOGGER_NAME = "auto_journal"
_LOG_CONFIGURED = False


# ---------------------------------------------------------------------------
# 日志
# ---------------------------------------------------------------------------
def setup_logging(logs_dir: Path, level: int = logging.INFO) -> logging.Logger:
    global _LOG_CONFIGURED
    logger = logging.getLogger(LOGGER_NAME)
    if _LOG_CONFIGURED:
        return logger
    logger.setLevel(level)
    logger.propagate = False
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )
    try:
        logs_dir.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            logs_dir / "auto_journal.log",
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        fh.setFormatter(fmt)
        fh.setLevel(level)
        logger.addHandler(fh)
    except Exception:
        pass
    try:
        ch = logging.StreamHandler()
        ch.setFormatter(fmt)
        ch.setLevel(level)
        logger.addHandler(ch)
    except Exception:
        pass
    _LOG_CONFIGURED = True
    return logger


def get_logger(suffix: str = "") -> logging.Logger:
    return logging.getLogger(LOGGER_NAME + (("." + suffix) if suffix else ""))


# ---------------------------------------------------------------------------
# 时间
# ---------------------------------------------------------------------------
DAY_FMT = "%Y-%m-%d"


def now_ts() -> int:
    return int(time.time())


def today_str() -> str:
    return datetime.now().strftime(DAY_FMT)


def ts_to_day(ts: int | float) -> str:
    return datetime.fromtimestamp(int(ts)).strftime(DAY_FMT)


def ts_to_datetime(ts: int | float) -> datetime:
    return datetime.fromtimestamp(int(ts))


def day_to_date(day: str) -> date:
    return datetime.strptime(day, DAY_FMT).date()


def parse_day(day: str | None) -> str:
    if not day:
        return today_str()
    try:
        return datetime.strptime(day, DAY_FMT).strftime(DAY_FMT)
    except Exception:
        return today_str()


def day_bounds(day: str) -> tuple[int, int]:
    start = datetime.strptime(day, DAY_FMT)
    end = start + timedelta(days=1)
    return int(start.timestamp()), int(end.timestamp())


def add_days(day: str, n: int) -> str:
    return (day_to_date(day) + timedelta(days=n)).strftime(DAY_FMT)


def days_between(start: str, end: str) -> int:
    return (day_to_date(end) - day_to_date(start)).days


def date_range(start: str, end: str) -> list[str]:
    """含首尾的日期列表。"""
    d0, d1 = day_to_date(start), day_to_date(end)
    if d1 < d0:
        return []
    return [(d0 + timedelta(days=i)).strftime(DAY_FMT) for i in range((d1 - d0).days + 1)]


def last_days(n: int, end: str | None = None) -> list[str]:
    end_day = end or today_str()
    return date_range(add_days(end_day, -(n - 1)), end_day)


def weekday_cn(day: str) -> str:
    return "一二三四五六日"[day_to_date(day).weekday()]


def day_display(day: str) -> str:
    d = day_to_date(day)
    return f"{d.month}月{d.day}日 · 星期{weekday_cn(day)}"


def month_of(day: str) -> str:
    return day[:7]


def month_bounds(month: str) -> tuple[str, str]:
    """返回该月第一天与最后一天。month 形如 2026-12。"""
    try:
        year, mon = int(month[:4]), int(month[5:7])
    except Exception:
        today = date.today()
        year, mon = today.year, today.month
    first = date(year, mon, 1)
    if mon == 12:
        last = date(year, 12, 31)
    else:
        last = date(year, mon + 1, 1) - timedelta(days=1)
    return first.strftime(DAY_FMT), last.strftime(DAY_FMT)


def shift_month(month: str, delta: int) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    total = year * 12 + (mon - 1) + delta
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def month_display(month: str) -> str:
    return f"{int(month[:4])} 年 {int(month[5:7])} 月"


def week_bounds(day: str) -> tuple[str, str]:
    d = day_to_date(day)
    monday = d - timedelta(days=d.weekday())
    sunday = monday + timedelta(days=6)
    return monday.strftime(DAY_FMT), sunday.strftime(DAY_FMT)


def iso_week_label(day: str) -> str:
    d = day_to_date(day)
    year, week, _ = d.isocalendar()
    return f"{year}-W{week:02d}"


def week_from_label(label: str) -> tuple[str, str]:
    """把 2026-W50 转成周一到周日。"""
    try:
        year_part, week_part = label.split("-W")
        year, week = int(year_part), int(week_part)
        monday = date.fromisocalendar(year, week, 1)
        sunday = monday + timedelta(days=6)
        return monday.strftime(DAY_FMT), sunday.strftime(DAY_FMT)
    except Exception:
        start, end = week_bounds(today_str())
        return start, end


def year_bounds(year: int) -> tuple[str, str]:
    return f"{year:04d}-01-01", f"{year:04d}-12-31"


def parse_hhmm(value: str, default: tuple[int, int] = (22, 0)) -> tuple[int, int]:
    try:
        hh, mm = str(value).strip().split(":")
        return max(0, min(23, int(hh))), max(0, min(59, int(mm)))
    except Exception:
        return default


def minutes_since_midnight(ts: int) -> int:
    d = datetime.fromtimestamp(int(ts))
    return d.hour * 60 + d.minute


def floor_minute(ts: int) -> int:
    return int(ts) // 60 * 60


def fmt_hm(ts: int | None) -> str:
    if not ts:
        return "--:--"
    return datetime.fromtimestamp(int(ts)).strftime("%H:%M")


def fmt_datetime(ts: int | None) -> str:
    if not ts:
        return "--"
    return datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------------------
# 格式化
# ---------------------------------------------------------------------------
def fmt_duration(seconds: float | int, compact: bool = False) -> str:
    total = max(0, int(round(seconds or 0)))
    if total < 60:
        return f"{total} 秒" if not compact else f"{total}s"
    minutes = total // 60
    hours, mins = divmod(minutes, 60)
    if hours:
        if compact:
            return f"{hours}h{mins:02d}m"
        return f"{hours} 小时 {mins:02d} 分" if mins else f"{hours} 小时"
    return f"{mins} 分钟"


def fmt_number(n: float | int) -> str:
    n = n or 0
    if abs(n) >= 100000000:
        return f"{n / 100000000:.1f} 亿"
    if abs(n) >= 10000:
        return f"{n / 10000:.1f} 万"
    return str(int(n))


def fmt_percent(value: float, digits: int = 0) -> str:
    return f"{max(0.0, min(1.0, value)) * 100:.{digits}f}%"


def human_tokens(n: int) -> str:
    if n >= 10000:
        return f"{n / 10000:.1f} 万"
    return str(n)


def truncate(text: str, limit: int = 80, ellipsis: str = "…") -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: max(0, limit - 1)] + ellipsis


def clean_title(title: str) -> str:
    title = re.sub(r"\s+", " ", (title or "").strip())
    title = re.sub(r"[​‌‍﻿]", "", title)
    return title[:300]


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def sha1_text(text: str) -> str:
    return hashlib.sha1((text or "").encode("utf-8", "ignore")).hexdigest()


def stable_seed(*parts: Any) -> int:
    raw = "|".join(str(p) for p in parts)
    return int(hashlib.md5(raw.encode("utf-8", "ignore")).hexdigest()[:8], 16)


def pick(seq: Iterable[Any], seed: int) -> Any:
    items = list(seq)
    if not items:
        return None
    return random.Random(seed).choice(items)


def shuffled(seq: Iterable[Any], seed: int) -> list[Any]:
    items = list(seq)
    random.Random(seed).shuffle(items)
    return items


def is_url(text: str) -> bool:
    return bool(re.match(r"^(https?://|www\.)\S+$", (text or "").strip(), re.I))


def parse_json_loose(text: str) -> dict | None:
    """从可能含 Markdown 围栏或前后废话的文本中提取第一个 JSON 对象。"""
    if not text:
        return None
    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(cleaned):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(cleaned[idx:])
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None


def safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        try:
            return int(float(value))
        except Exception:
            return default


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


# ---------------------------------------------------------------------------
# 文件
# ---------------------------------------------------------------------------
def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def read_text(path: Path, default: str = "") -> str:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return default


def file_size_display(size: int) -> str:
    size = max(0, int(size or 0))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size} B"


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
@dataclass
class HttpResponse:
    status: int
    content: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)
    url: str = ""

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def text(self, encoding: str | None = None) -> str:
        if encoding:
            return self.content.decode(encoding, "replace")
        m = re.search(r"charset=([\w-]+)", self.headers.get("Content-Type", ""), re.I)
        return self.content.decode(m.group(1) if m else "utf-8", "replace")

    def json(self) -> Any:
        return json.loads(self.text())


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "FloatingJournal/1.1 (+local; privacy-first) AppleWebKit/537.36"
)


def http_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    json_body: Any = None,
    data: bytes | None = None,
    timeout: tuple[float, float] | float = (10, 60),
    retries: int = 2,
) -> HttpResponse:
    """带退避重试的同步 HTTP。requests 存在时优先使用。"""
    logger = get_logger("http")
    merged_headers = {"User-Agent": USER_AGENT}
    if headers:
        merged_headers.update(headers)
    body: bytes | None = data
    if json_body is not None:
        body = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        merged_headers.setdefault("Content-Type", "application/json; charset=utf-8")

    if isinstance(timeout, (int, float)):
        timeout = (float(timeout), float(timeout))
    last_error: Exception | None = None

    for attempt in range(max(1, retries + 1)):
        try:
            if _requests is not None:
                resp = _requests.request(
                    method.upper(),
                    url,
                    headers=merged_headers,
                    data=body,
                    timeout=timeout,
                    allow_redirects=True,
                )
                result = HttpResponse(
                    status=resp.status_code,
                    content=resp.content,
                    headers=dict(resp.headers),
                    url=resp.url,
                )
            else:
                req = urllib.request.Request(
                    url, data=body, headers=merged_headers, method=method.upper()
                )
                try:
                    with urllib.request.urlopen(req, timeout=timeout[1]) as resp:
                        result = HttpResponse(
                            status=getattr(resp, "status", 200),
                            content=resp.read(),
                            headers=dict(resp.headers),
                            url=resp.geturl(),
                        )
                except urllib.error.HTTPError as exc:
                    result = HttpResponse(
                        status=exc.code,
                        content=exc.read(),
                        headers=dict(exc.headers or {}),
                        url=url,
                    )
            if result.status >= 500 and attempt < retries:
                time.sleep(1.2 * (2**attempt))
                continue
            return result
        except Exception as exc:  # 网络异常
            last_error = exc
            if attempt < retries:
                delay = 1.2 * (2**attempt)
                logger.warning("HTTP %s 失败（%s），%.1fs 后重试", url, exc, delay)
                time.sleep(delay)
                continue
            break
    raise RuntimeError(f"HTTP {method.upper()} {url} 失败: {last_error}")


def http_get_json(url: str, timeout: float = 20) -> tuple[dict | list | None, int]:
    resp = http_request("GET", url, timeout=(10, timeout), retries=2)
    if not resp.ok:
        return None, resp.status
    try:
        return resp.json(), resp.status
    except Exception:
        return None, resp.status


def http_post_json(
    url: str,
    payload: Any,
    headers: dict[str, str] | None = None,
    timeout: float = 90,
) -> tuple[dict | list | None, int, str]:
    resp = http_request(
        "POST", url, headers=headers, json_body=payload, timeout=(15, timeout), retries=2
    )
    try:
        return resp.json(), resp.status, ""
    except Exception:
        return None, resp.status, resp.text()[:500]


def download_bytes(url: str, timeout: float = 180) -> tuple[bytes | None, str]:
    resp = http_request("GET", url, timeout=(15, timeout), retries=2)
    if not resp.ok:
        return None, f"HTTP {resp.status}"
    return resp.content, ""


# ---------------------------------------------------------------------------
# PNG 编码（纯标准库）
# ---------------------------------------------------------------------------
def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def write_png(path: Path, width: int, height: int, rgb: bytes) -> None:
    """rgb 为宽*高*3 字节。使用 filter=0，兼顾速度与体积。"""
    expected = width * height * 3
    if len(rgb) != expected:
        raise ValueError(f"像素字节数不匹配: {len(rgb)} != {expected}")
    row_len = width * 3
    raw = bytearray((row_len + 1) * height)
    for y in range(height):
        src = y * row_len
        dst = y * (row_len + 1)
        raw[dst] = 0
        raw[dst + 1 : dst + 1 + row_len] = rgb[src : src + row_len]
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + _png_chunk(b"IEND", b"")
    )
    atomic_write_bytes(path, png)
