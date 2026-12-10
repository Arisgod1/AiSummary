"""音乐采集器：优先系统媒体会话（可选 winsdk），否则解析播放器 / 浏览器标题。"""
from __future__ import annotations

import asyncio
import os
import re
import time

from .. import winsys
from ..categories import (
    friendly_name,
    is_browser,
    is_music_app,
    music_app_name,
    privacy_decision,
)
from ..utils import clean_title, get_logger
from .base import BaseCollector

logger = get_logger("collector.music")

SERVICE_NAMES = [
    "youtube music",
    "spotify premium",
    "spotify free",
    "spotify",
    "网易云音乐",
    "qq音乐",
    "酷狗音乐",
    "酷我音乐",
    "windows media player",
    "媒体播放器",
    "foobar2000",
    "musicbee",
    "vlc media player",
    "vlc",
    "potplayer",
    "aimp",
    "itunes",
    "groove 音乐",
    "soundcloud",
]

GENERIC_TITLES = {
    "网易云音乐",
    "qq音乐",
    "spotify",
    "spotify premium",
    "spotify free",
    "酷狗音乐",
    "酷我音乐",
    "媒体播放器",
    "music",
    "音乐",
    "groove 音乐",
    "foobar2000",
    "musicbee",
    "vlc media player",
    "vlc",
    "potplayer",
    "aimp",
    "itunes",
    "windows media player",
    "广告",
    "advertisement",
    "unknown",
    "未知歌曲",
}

MUSIC_MARKERS = [
    "youtube music",
    "spotify",
    "网易云音乐",
    "qq音乐",
    "酷狗音乐",
    "酷我音乐",
    "soundcloud",
    "bandcamp",
    "music.163.com",
]

_SEPARATOR = re.compile(r"\s+[-–—]\s+|\s*[•·|]\s*")
_winsdk_state = {"tried": False, "available": False}


def _strip_service(text: str) -> str:
    t = clean_title(text)
    changed = True
    rounds = 0
    while changed and rounds < 3:
        changed = False
        rounds += 1
        low = t.lower()
        for name in SERVICE_NAMES:
            for sep in (" - ", " – ", " — ", " | ", " • ", " · "):
                suffix = sep + name
                if low.endswith(suffix.lower()) and len(t) > len(suffix):
                    t = t[: -len(suffix)].strip()
                    changed = True
                    break
                prefix = name + sep
                if low.startswith(prefix.lower()) and len(t) > len(prefix):
                    t = t[len(prefix) :].strip()
                    changed = True
                    break
            if changed:
                break
    return t.strip(" -–—|•·")


def parse_music_title(title: str) -> tuple[str, str] | None:
    """返回 (song, artist)。无法确定时返回 None。"""
    t = _strip_service(title or "")
    if not t:
        return None
    low = t.lower().strip()
    if low in GENERIC_TITLES:
        return None
    if re.fullmatch(r"(spotify|网易云音乐|qq音乐|酷狗音乐|酷我音乐)(\s*(premium|free))?", low):
        return None
    parts = [p.strip(" \t\"“”'‘’") for p in _SEPARATOR.split(t) if p.strip()]
    if not parts:
        return None
    song = parts[0]
    artist = parts[1] if len(parts) >= 2 else ""
    if len(parts) >= 3:
        # 常见格式：Song - Artist - Album / 站点，取前两段
        artist = parts[1]
    if song.lower() in GENERIC_TITLES or len(song) > 160:
        return None
    if artist.lower() in {"未知艺术家", "unknown artist", "unknown", "various artists"}:
        artist = ""
    if artist.endswith((".mp4", ".mkv", ".mp3", ".flac", ".wav")):
        artist = ""
    # 纯文件名 / 纯数字标题大概率不是歌曲
    if re.fullmatch(r"[\d\W_]+", song):
        return None
    return song[:160], artist[:100]


async def _winsdk_probe_async() -> dict | None:
    from winsdk.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager,
    )

    manager = await GlobalSystemMediaTransportControlsSessionManager.request_async()
    session = manager.get_current_session()
    if session is None:
        return None
    playback = session.get_playback_info()
    try:
        status = int(playback.playback_status)
    except Exception:
        status = 0
    if status != 4:  # PLAYING
        return None
    props = await session.try_get_media_properties_async()
    if props is None or not (props.title or "").strip():
        return None
    source = ""
    try:
        source = str(session.source_app_user_model_id or "")
    except Exception:
        pass
    app = "系统媒体"
    exe = ""
    if source:
        exe = os.path.basename(source.replace("!", "\\"))
        app = friendly_name(exe, exe)
    return {
        "app": app,
        "exe": exe,
        "title": clean_title(props.title or ""),
        "song": clean_title(props.title or "")[:160],
        "artist": clean_title(getattr(props, "artist", "") or "")[:100],
        "source": "winsdk",
    }


def winsdk_now_playing() -> dict | None:
    if _winsdk_state["tried"] and not _winsdk_state["available"]:
        return None
    try:
        result = asyncio.run(asyncio.wait_for(_winsdk_probe_async(), timeout=4))
        _winsdk_state["available"] = True
        _winsdk_state["tried"] = True
        return result
    except ImportError:
        _winsdk_state["tried"] = True
        _winsdk_state["available"] = False
        return None
    except Exception as exc:
        _winsdk_state["tried"] = True
        if not _winsdk_state["available"]:
            logger.debug("winsdk 不可用，回退窗口标题解析: %s", exc)
        return None


class MusicCollector(BaseCollector):
    key = "music"
    display_name = "音乐"
    interval_config = "collect.music_interval"
    default_interval = 15.0
    windows_only = True

    def on_start(self) -> None:
        self._session: dict | None = None
        self._pending: tuple | None = None
        self._pending_hits = 0
        self._last_candidate = 0

    # ------------------------------------------------------------------
    def _candidate(self) -> dict | None:
        system = winsdk_now_playing()
        if system:
            return system

        windows = winsys.enum_windows()
        candidates: list[tuple[int, dict]] = []
        for win in windows:
            stem = os.path.basename(win.exe.replace("/", "\\"))
            if not stem:
                continue
            low_title = (win.title or "").lower()
            if is_music_app(win.exe, win.exe):
                parsed = parse_music_title(win.title)
                if parsed:
                    candidates.append(
                        (
                            0 if win.visible else 1,
                            {
                                "app": music_app_name(win.exe, win.exe),
                                "exe": win.exe,
                                "title": clean_title(win.title),
                                "song": parsed[0],
                                "artist": parsed[1],
                                "source": "window",
                            },
                        )
                    )
                continue
            if is_browser(win.exe, win.exe) and any(m in low_title for m in MUSIC_MARKERS):
                parsed = parse_music_title(win.title)
                if parsed:
                    candidates.append(
                        (
                            2 if win.visible else 3,
                            {
                                "app": friendly_name(win.exe, win.exe) + " · 网页",
                                "exe": win.exe,
                                "title": clean_title(win.title),
                                "song": parsed[0],
                                "artist": parsed[1],
                                "source": "browser",
                            },
                        )
                    )
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0])
        return candidates[0][1]

    def tick(self) -> None:
        candidate = self._candidate()
        if candidate:
            decision = privacy_decision(
                candidate.get("app", ""),
                candidate.get("exe", ""),
                candidate.get("title", ""),
                self.ctx.config,
            )
            if decision in ("block", "private"):
                candidate = None
        now = int(time.time())
        if candidate:
            self._last_candidate = now
            key = (
                candidate["app"],
                candidate.get("song", ""),
                candidate.get("artist", ""),
            )
            if self._session and (
                self._session["app"],
                self._session["song"],
                self._session["artist"],
            ) == key:
                self._session["last_seen"] = now
                self._pending = None
                self._pending_hits = 0
            elif self._session is None:
                self._session = {
                    "start": now,
                    "last_seen": now,
                    **candidate,
                }
                self._pending = None
                self._pending_hits = 0
            else:
                if self._pending == key:
                    self._pending_hits += 1
                else:
                    self._pending = key
                    self._pending_hits = 1
                if self._pending_hits >= 2:
                    self._finalize(now)
                    self._session = {
                        "start": now,
                        "last_seen": now,
                        **candidate,
                    }
                    self._pending = None
                    self._pending_hits = 0
        else:
            if self._session and now - self._last_candidate > 45:
                self._finalize(int(self._session["last_seen"]) + int(self.interval))
                self._session = None

        self.ctx.runtime.status.set(
            self.key,
            "running",
            name=self.display_name,
            song=self._session["song"] if self._session else "",
            artist=self._session["artist"] if self._session else "",
            app=self._session["app"] if self._session else "",
        )

    # ------------------------------------------------------------------
    def _finalize(self, end_ts: int) -> None:
        session = self._session
        if not session:
            return
        start = int(session["start"])
        end = max(start + 1, min(int(end_ts), int(session["last_seen"]) + int(self.interval)))
        try:
            self.ctx.db.add_music_session(
                start_ts=start,
                end_ts=end,
                app=session.get("app", ""),
                title=session.get("title", ""),
                artist=session.get("artist", ""),
                song=session.get("song", ""),
            )
        except Exception as exc:
            self.ctx.logger.warning("写入音乐会话失败: %s", exc)
        self._session = None

    def heartbeat_extra(self) -> dict:
        return {
            "song": self._session["song"] if self._session else "",
            "artist": self._session["artist"] if self._session else "",
        }

    def on_stop(self) -> None:
        if self._session:
            self._finalize(int(self._session["last_seen"]))
