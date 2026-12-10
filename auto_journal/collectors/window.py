"""前台窗口会话采集器：分类、隐私过滤、跨应用合并、定时切分。"""
from __future__ import annotations

import time

from .. import winsys
from ..categories import classify, friendly_name
from ..utils import clean_title, now_ts
from .base import BaseCollector

CHECKPOINT_SECONDS = 600
AWAY_SECONDS = 900
LOCK_APPS = {"lockapp", "logonui", "screensaver"}


class WindowCollector(BaseCollector):
    key = "window"
    display_name = "应用轨迹"
    interval_config = "collect.window_interval"
    default_interval = 4.0
    windows_only = True

    def on_start(self) -> None:
        self._session: dict | None = None
        self._last_checkpoint = time.monotonic()

    # ------------------------------------------------------------------
    def tick(self) -> None:
        fg = winsys.get_foreground()
        if fg is None:
            # 取不到前台窗口时先收口当前会话，避免把不可见的时间段并进上一个应用
            if self._session:
                self._finalize(int(self._session["last_seen"]))
            self.ctx.runtime.status.set("privacy", "running", active=False, mode="")
            self.ctx.runtime.status.set(
                self.key,
                "running",
                name=self.display_name,
                app="",
                category="",
                title="",
                private=False,
                state_hint="idle",
            )
            return
        now = int(time.time())
        idle = winsys.idle_seconds()
        idle = 0.0 if idle is None else idle
        stem = fg.exe.lower().rsplit("\\", 1)[-1].removesuffix(".exe")

        # 锁屏 / 长时间离开
        if stem in LOCK_APPS or "锁屏" in (fg.title or ""):
            self._finalize(now)
            self.ctx.runtime.status.set(
                self.key,
                "running",
                name=self.display_name,
                app="",
                category="",
                title="",
                private=False,
                state_hint="lock",
            )
            self.ctx.runtime.status.set("privacy", "running", active=False, mode="")
            return
        if idle > AWAY_SECONDS:
            if self._session:
                self._finalize(int(self._session["last_seen"]))
            self.ctx.runtime.status.set(
                self.key,
                "running",
                name=self.display_name,
                app="",
                category="",
                title="",
                private=False,
                state_hint="away",
            )
            self.ctx.runtime.status.set("privacy", "running", active=False, mode="")
            return

        info = classify(fg.app, fg.exe, fg.title, self.ctx.config)
        if info.blocked:
            self._finalize(int(self._session["last_seen"]) if self._session else now)
            self.ctx.runtime.status.set(
                self.key,
                "running",
                name=self.display_name,
                state_hint="privacy",
                app="隐私保护",
                category="私密",
                title="",
                private=False,
            )
            self.ctx.runtime.status.set("privacy", "running", active=True, mode="blocked")
            return

        self.ctx.runtime.status.set("privacy", "running", active=info.private, mode="private" if info.private else "")

        title = ""
        if not info.private and bool(self.ctx.config.get("collect.collect_titles", True)):
            title = clean_title(fg.title)

        # 同一应用（同类别同隐私态）续接会话；标题只保留最新样本
        session = self._session
        if (
            session
            and session["app"] == info.app
            and session["category"] == info.category
            and session["private"] == info.private
        ):
            session["last_seen"] = now
            if title:
                session["title"] = title
        else:
            if session:
                self._finalize(now)
            self._session = {
                "start": now,
                "last_seen": now,
                "app": info.app,
                "exe": ("私密" if info.private else fg.exe),
                "title": title,
                "category": info.category,
                "private": info.private,
            }
            self._last_checkpoint = time.monotonic()

        # 每 10 分钟切一段，防止崩溃丢太多数据
        if time.monotonic() - self._last_checkpoint >= CHECKPOINT_SECONDS:
            self._finalize(now)
            self._session = {
                "start": now,
                "last_seen": now,
                "app": info.app,
                "exe": ("私密" if info.private else fg.exe),
                "title": title,
                "category": info.category,
                "private": info.private,
            }
            self._last_checkpoint = time.monotonic()

        self.ctx.runtime.status.set(
            self.key,
            "running",
            name=self.display_name,
            app="隐私应用" if info.private else info.app,
            category=info.category,
            title="" if info.private else title[:80],
            private=info.private,
        )

    # ------------------------------------------------------------------
    def _finalize(self, end_ts: int) -> None:
        session = self._session
        self._session = None
        if not session:
            return
        start = int(session["start"])
        end = max(start, min(int(end_ts), int(session["last_seen"])))
        # 至少计 1 秒，避免瞬时切换产生空记录
        if end <= start:
            end = start + 1
        try:
            self.ctx.db.add_window_session(
                start_ts=start,
                end_ts=end,
                app=session["app"],
                exe=session["exe"],
                title=session["title"] if not session["private"] else "",
                category=session["category"],
                is_private=bool(session["private"]),
            )
        except Exception as exc:
            self.ctx.logger.warning("写入窗口会话失败: %s", exc)

    def heartbeat_extra(self) -> dict:
        session = self._session
        return {
            "app": session["app"] if session else "",
            "category": session["category"] if session else "",
            "private": session["private"] if session else False,
        }

    def on_stop(self) -> None:
        if self._session:
            self._finalize(int(self._session["last_seen"]))
        self.ctx.runtime.status.set("privacy", "stopped", active=False)
