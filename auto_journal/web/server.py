"""本地 Web 服务：JSON API、静态资源、媒体与任务队列。仅监听回环地址。"""
from __future__ import annotations

import gzip
import json
import mimetypes
import os
import re
import shutil
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from ..agent import AgentStore, create_agent
from ..config import APP_NAME, APP_VERSION
from ..context import AppContext
from ..extras import ask as ask_ext
from ..extras import desktop
from ..extras import insights as insights_ext
from ..report import achievements as achievements_report
from ..report import capsules as capsules_report
from ..report import journal as journal_report
from ..report import monthly as monthly_report
from ..report import weekly as weekly_report
from ..report import yearly as yearly_report
from ..report.stats import daily as daily_stats
from ..report.stats import daily_series, heatmap
from ..utils import (
    add_days,
    day_display,
    fmt_hm,
    get_logger,
    iso_week_label,
    now_ts,
    parse_day,
    shift_month,
    today_str,
)
from . import markdown as markdown_renderer

logger = get_logger("web")


class TTLCache:
    def __init__(self, ttl: float = 20, maxsize: int = 64):
        self.ttl = ttl
        self.maxsize = maxsize
        self._lock = threading.Lock()
        self._data: dict[str, tuple[float, object]] = {}

    def get(self, key: str):
        now = time.time()
        with self._lock:
            item = self._data.get(key)
            if not item:
                return None
            expires, value = item
            if expires < now:
                self._data.pop(key, None)
                return None
            return value

    def set(self, key: str, value, ttl: float | None = None) -> None:
        with self._lock:
            if len(self._data) >= self.maxsize:
                oldest = min(self._data.items(), key=lambda kv: kv[1][0])[0]
                self._data.pop(oldest, None)
            self._data[key] = (time.time() + (ttl if ttl is not None else self.ttl), value)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


class WebApp:
    def __init__(self, ctx: AppContext):
        self.ctx = ctx
        self.static_dir = Path(__file__).resolve().parent / "static"
        self.cache = TTLCache(ttl=20, maxsize=96)
        self.text_cache: dict[str, tuple[float, str]] = {}
        self.text_lock = threading.Lock()
        self.started_ts = now_ts()

    def read_cached_text(self, path: Path) -> str:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return ""
        key = str(path)
        with self.text_lock:
            cached = self.text_cache.get(key)
            if cached and cached[0] == mtime:
                return cached[1]
            if len(self.text_cache) > 400:
                self.text_cache.clear()
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        with self.text_lock:
            self.text_cache[key] = (mtime, text)
        return text


SETTINGS_ALLOWED: dict[str, type] = {
    "app.nickname": str,
    "user.city": str,
    "user.lat": float,
    "user.lon": float,
    "schedule.daily_time": str,
    "schedule.weather_time": str,
    "schedule.monthly_day": int,
    "schedule.monthly_time": str,
    "schedule.weekly_report": bool,
    "schedule.weekly_time": str,
    "schedule.yearly_report": bool,
    "schedule.night_reminder": bool,
    "schedule.night_reminder_time": str,
    "schedule.sit_reminder_minutes": int,
    "ai.provider": str,
    "ai.base_url": str,
    "ai.model": str,
    "ai.api_key": str,
    "ai.temperature": float,
    "image.provider": str,
    "image.base_url": str,
    "image.model": str,
    "image.api_key": str,
    "agent.enabled": bool,
    "agent.backend": str,
    "agent.mode": str,
    "agent.confirm_write": bool,
    "agent.memory": bool,
    "agent.max_steps": int,
    "agent.max_tokens": int,
    "agent.autonomous_daily": bool,
    "agent.claude_command": str,
    "agent.claude_model": str,
    "agent.claude_timeout": int,
    "agent.claude_max_budget_usd": float,
    "agent.claude_allowed_tools": str,
    "features.tts": bool,
    "features.wallpaper": bool,
    "features.achievements": bool,
    "features.share_card": bool,
    "features.time_capsule": bool,
    "features.daily_soundtrack": bool,
    "features.journal_notify": bool,
    "collect.clipboard": bool,
    "collect.keyboard_counter": bool,
    "collect.idle_threshold": int,
    "collect.clipboard_min_chars": int,
    "collect.clipboard_max_chars": int,
    "collect.blocked_apps": list,
    "collect.private_apps": list,
    "collect.blocked_title_keywords": list,
    "collect.screenshot_dirs": list,
    "storage.keep_days": int,
}

RESTART_SETTINGS = {
    "collect.clipboard",
    "collect.keyboard_counter",
}


def _parse_bool(value) -> bool:
    """布尔设置接受 JSON 布尔，也接受 "true"/"false"/"1"/"0" 字符串。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "1", "yes", "on"):
            return True
        if text in ("false", "0", "no", "off"):
            return False
        raise ValueError("需要布尔值 true / false")
    return bool(value)


class JournalHandler(BaseHTTPRequestHandler):
    app: WebApp
    protocol_version = "HTTP/1.1"
    server_version = f"FushouJournal/{APP_VERSION}"

    # ------------------------------------------------------------------
    # 基础响应
    # ------------------------------------------------------------------
    def log_message(self, fmt: str, *args) -> None:
        logger.debug("HTTP %s - %s", self.address_string(), fmt % args)

    def _send_bytes(
        self,
        body: bytes,
        content_type: str,
        status: int = 200,
        *,
        cache_control: str = "no-store",
        compress: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        try:
            if compress and len(body) >= 1024:
                accept = self.headers.get("Accept-Encoding", "")
                if "gzip" in accept.lower():
                    body = gzip.compress(body, 6)
                    extra_headers = dict(extra_headers or {})
                    extra_headers["Content-Encoding"] = "gzip"
                    extra_headers["Vary"] = "Accept-Encoding"
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache_control)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; media-src 'self'; "
                "style-src 'self' 'unsafe-inline'; script-src 'self'; "
                "connect-src 'self'; font-src 'self'; object-src 'none'; "
                "base-uri 'none'; frame-ancestors 'none'",
            )
            for key, value in (extra_headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_json(self, data, status: int = 200) -> None:
        body = json.dumps(
            {"ok": True, "data": data}, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        self._send_bytes(
            body,
            "application/json; charset=utf-8",
            status,
            cache_control="no-store",
            compress=True,
        )

    def _send_error(self, message: str, status: int = 400) -> None:
        body = json.dumps(
            {"ok": False, "error": message}, ensure_ascii=False
        ).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status)

    def _not_found(self, message: str = "没有找到这个页面") -> None:
        self._send_error(message, 404)

    def _read_json_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > 1024 * 1024:
            raise ValueError("请求体过大")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ValueError(f"JSON 解析失败: {exc}")
        if not isinstance(payload, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return payload

    @staticmethod
    def _query(query: dict, name: str, default=None):
        values = query.get(name)
        return values[0] if values else default

    # ------------------------------------------------------------------
    # 路由
    # ------------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        try:
            self._handle_get()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            logger.error("GET 异常: %s", traceback.format_exc(limit=6))
            try:
                self._send_error("服务出错了，请查看日志。", 500)
            except Exception:
                pass

    def do_POST(self) -> None:  # noqa: N802
        try:
            self._handle_post()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            logger.error("POST 异常: %s", traceback.format_exc(limit=6))
            try:
                self._send_error("服务出错了，请查看日志。", 500)
            except Exception:
                pass

    def _local_request(self) -> bool:
        """默认只监听回环时，拒绝非本机 Host / Origin，防 DNS rebinding 与跨站读取。"""
        bind_host = str(self.app.ctx.config.get("web.host", "127.0.0.1") or "").strip().lower()
        if bind_host not in ("127.0.0.1", "localhost", "::1"):
            return True
        loopback = ("127.0.0.1", "localhost", "::1")

        def _endpoint(value: str) -> tuple[str, int] | None:
            try:
                parsed = urlparse(value)
                hostname = (parsed.hostname or "").lower()
                if hostname not in loopback:
                    return None
                port = parsed.port or (443 if parsed.scheme == "https" else 80)
                return hostname, port
            except ValueError:
                return None

        host_raw = self.headers.get("Host") or ""
        host_endpoint = _endpoint("//" + host_raw)
        if host_endpoint is None:
            return False
        origin = self.headers.get("Origin")
        if origin:
            origin_endpoint = _endpoint(origin)
            # Origin 的端口也要与 Host 一致，挡住本机其它网页的 CSRF
            if origin_endpoint is None or origin_endpoint[1] != host_endpoint[1]:
                return False
        return True

    def _handle_get(self) -> None:
        if not self._local_request():
            self._send_error("仅允许从本机访问。", 403)
            return
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query, keep_blank_values=True)
        if path in ("/", "/index.html"):
            self._serve_static("index.html", no_cache=True)
            return
        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path.startswith("/static/"):
            self._serve_static(path[len("/static/") :])
            return
        if path.startswith("/covers/"):
            name = Path(path[len("/covers/") :]).name
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.(png|jpg|jpeg|webp)", name):
                self._not_found()
                return
            target = self.app.ctx.config.covers_dir / name
            self._serve_media(target, mimetypes.guess_type(name)[0] or "image/png")
            return
        if path.startswith("/reports/"):
            name = Path(path[len("/reports/") :]).name
            if not re.fullmatch(r"\d{4}-\d{2}-share\.svg", name):
                self._not_found()
                return
            target = self.app.ctx.config.reports_dir / name
            self._serve_media(target, "image/svg+xml")
            return
        if path.startswith("/audio/"):
            name = Path(path[len("/audio/") :]).name
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.wav", name):
                self._not_found()
                return
            target = self.app.ctx.config.journal_dir / "audio" / name
            self._serve_media(target, "audio/wav")
            return
        if path.startswith("/api/"):
            self._api_get(path, query)
            return
        self._not_found()

    def _handle_post(self) -> None:
        if not self._local_request():
            self._send_error("仅允许从本机访问。", 403)
            return
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if not path.startswith("/api/"):
            self._not_found()
            return
        self._api_post(path)

    # ------------------------------------------------------------------
    # 静态与媒体
    # ------------------------------------------------------------------
    def _serve_static(self, rel: str, no_cache: bool = False) -> None:
        base = self.app.static_dir.resolve()
        target = (base / rel).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            self._not_found()
            return
        if not target.is_file():
            self._not_found()
            return
        try:
            stat = target.stat()
        except OSError:
            self._not_found()
            return
        etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache" if no_cache else "public, max-age=3600")
            self.end_headers()
            return
        mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix in (".js",):
            mime = "application/javascript; charset=utf-8"
        elif target.suffix in (".css",):
            mime = "text/css; charset=utf-8"
        elif target.suffix in (".html",):
            mime = "text/html; charset=utf-8"
        elif target.suffix in (".svg",):
            mime = "image/svg+xml"
        try:
            body = target.read_bytes()
        except OSError:
            self._not_found()
            return
        self._send_bytes(
            body,
            mime,
            cache_control="no-cache" if no_cache else "public, max-age=3600",
            extra_headers={"ETag": etag},
        )

    def _serve_media(self, path: Path, content_type: str, attachment_name: str = "") -> None:
        try:
            if not path.is_file():
                self._not_found()
                return
            body = path.read_bytes()
        except OSError:
            self._not_found()
            return
        filename = re.sub(r"[^\x20-\x7e]", "_", attachment_name or path.name)
        disposition = "attachment" if attachment_name else "inline"
        headers = {"Content-Disposition": f'{disposition}; filename="{filename}"'}
        self._send_bytes(
            body,
            content_type,
            cache_control="private, max-age=3600",
            extra_headers=headers,
        )

    def _screenshot_allowed(self, path: Path) -> bool:
        resolved = path.resolve()
        for directory in self.app.ctx.config.screenshot_dirs():
            try:
                resolved.relative_to(directory.resolve())
                return True
            except (ValueError, OSError):
                continue
        return False

    # ------------------------------------------------------------------
    # GET API
    # ------------------------------------------------------------------
    def _api_get(self, path: str, query: dict) -> None:
        ctx = self.app.ctx

        if path == "/api/status":
            self._api_status()
            return
        if path == "/api/overview":
            day = parse_day(self._query(query, "date"))
            self._api_overview(day)
            return
        if path == "/api/trends":
            try:
                days = max(7, min(365, int(self._query(query, "days", "30"))))
            except ValueError:
                days = 30
            self._api_trends(days)
            return
        if path == "/api/heatmap":
            try:
                year = int(self._query(query, "year", str(time.localtime().tm_year)))
            except ValueError:
                year = time.localtime().tm_year
            year = max(2000, min(2100, year))
            key = f"heatmap:{year}"
            cached = self.app.cache.get(key)
            if cached is not None:
                self._send_json(cached)
                return
            data = heatmap(ctx, year)
            self.app.cache.set(key, data, ttl=120)
            self._send_json(data)
            return
        if path == "/api/journals":
            self._api_journals(query)
            return
        if path == "/api/journal":
            self._api_journal(query)
            return
        if path == "/api/journal/raw":
            self._api_journal_raw(query)
            return
        if path == "/api/reports":
            self._api_reports(query)
            return
        if path == "/api/report":
            self._api_report(query)
            return
        if path == "/api/report/raw":
            self._api_report_raw(query)
            return
        if path == "/api/sharecard":
            self._api_sharecard(query)
            return
        if path == "/api/gallery":
            self._api_gallery(query)
            return
        if path == "/api/media/screenshot":
            self._api_screenshot(query)
            return
        if path == "/api/media/cover":
            self._api_cover(query)
            return
        if path == "/api/quotes":
            self._api_quotes(query)
            return
        if path == "/api/achievements":
            key = "achievements"
            cached = self.app.cache.get(key)
            if cached is None:
                cached = {"badges": achievements_report.list_badges(ctx)}
                self.app.cache.set(key, cached, ttl=30)
            self._send_json(cached)
            return
        if path == "/api/insights":
            try:
                days = max(7, min(365, int(self._query(query, "days", "30"))))
            except ValueError:
                days = 30
            key = f"insights:{days}"
            cached = self.app.cache.get(key)
            if cached is not None:
                self._send_json(cached)
                return
            data = insights_ext.build(ctx, days)
            self.app.cache.set(key, data, ttl=60)
            self._send_json(data)
            return
        if path == "/api/search":
            self._api_search(query)
            return
        if path == "/api/agent/memory":
            try:
                rows = AgentStore(ctx.db).recent_memory(limit=30)
            except Exception as exc:
                logger.debug("读取代理记忆失败: %s", exc)
                rows = []
            self._send_json(
                {
                    "memories": [
                        {
                            "id": row.get("id"),
                            "kind": row.get("kind"),
                            "text": row.get("text"),
                            "tags": row.get("tags"),
                            "importance": row.get("importance"),
                            "updated_ts": row.get("updated_ts"),
                        }
                        for row in rows
                    ]
                }
            )
            return
        if path == "/api/capsules":
            self._api_capsules()
            return
        if path == "/api/jobs":
            self._send_json({"jobs": ctx.runtime.jobs.list(limit=20)})
            return
        if re.fullmatch(r"/api/jobs/[0-9a-f]+", path):
            job_id = path.rsplit("/", 1)[-1]
            job = ctx.runtime.jobs.get(job_id)
            if not job:
                self._not_found("任务不存在或已过期")
                return
            self._send_json(job)
            return
        if path == "/api/logs":
            try:
                lines = max(10, min(400, int(self._query(query, "lines", "80"))))
            except ValueError:
                lines = 80
            self._api_logs(lines)
            return
        if path == "/api/settings":
            self._send_json({"config": self._public_config()})
            return
        if path == "/api/version":
            self._send_json({"name": APP_NAME, "version": APP_VERSION})
            return
        self._not_found("接口不存在")

    def _public_config(self) -> dict:
        cfg = self.app.ctx.config
        return {
            "app": {
                "name": APP_NAME,
                "version": APP_VERSION,
                "nickname": cfg.get("app.nickname", "你"),
            },
            "user": {
                "city": cfg.get("user.city", ""),
                "lat": cfg.get("user.lat", 0),
                "lon": cfg.get("user.lon", 0),
            },
            "schedule": cfg.get("schedule", {}),
            "features": cfg.get("features", {}),
            "ai": {
                "provider": cfg.get("ai.provider", "offline"),
                "base_url": cfg.get("ai.base_url", ""),
                "model": cfg.get("ai.model", ""),
                "temperature": cfg.get("ai.temperature", 0.85),
                "key_set": bool(str(cfg.get("ai.api_key", "")).strip()),
                "ready": cfg.llm_ready(),
            },
            "image": {
                "provider": cfg.get("image.provider", "agent"),
                "base_url": cfg.get("image.base_url", ""),
                "model": cfg.get("image.model", ""),
                "key_set": bool(str(cfg.get("image.api_key", "")).strip()),
                "effective": cfg.image_ready(),
            },
            "agent": {
                "backend": cfg.get("agent.backend", "builtin"),
                "ready": (
                    bool(
                        shutil.which(
                            str(cfg.get("agent.claude_command", "claude") or "claude")
                        )
                    )
                    if str(cfg.get("agent.backend", "builtin")).lower()
                    in ("claude-code", "claude_code", "claude")
                    else cfg.llm_ready()
                ),
                "mode": cfg.get("agent.mode", "assistant"),
                "confirm_write": cfg.get("agent.confirm_write", True),
                "memory": cfg.get("agent.memory", True),
                "max_steps": cfg.get("agent.max_steps", 8),
                "enabled": cfg.get("agent.enabled", True),
                "autonomous_daily": cfg.get("agent.autonomous_daily", False),
                "claude_command": cfg.get("agent.claude_command", "claude"),
                "claude_model": cfg.get("agent.claude_model", ""),
                "claude_timeout": cfg.get("agent.claude_timeout", 900),
                "claude_max_budget_usd": cfg.get("agent.claude_max_budget_usd", 0),
                "claude_allowed_tools": cfg.get(
                    "agent.claude_allowed_tools",
                    "Read,Write,Edit,Glob,Grep,Bash(python -m auto_journal *)",
                ),
            },
            "collect": {
                "clipboard": cfg.get("collect.clipboard", True),
                "keyboard_counter": cfg.get("collect.keyboard_counter", True),
                "idle_threshold": cfg.get("collect.idle_threshold", 90),
                "clipboard_min_chars": cfg.get("collect.clipboard_min_chars", 8),
                "clipboard_max_chars": cfg.get("collect.clipboard_max_chars", 500),
                "blocked_apps": cfg.get("collect.blocked_apps", []),
                "private_apps": cfg.get("collect.private_apps", []),
                "blocked_title_keywords": cfg.get("collect.blocked_title_keywords", []),
                "screenshot_dirs": [str(x) for x in cfg.get("collect.screenshot_dirs", [])],
            },
            "storage": {
                "keep_days": cfg.get("storage.keep_days", 0),
                "data_dir": str(cfg.data_dir),
                "journal_dir": str(cfg.journal_dir),
            },
            "web": {"host": cfg.get("web.host", "127.0.0.1"), "port": cfg.get("web.port", 8765)},
        }

    def _api_status(self) -> None:
        ctx = self.app.ctx
        db = ctx.db
        now = now_ts()
        heartbeats = db.heartbeats()
        for value in heartbeats.values():
            try:
                value["online"] = (
                    now - int(value.get("ts") or 0) < 120
                    and str(value.get("state") or "running") not in ("stopped", "error")
                )
            except Exception:
                value["online"] = False
        today = today_str()
        journal = db.get_journal(today)
        journal_card = None
        if journal:
            journal_card = {
                "day": journal.get("day"),
                "title": journal.get("title"),
                "mood": journal.get("mood"),
                "mood_score": journal.get("mood_score"),
                "cover": journal.get("cover"),
                "summary": journal.get("summary"),
                "source": (journal.get("extra") or {}).get("source", ""),
                "path_exists": bool(journal.get("path"))
                and Path(str(journal.get("path"))).is_file(),
            }
        data = {
            "app": {
                "name": APP_NAME,
                "version": APP_VERSION,
                "now": now,
                "server_time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "uptime_seconds": max(0, now - self.app.started_ts),
                "platform": sys.platform,
            },
            "config": self._public_config(),
            "paths": ctx.config.expanded_snapshot(),
            "database": {
                "counts": db.counts(),
                "size": db.db_size(),
            },
            "heartbeats": heartbeats,
            "runtime": ctx.runtime.status.snapshot(),
            "today": {"day": today, "journal": journal_card},
            "jobs": ctx.runtime.jobs.list(limit=6),
            "llm": {
                "ready": ctx.config.llm_ready(),
                "provider": ctx.config.get("ai.provider", "offline"),
                "model": ctx.config.get("ai.model", ""),
            },
            "image": {
                "provider": ctx.config.get("image.provider", "agent"),
                "effective": ctx.config.image_ready(),
            },
        }
        self._send_json(data)

    def _api_overview(self, day: str) -> None:
        ctx = self.app.ctx
        is_today = day == today_str()
        key = f"overview:{day}:{is_today}"
        cached = self.app.cache.get(key)
        if cached is not None:
            self._send_json(cached)
            return
        stats = daily_stats(ctx, day)
        shots = stats.get("screenshots") or {}
        if isinstance(shots, dict) and shots.get("items"):
            stats["screenshots"] = {
                **shots,
                "items": [
                    {"id": item.get("id"), "ts": item.get("ts"), "hm": item.get("hm")}
                    for item in shots.get("items") or []
                ],
            }
        quotes = stats.get("quotes") or {}
        if isinstance(quotes, dict) and quotes.get("items"):
            stats["quotes"] = {
                **quotes,
                "items": [
                    {
                        "id": item.get("id"),
                        "text": item.get("text"),
                        "ts": item.get("ts"),
                        "hm": item.get("hm"),
                        "app": item.get("app"),
                    }
                    for item in quotes.get("items") or []
                ],
            }
        if isinstance(stats.get("apps"), list):
            stats["apps"] = [
                {k: v for k, v in item.items() if k not in ("title", "last_title", "exe")}
                for item in stats["apps"]
            ]
        journal_row = ctx.db.get_journal(day)
        journal = None
        if journal_row:
            journal = {
                "day": journal_row.get("day"),
                "title": journal_row.get("title"),
                "mood": journal_row.get("mood"),
                "mood_score": journal_row.get("mood_score"),
                "tags": journal_row.get("tags") or [],
                "summary": journal_row.get("summary"),
                "cover": journal_row.get("cover"),
                "created_ts": journal_row.get("created_ts"),
                "status": journal_row.get("status"),
                "extra": {
                    "source": (journal_row.get("extra") or {}).get("source", ""),
                    "cover_provider": (journal_row.get("extra") or {}).get(
                        "cover_provider", ""
                    ),
                    "sound": (journal_row.get("extra") or {}).get("sound", ""),
                    "sound_title": (journal_row.get("extra") or {}).get(
                        "sound_title", ""
                    ),
                    "sound_provider": (journal_row.get("extra") or {}).get(
                        "sound_provider", ""
                    ),
                },
            }
        capsules = []
        if is_today:
            capsules = [
                {
                    "id": c.get("id"),
                    "open_day": c.get("open_day"),
                    "content": c.get("content"),
                    "created_ts": c.get("created_ts"),
                }
                for c in capsules_report.due(ctx, day)
            ]
        live = {
            "privacy": ctx.runtime.status.get("privacy"),
            "window": ctx.runtime.status.get("window"),
            "activity": ctx.runtime.status.get("activity"),
            "music": ctx.runtime.status.get("music"),
        }
        data = {
            "date": day,
            "display": day_display(day),
            "is_today": is_today,
            "stats": stats,
            "journal": journal,
            "has_journal": bool(journal and journal.get("status") == "ok"),
            "capsules": capsules,
            "live": live,
        }
        self.app.cache.set(key, data, ttl=15 if is_today else 120)
        self._send_json(data)

    def _api_trends(self, days: int) -> None:
        key = f"trends:{days}"
        cached = self.app.cache.get(key)
        if cached is not None:
            self._send_json(cached)
            return
        end = today_str()
        start = add_days(end, -(days - 1))
        series = daily_series(self.app.ctx, start, end)
        data = {"days": days, "start": start, "end": end, "series": series}
        self.app.cache.set(key, data, ttl=30)
        self._send_json(data)

    def _api_journals(self, query: dict) -> None:
        ctx = self.app.ctx
        month = self._query(query, "month")
        if month and not re.fullmatch(r"\d{4}-\d{2}", month):
            month = None
        try:
            limit = max(10, min(5000, int(self._query(query, "limit", "500"))))
        except ValueError:
            limit = 500
        rows = ctx.db.list_journals(month, limit=limit)
        journals = [
            {
                "day": row.get("day"),
                "title": row.get("title"),
                "mood": row.get("mood"),
                "mood_score": row.get("mood_score"),
                "tags": row.get("tags") or [],
                "summary": row.get("summary"),
                "cover": row.get("cover"),
                "created_ts": row.get("created_ts"),
                "status": row.get("status"),
                "error": row.get("error") or "",
                "source": (row.get("extra") or {}).get("source", ""),
            }
            for row in rows
        ]
        self._send_json(
            {
                "month": month or "",
                "months": ctx.db.journal_months(),
                "journals": journals,
            }
        )

    def _api_journal(self, query: dict) -> None:
        ctx = self.app.ctx
        day = parse_day(self._query(query, "date"))
        row = ctx.db.get_journal(day)
        if not row:
            self._not_found("这一天还没有手账")
            return
        raw_path = str(row.get("path") or "")
        path = Path(raw_path) if raw_path else None
        text = self.app.read_cached_text(path) if path and path.is_file() else ""
        meta = {
            "day": row.get("day"),
            "title": row.get("title"),
            "mood": row.get("mood"),
            "mood_score": row.get("mood_score"),
            "tags": row.get("tags") or [],
            "summary": row.get("summary"),
            "cover": row.get("cover"),
            "created_ts": row.get("created_ts"),
            "status": row.get("status"),
            "error": row.get("error") or "",
            "extra": row.get("extra") or {},
        }
        self._send_json(
            {
                "meta": meta,
                "markdown": text,
                "html": markdown_renderer.render(text) if text else "",
            }
        )

    def _api_journal_raw(self, query: dict) -> None:
        ctx = self.app.ctx
        day = parse_day(self._query(query, "date"))
        row = ctx.db.get_journal(day)
        if not row:
            self._not_found("这一天还没有手账")
            return
        path = Path(row.get("path") or "").resolve()
        journal_dir = ctx.config.journal_dir.resolve()
        try:
            path.relative_to(journal_dir)
        except ValueError:
            self._not_found()
            return
        if not path.is_file():
            self._not_found("手账文件不存在")
            return
        body = path.read_bytes()
        self._send_bytes(
            body,
            "text/markdown; charset=utf-8",
            cache_control="no-store",
            extra_headers={"Content-Disposition": f'attachment; filename="{day}.md"'},
        )

    def _api_reports(self, query: dict) -> None:
        ctx = self.app.ctx
        kind = self._query(query, "kind")
        if kind not in ("monthly", "weekly", "yearly"):
            kind = None
        rows = ctx.db.list_reports(kind, limit=120)
        reports = []
        for row in rows:
            extra = row.get("extra") or {}
            sharecard = str(extra.get("sharecard") or "")
            sharecard_file = (
                ctx.config.reports_dir / Path(sharecard).name if sharecard else None
            )
            reports.append(
                {
                    "id": row.get("id"),
                    "kind": row.get("kind"),
                    "period": row.get("period"),
                    "created_ts": row.get("created_ts"),
                    "mood_score": row.get("mood_score"),
                    "title": extra.get("title", ""),
                    "summary": extra.get("summary", ""),
                    "highlights": extra.get("highlights", []),
                    "source": extra.get("source", ""),
                    "sharecard": sharecard,
                    "has_sharecard": bool(sharecard_file and sharecard_file.is_file()),
                }
            )
        self._send_json({"reports": reports, "kind": kind or "all"})

    def _api_report(self, query: dict) -> None:
        ctx = self.app.ctx
        kind = self._query(query, "kind", "monthly")
        period = self._query(query, "period", "")
        if kind not in ("monthly", "weekly", "yearly"):
            self._send_error("报告类型无效")
            return
        if kind == "monthly":
            if not re.fullmatch(r"\d{4}-\d{2}", period or ""):
                self._send_error("月份格式应为 YYYY-MM")
                return
        elif kind == "weekly":
            if not re.fullmatch(r"\d{4}-W\d{2}", period or ""):
                self._send_error("周格式应为 YYYY-Www")
                return
        else:
            if not re.fullmatch(r"\d{4}", period or ""):
                self._send_error("年份格式应为 YYYY")
                return
        row = ctx.db.get_report(kind, period)
        if not row:
            self._not_found("这份报告还没有生成")
            return
        raw_path = str(row.get("path") or "")
        path = Path(raw_path) if raw_path else None
        text = self.app.read_cached_text(path) if path and path.is_file() else ""
        extra = row.get("extra") or {}
        sharecard = str(extra.get("sharecard") or "")
        sharecard_url = ""
        if sharecard:
            candidate = ctx.config.reports_dir / Path(sharecard).name
            if candidate.exists():
                sharecard_url = f"/api/sharecard?period={period}"
        self._send_json(
            {
                "meta": {
                    "kind": kind,
                    "period": period,
                    "created_ts": row.get("created_ts"),
                    "mood_score": row.get("mood_score"),
                    "extra": extra,
                    "sharecard": sharecard,
                    "sharecard_url": sharecard_url,
                },
                "markdown": text,
                "html": markdown_renderer.render(text) if text else "",
            }
        )

    def _api_report_raw(self, query: dict) -> None:
        kind = self._query(query, "kind", "monthly")
        period = self._query(query, "period", "")
        if kind not in ("monthly", "weekly", "yearly"):
            self._not_found()
            return
        row = self.app.ctx.db.get_report(kind, period)
        if not row:
            self._not_found("这份报告还没有生成")
            return
        path = Path(row.get("path") or "").resolve()
        reports_dir = self.app.ctx.config.reports_dir.resolve()
        try:
            path.relative_to(reports_dir)
        except ValueError:
            self._not_found()
            return
        if not path.is_file():
            self._not_found("报告文件不存在")
            return
        self._send_bytes(
            path.read_bytes(),
            "text/markdown; charset=utf-8",
            cache_control="no-store",
            extra_headers={
                "Content-Disposition": f'attachment; filename="{kind}-{period}.md"'
            },
        )

    def _api_sharecard(self, query: dict) -> None:
        period = self._query(query, "period", "")
        if not re.fullmatch(r"\d{4}-\d{2}", period or ""):
            self._not_found()
            return
        path = self.app.ctx.config.reports_dir / f"{period}-share.svg"
        if not path.is_file():
            self._not_found("分享卡还没有生成")
            return
        self._serve_media(path, "image/svg+xml", attachment_name="")

    def _api_gallery(self, query: dict) -> None:
        ctx = self.app.ctx
        day = parse_day(self._query(query, "date"))
        rows = ctx.db.screenshots_for_day(day)
        self._send_json(
            {
                "date": day,
                "count": len(rows),
                "items": [
                    {
                        "id": row.get("id"),
                        "hm": fmt_hm(row.get("ts")),
                        "ts": row.get("ts"),
                        "size": row.get("size"),
                    }
                    for row in rows
                ],
            }
        )

    def _api_screenshot(self, query: dict) -> None:
        try:
            shot_id = int(self._query(query, "id", "0"))
        except ValueError:
            self._not_found()
            return
        row = self.app.ctx.db.screenshot_by_id(shot_id)
        if not row:
            self._not_found("截图记录不存在")
            return
        path = Path(row.get("path") or "")
        if not path.is_file() or not self._screenshot_allowed(path):
            self._not_found("截图文件不存在或不在允许目录")
            return
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        self._serve_media(path, mime)

    def _api_cover(self, query: dict) -> None:
        day = self._query(query, "date", today_str())
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day or ""):
            self._not_found()
            return
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            path = self.app.ctx.config.covers_dir / f"{day}{ext}"
            if path.is_file():
                mime = mimetypes.guess_type(path.name)[0] or "image/png"
                self._serve_media(path, mime)
                return
        self._not_found("这一天还没有封面")

    def _api_quotes(self, query: dict) -> None:
        ctx = self.app.ctx
        try:
            limit = max(10, min(500, int(self._query(query, "limit", "200"))))
        except ValueError:
            limit = 200
        try:
            days = max(1, min(3650, int(self._query(query, "days", "180"))))
        except ValueError:
            days = 180
        key = f"quotes:{limit}:{days}"
        cached = self.app.cache.get(key)
        if cached is not None:
            self._send_json(cached)
            return
        end = today_str()
        start = add_days(end, -(days - 1))
        quotes: list[dict] = []
        for row in ctx.db.clipboard_between(start, end, limit=limit):
            quotes.append(
                {
                    "text": row.get("text", ""),
                    "day": row.get("day"),
                    "kind": "clipboard",
                    "app": row.get("app", ""),
                    "ts": row.get("ts"),
                }
            )
        for row in ctx.db.list_journals(limit=300):
            journal_day = str(row.get("day") or "")
            if not journal_day or journal_day < start or journal_day > end:
                continue
            extra = row.get("extra") or {}
            quote = str(extra.get("quote") or "").strip()
            if quote:
                quotes.append(
                    {
                        "text": quote,
                        "day": row.get("day"),
                        "kind": "journal",
                        "mood": row.get("mood"),
                        "ts": row.get("created_ts"),
                    }
                )
        quotes.sort(key=lambda item: (str(item.get("day") or ""), int(item.get("ts") or 0)), reverse=True)
        quotes = quotes[:limit]
        data = {"quotes": quotes, "count": len(quotes)}
        self.app.cache.set(key, data, ttl=45)
        self._send_json(data)

    def _api_search(self, query: dict) -> None:
        ctx = self.app.ctx
        q = (self._query(query, "q", "") or "").strip()
        if not q:
            self._send_json({"query": "", "journals": [], "quotes": []})
            return
        key = f"search:{q.lower()}"
        cached = self.app.cache.get(key)
        if cached is not None:
            self._send_json(cached)
            return
        needle = q.casefold()
        journal_hits: list[dict] = []
        for row in ctx.db.list_journals(limit=500):
            path = Path(row.get("path") or "")
            if not path.is_file():
                continue
            text = self.app.read_cached_text(path)
            index = text.casefold().find(needle)
            if index < 0:
                continue
            snippet = re.sub(r"\s+", " ", text[max(0, index - 50) : index + len(q) + 80]).strip()
            journal_hits.append(
                {
                    "day": row.get("day"),
                    "title": row.get("title"),
                    "mood": row.get("mood"),
                    "snippet": snippet,
                }
            )
            if len(journal_hits) >= 20:
                break
        quote_hits = [
            {
                "text": row.get("text"),
                "day": row.get("day"),
                "ts": row.get("ts"),
            }
            for row in ctx.db.clipboard_search(q, limit=20)
        ]
        data = {"query": q, "journals": journal_hits, "quotes": quote_hits}
        self.app.cache.set(key, data, ttl=30)
        self._send_json(data)

    def _api_capsules(self) -> None:
        ctx = self.app.ctx
        rows = capsules_report.list_all(ctx)
        today = today_str()
        capsules = []
        for row in rows:
            opened = bool(row.get("opened"))
            open_day = str(row.get("open_day") or "9999-12-31")
            due = bool(open_day <= today)
            content = row.get("content") if (opened or due) else ""
            capsules.append(
                {
                    "id": row.get("id"),
                    "created_ts": row.get("created_ts"),
                    "open_day": open_day,
                    "opened": opened,
                    "opened_ts": row.get("opened_ts"),
                    "is_due": due and not opened,
                    "is_future": not due and not opened,
                    "content": content,
                }
            )
        self._send_json({"capsules": capsules, "due": [c for c in capsules if c["is_due"]]})

    def _api_logs(self, lines: int) -> None:
        key = f"logs:{lines}"
        cached = self.app.cache.get(key)
        if cached is not None:
            self._send_json(cached)
            return
        path = self.app.ctx.config.logs_dir / "auto_journal.log"
        text = ""
        try:
            if path.is_file():
                with path.open("rb") as handle:
                    handle.seek(0, os.SEEK_END)
                    size = handle.tell()
                    handle.seek(max(0, size - 65536))
                    text = handle.read().decode("utf-8", "replace")
        except OSError:
            text = ""
        tail = "\n".join(text.splitlines()[-lines:])
        data = {"lines": tail, "available": bool(text)}
        self.app.cache.set(key, data, ttl=10)
        self._send_json(data)

    # ------------------------------------------------------------------
    # POST API
    # ------------------------------------------------------------------
    def _api_post(self, path: str) -> None:
        try:
            payload = self._read_json_body()
        except ValueError as exc:
            self._send_error(str(exc), 400)
            return
        ctx = self.app.ctx
        if path == "/api/generate/journal":
            day = parse_day(payload.get("day") or today_str())
            if day > today_str():
                self._send_error("不能给未来的自己写今天的手账。")
                return
            force = bool(payload.get("force", False))
            app = self.app

            def run_journal(job, day=day, force=force):
                with ctx.runtime.journal_lock:
                    result = journal_report.generate(ctx, day, force=force, job=job)
                app.cache.clear()
                return result

            job_id = ctx.runtime.jobs.submit("journal", run_journal)
            self.app.cache.clear()
            self._send_json({"job_id": job_id, "day": day})
            return

        if path == "/api/generate/report":
            kind = str(payload.get("kind") or "monthly")
            period = str(payload.get("period") or "").strip()
            force = bool(payload.get("force", False))
            if kind == "monthly":
                target = monthly_report.normalize_month(period) if period else shift_month(today_str()[:7], -1)
                fn = monthly_report.generate
                args = {"month": target, "force": force}
            elif kind == "weekly":
                target = weekly_report.normalize_week(period) if period else iso_week_label(today_str())
                fn = weekly_report.generate
                args = {"week": target, "force": force}
            elif kind == "yearly":
                target = str(yearly_report.normalize_year(period)) if period else str(int(today_str()[:4]) - 1)
                fn = yearly_report.generate
                args = {"year": target, "force": force}
            else:
                self._send_error("报告类型无效")
                return
            app = self.app

            def run_report(job, fn=fn, args=args):
                with ctx.runtime.report_lock:
                    result = fn(ctx, job=job, **args)
                app.cache.clear()
                return result

            job_id = ctx.runtime.jobs.submit(f"report_{kind}", run_report)
            self.app.cache.clear()
            self._send_json({"job_id": job_id, "kind": kind, "period": target})
            return

        if path == "/api/speak":
            day = parse_day(payload.get("date") or today_str())
            row = ctx.db.get_journal(day)
            if not row:
                self._not_found("这一天还没有手账")
                return
            extra = row.get("extra") or {}
            text = desktop.journal_speech_text(
                str(row.get("title") or ""),
                str(extra.get("quote") or ""),
                str(extra.get("letter") or row.get("summary") or ""),
            )
            if not text.strip():
                self._send_error("这篇手账还没有可朗读的内容。")
                return
            desktop.speak_async(text, ctx.config.data_dir)
            self._send_json({"queued": True, "day": day})
            return

        if path == "/api/notify":
            title = str(payload.get("title") or APP_NAME)
            message = str(payload.get("message") or "")
            if not message:
                self._send_error("通知内容不能为空")
                return
            sent = desktop.notify(title, message, ctx.config.data_dir)
            self._send_json({"sent": sent})
            return

        if path == "/api/capsule/create":
            content = str(payload.get("content") or "").strip()
            open_day = str(payload.get("open_day") or "").strip()
            if not content:
                self._send_error("胶囊里要放点什么才行。")
                return
            if len(content) > 2000:
                self._send_error("胶囊内容请控制在 2000 字以内。")
                return
            if open_day:
                parsed = parse_day(open_day)
                if parsed != open_day or parsed <= today_str():
                    self._send_error("开启日期需要是未来的某一天。")
                    return
            capsule_id = capsules_report.create(ctx, content, open_day or None)
            self.app.cache.clear()
            self._send_json({"id": capsule_id})
            return

        if path == "/api/capsule/open":
            try:
                capsule_id = int(payload.get("id"))
            except (TypeError, ValueError):
                self._send_error("胶囊 ID 无效")
                return
            row = ctx.db.fetch_one("SELECT * FROM capsules WHERE id=?", (capsule_id,))
            if not row:
                self._not_found("时间胶囊不存在")
                return
            if not row.get("opened") and str(row.get("open_day") or "") > today_str():
                self._send_error(f"这枚胶囊要到 {row.get('open_day')} 才能打开。")
                return
            opened = capsules_report.open_capsule(ctx, capsule_id)
            if opened:
                try:
                    achievements_report.evaluate(ctx)
                except Exception as exc:
                    logger.debug("胶囊开启后的徽章结算失败: %s", exc)
            self.app.cache.clear()
            self._send_json(
                {
                    "opened": opened,
                    "content": row.get("content", ""),
                    "open_day": row.get("open_day"),
                }
            )
            return

        if path == "/api/agent/run":
            task = str(payload.get("task") or "").strip()
            if not task:
                self._send_error("想让我做什么？写一句任务描述吧。")
                return
            if len(task) > 4000:
                self._send_error("任务描述请控制在 4000 字以内。")
                return
            backend = str(
                payload.get("backend") or ctx.config.get("agent.backend", "builtin")
            ).lower()
            if backend in ("claude-code", "claude_code", "claude"):
                command = str(ctx.config.get("agent.claude_command", "claude") or "claude")
                if not shutil.which(command):
                    self._send_error(
                        f"找不到 Claude Code 命令 `{command}`。请先安装并登录，或在设置里切回内置后端。"
                    )
                    return
            elif not ctx.config.llm_ready():
                self._send_error("代理需要文本大模型。请先在设置里填写模型与 Key。")
                return
            mode = str(payload.get("mode") or ctx.config.get("agent.mode", "assistant"))
            if mode not in ("readonly", "assistant", "autonomous"):
                self._send_error("代理模式无效")
                return
            allow_write = bool(payload.get("allow_write", False))
            session_id = str(payload.get("session_id") or "").strip() or None

            def run_agent(
                job,
                task=task,
                mode=mode,
                allow_write=allow_write,
                session_id=session_id,
                backend=backend,
            ):
                agent = create_agent(
                    ctx,
                    mode=mode,
                    confirm=(lambda name, args: allow_write) if allow_write else None,
                    job=job,
                    backend=backend,
                )
                result = agent.run(task, session_id=session_id)
                self.app.cache.clear()
                return result.as_dict()

            job_id = ctx.runtime.jobs.submit("agent", run_agent)
            self._send_json(
                {
                    "job_id": job_id,
                    "mode": mode,
                    "session_id": session_id,
                    "backend": backend,
                }
            )
            return

        if path == "/api/ask":
            question = str(payload.get("question") or "").strip()
            try:
                days = max(7, min(365, int(payload.get("days") or 30)))
            except (TypeError, ValueError):
                days = 30
            if not question:
                self._send_error("想问点什么呢？")
                return
            result = ask_ext.answer(ctx, question, days=days)
            self._send_json(result)
            return

        if path == "/api/settings":
            self._update_settings(payload)
            return

        if path == "/api/cache/clear":
            self.app.cache.clear()
            with self.app.text_lock:
                self.app.text_cache.clear()
            self._send_json({"cleared": True})
            return

        if path == "/api/generate/capsule/open":
            self._not_found()
            return

        self._not_found("接口不存在")

    # ------------------------------------------------------------------
    def _update_settings(self, payload: dict) -> None:
        ctx = self.app.ctx
        cfg = ctx.config
        errors: list[str] = []
        saved = 0
        restart = False
        for key, value in payload.items():
            if key not in SETTINGS_ALLOWED:
                continue
            try:
                if key.endswith("api_key"):
                    text = str(value or "")
                    if "••" in text or not text.strip():
                        continue
                    cfg.set(key, text.strip())
                    saved += 1
                    continue
                if key in ("user.lat",):
                    number = float(value)
                    if not (-90 <= number <= 90):
                        errors.append("纬度需在 -90 ~ 90 之间")
                        continue
                    cfg.set(key, number)
                    saved += 1
                    continue
                if key in ("user.lon",):
                    number = float(value)
                    if not (-180 <= number <= 180):
                        errors.append("经度需在 -180 ~ 180 之间")
                        continue
                    cfg.set(key, number)
                    saved += 1
                    continue
                if key in (
                    "schedule.daily_time",
                    "schedule.weather_time",
                    "schedule.monthly_time",
                    "schedule.weekly_time",
                    "schedule.night_reminder_time",
                ):
                    text = str(value).strip()
                    if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", text):
                        errors.append(f"{key} 的时间格式应为 HH:MM")
                        continue
                    cfg.set(key, text.zfill(5) if len(text) == 4 else text)
                    saved += 1
                    continue
                if key == "schedule.monthly_day":
                    number = int(value)
                    if not (1 <= number <= 28):
                        errors.append("每月生成日需在 1 ~ 28 之间")
                        continue
                    cfg.set(key, number)
                    saved += 1
                    continue
                if key == "schedule.sit_reminder_minutes":
                    number = int(value)
                    if not (0 <= number <= 240):
                        errors.append("久坐提醒间隔需在 0 ~ 240 分钟")
                        continue
                    cfg.set(key, number)
                    saved += 1
                    continue
                if key == "collect.idle_threshold":
                    number = int(value)
                    if not (10 <= number <= 3600):
                        errors.append("空闲阈值需在 10 ~ 3600 秒")
                        continue
                    cfg.set(key, number)
                    saved += 1
                    continue
                if key in ("collect.clipboard_min_chars", "collect.clipboard_max_chars"):
                    number = int(value)
                    if not (1 <= number <= 5000):
                        errors.append("剪贴板长度需在 1 ~ 5000 字")
                        continue
                    cfg.set(key, number)
                    saved += 1
                    continue
                if key == "storage.keep_days":
                    number = int(value)
                    if not (0 <= number <= 3650):
                        errors.append("保留天数需在 0 ~ 3650")
                        continue
                    cfg.set(key, number)
                    saved += 1
                    continue
                if key == "ai.temperature":
                    number = float(value)
                    if not (0 <= number <= 2):
                        errors.append("温度需在 0 ~ 2 之间")
                        continue
                    cfg.set(key, number)
                    saved += 1
                    continue
                if key == "ai.provider":
                    text = str(value).strip()
                    if text not in ("offline", "openai", "anthropic"):
                        errors.append("AI 提供商只支持 offline / openai / anthropic")
                        continue
                    cfg.set(key, text)
                    saved += 1
                    continue
                if key == "image.provider":
                    text = str(value).strip()
                    if text not in ("agent", "procedural", "pollinations", "openai"):
                        errors.append(
                            "生图提供商只支持 agent / procedural / pollinations / openai"
                        )
                        continue
                    cfg.set(key, text)
                    saved += 1
                    continue
                if key == "agent.mode":
                    text = str(value).strip()
                    if text not in ("readonly", "assistant", "autonomous"):
                        errors.append("代理模式只支持 readonly / assistant / autonomous")
                        continue
                    cfg.set(key, text)
                    saved += 1
                    continue
                if key == "agent.backend":
                    text = str(value).strip()
                    if text not in ("builtin", "claude-code"):
                        errors.append("运行后端只支持 builtin / claude-code")
                        continue
                    cfg.set(key, text)
                    saved += 1
                    continue
                if key == "agent.max_steps":
                    number = int(value)
                    if not (1 <= number <= 24):
                        errors.append("最大工具步数需在 1 ~ 24 之间")
                        continue
                    cfg.set(key, number)
                    saved += 1
                    continue
                if key == "agent.max_tokens":
                    number = int(value)
                    if not (1 <= number <= 200000):
                        errors.append("模型预算需在 1 ~ 200000 tokens 之间")
                        continue
                    cfg.set(key, number)
                    saved += 1
                    continue
                if key == "agent.claude_timeout":
                    number = int(value)
                    if not (1 <= number <= 3600):
                        errors.append("Claude Code 超时需在 1 ~ 3600 秒之间")
                        continue
                    cfg.set(key, number)
                    saved += 1
                    continue
                if key == "agent.claude_max_budget_usd":
                    number = float(value)
                    if not (0 <= number <= 1000):
                        errors.append("Claude Code 单次预算需在 0 ~ 1000 美元之间")
                        continue
                    cfg.set(key, number)
                    saved += 1
                    continue
                expected = SETTINGS_ALLOWED[key]
                if expected is bool:
                    cfg.set(key, _parse_bool(value))
                elif expected is int:
                    cfg.set(key, int(value))
                elif expected is float:
                    cfg.set(key, float(value))
                elif expected is list:
                    if not isinstance(value, list):
                        raise ValueError("需要数组")
                    cfg.set(key, [str(item)[:500] for item in value][:200])
                else:
                    cfg.set(key, str(value)[:2000])
                saved += 1
                if key in RESTART_SETTINGS:
                    restart = True
            except (TypeError, ValueError) as exc:
                errors.append(f"{key}: {exc}")
        if saved:
            cfg.save()
            self.app.cache.clear()
            with self.app.text_lock:
                self.app.text_cache.clear()
        self._send_json(
            {
                "saved": saved,
                "errors": errors,
                "restart_required": restart,
                "config": self._public_config(),
            }
        )


class JournalHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(ctx: AppContext, open_browser: bool | None = None) -> None:
    host = str(ctx.config.get("web.host", "127.0.0.1") or "127.0.0.1")
    try:
        port = int(ctx.config.get("web.port", 8765) or 8765)
    except ValueError:
        port = 8765
    app = WebApp(ctx)
    JournalHandler.app = app
    try:
        server = JournalHTTPServer((host, port), JournalHandler)
    except OSError as exc:
        logger.error(
            "无法监听 %s:%s（%s）。请确认端口未被占用，或修改 config.json 的 web.port。",
            host,
            port,
            exc,
        )
        raise
    url = f"http://{host}:{port}/"
    logger.info("浮生手账已启动：%s", url)
    try:
        print(f"\n  浮生手账  {url}\n  按 Ctrl+C 停止\n")
    except Exception:
        pass
    should_open = (
        bool(ctx.config.get("web.open_browser", True)) if open_browser is None else open_browser
    )
    if should_open:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        try:
            server.server_close()
        except Exception:
            pass
        logger.info("Web 服务停止")
